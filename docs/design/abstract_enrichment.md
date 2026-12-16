# Abstract enrichment: how it works and why

Status: **implemented** (2026-12-15). Tests: `python -m pytest tests/test_enrichment.py -q`

## 1. The problem in one paragraph

The knowledge graph is built from DBLP: 12.8M papers with titles, authors, venues and citations, but **no abstracts**. Without an abstract, the summarizer can only guess from the title ("Tier 3"). Fetching abstracts for all 12.8M papers up front would take months under the free APIs' rate limits, and most of those papers will never be looked at. So abstracts are fetched **lazily**: the first time someone asks about a paper, the system looks it up once from free scholarly APIs, stores it in Neo4j, and every later request reads it from the graph. The system's own usage decides which papers get enriched, which is the feedback loop.

## 2. System design strategy

| Decision | What we did | Why |
|---|---|---|
| **When to fetch** | Lazily, on first request (read-through, cache-aside) | 12.8M papers × rate limits is too much to bulk-load; user interest decides what's worth fetching |
| **Where to cache** | On the `Paper` node in Neo4j, the database we already have | No new infrastructure. Tier 2 summaries of *neighbouring* papers can reuse the abstract, so the cache helps more than one query |
| **Which sources** | A chain, cheapest and most reliable first: Semantic Scholar (if key), arXiv, OpenAlex, Crossref | No single free source has everything; each step covers gaps in the previous one |
| **Finding the paper** | CoRR keys give the arXiv id directly; otherwise the DOI (stored, or found by OpenAlex title search) | DBLP ids are not understood by the other APIs, so we need a shared identifier |
| **Correctness** | Every answer's title must match ours (≥ 80% word overlap; year ±1 for search) | A wrong DOI must never attach another paper's abstract |
| **Negative cache** | "Not found" is stored for 30 days | Avoids hitting the APIs again and again for papers with no free abstract |
| **Errors are not "not found"** | Timeouts and 429s store nothing negative | A temporary outage must not hide an abstract for 30 days |
| **Latency budget** | At most 12 s wait; slower lookups finish in the background | The user always gets an answer; the next request gets the abstract |
| **No duplicate work** | One in-flight lookup per paper, shared by concurrent requests | Stops a burst of requests from calling the APIs several times for one paper |
| **Being a good API citizen** | Per-API throttle (arXiv 1 request/3 s, S2 1/s, …); optional `mailto` and keys | Respects each provider's terms; avoids bans |
| **Graceful degradation** | Every failure path falls back to the old behaviour | Enrichment is a bonus; it must never break a tool |
| **Cost** | Free APIs only; summaries from local Ollama | Zero per-request cost |

Data model: no existing field is renamed or removed. `abstract` and `doi` get filled in, and four fields are added: `tldr`, `abstract_source`, `enrich_status` (`found` / `not_found`), `enriched_at` (epoch ms).

## 3. Request flow

```
summarize_paper / explore_paper (kg_server.py)
   └─ _enrich(paper)                              # skipped if the abstract already exists
        └─ AbstractEnricher.ensure_abstract()     # enricher.py: cache rules
             ├─ graph.get_enrichment_state()      # 1 indexed Neo4j read
             ├─ found earlier          → return it
             ├─ not_found < 30 days    → return (no network)
             └─ AbstractFetcher.fetch()           # abstract_fetcher.py: network only
                  ├─ CoRR paper:  [Semantic Scholar ARXIV:id] → arXiv
                  ├─ no DOI:      OpenAlex title search → DOI
                  └─ DOI:         [Semantic Scholar DOI] → OpenAlex → Crossref
             └─ graph.save_enrichment()           # 1 indexed Neo4j write
   └─ abstract present → Tier 1 summary ("Based on abstract (via openalex)")
```

## 4. The code, file by file

**`kg_pipeline/enrichment/abstract_fetcher.py`: talks to the APIs, knows nothing about Neo4j.**
* Pure helpers at the top: `arxiv_id_from_key`, `normalize_doi`, `doi_from_links`, `reconstruct_inverted_index`, `clean_abstract`, `titles_match`. They have no network or state, so they are easy to unit-test.
* `_Throttle`: an `asyncio.Lock` plus "time of last request". It sleeps if the next request would come too soon.
* `AbstractFetcher._get`: one place for HTTP. A 404 means "not here" (returns `None`); a 429 raises `RateLimited`.
* One small method per source (`from_arxiv`, `from_openalex`, …). Each returns `{'title', 'abstract', ...}` or `None`.
* `fetch()` holds the decision chain. `attempt()` turns exceptions into entries in `res.errors`, so one failing API never stops the chain. `accept()` applies the title guard and the minimum length (150 characters).
* OpenAlex detail: abstracts come as an *inverted index* (`{"word": [positions]}`), which `reconstruct_inverted_index` puts back in order.

**`kg_pipeline/enrichment/enricher.py`: decides *when* to fetch, and stores the result.**
* `ensure_abstract()` holds the cache rules, the in-flight map, and `asyncio.wait_for(asyncio.shield(task), timeout)`. `shield` lets the lookup keep running after we stop waiting, so a slow API still fills the cache.
* `_fetch_and_store()` maps the result to a status: `found`, `not_found`, or `None` (temporary error, store nothing negative).
* Neo4j calls run in `asyncio.to_thread`, because the driver is blocking.

**`kg_pipeline/graph_queries.py`**: `get_enrichment_state` and `save_enrichment`. Both are single-node queries on the indexed `Paper.id`, so they are cheap. The `SET` only fills values (`CASE WHEN $x <> '' ...`); it never blanks out stored data.

**`mcp_servers/kg_server.py`**: builds the enricher once at start-up. A 15-line helper `_enrich()` is called at the start of `explore_paper` and `summarize_paper`. The summary footer names the source.

**`shared/config.py` + `.env`**: an on/off switch, an optional `mailto`, optional free keys, and the timeout. It works with none of them set.

**`kg_pipeline/processor/node_processor.py`**: the bug fix behind the empty DOIs. The import read `record['doi']`, but the parser stores DOIs in `ee_links`. Future imports now keep them.

**`scripts/backfill_dois.py`**: optional one-off. It streams `dblp.xml.gz` and writes DOIs in batches of 2,000, touching only empty ones, so it is safe to re-run. It saves one title-search request per paper later on.

**`tests/test_enrichment.py`**: 9 offline tests. They cover the helpers and the cache rules, using a fake graph and a fake fetcher (no network, no Neo4j).

## 5. Measured results (2026-12-15)

| Paper | Outcome | First call | Later calls |
|---|---|---|---|
| CoRR `abs-2601-19174` | found via arXiv | 0.3 s | from Neo4j |
| IEEE TCC 2026 | DOI by title search, abstract from OpenAlex | 1.2 s | 0.24 s (`explore_paper`) |
| Springer ISWC 2020 | DOI found, no free abstract, cached `not_found` | 4.4 s | 0.15 s |
| CRC book chapter | DOI found, no free abstract, cached `not_found` | 2.3 s | from Neo4j |

The DOI backfill test wrote 19,969 DOIs in 5 s.

Known limits: publishers like Springer and Elsevier block abstracts in the free APIs. A Semantic Scholar key raises coverage. RAG search (ChromaDB) still embeds titles only; re-embedding enriched papers is the natural next step.

## 6. Operating it

* **Semantic Scholar key (free):** request it at https://www.semanticscholar.org/product/api#api-key-form. When the email arrives, put the key in `.env` as `SEMANTIC_SCHOLAR_API_KEY=...` and restart.
* **Optional:** set `ENRICH_MAILTO` to your email. OpenAlex and Crossref then serve you from their faster "polite pool".
* **Full DOI backfill:** `python scripts/backfill_dois.py` takes about 40 min. Run it only after Neo4j's memory is capped, with Ollama unloaded and the web app stopped. On 2026-12-15 the kernel's out-of-memory killer stopped Neo4j while ChromaDB, Ollama and Neo4j were all loaded. To cap Neo4j, uncomment and set these lines in `/etc/neo4j/neo4j.conf`, then run `sudo systemctl restart neo4j`:
  ```
  server.memory.heap.initial_size=1g
  server.memory.heap.max_size=1g
  server.memory.pagecache.size=1g
  ```
* **Turn off:** `ENABLE_ABSTRACT_ENRICHMENT=false`.
* **Inspect one paper:** `MATCH (p:Paper {id:$id}) RETURN p.enrich_status, p.abstract_source, p.doi`

## 7. Bulk arXiv harvest (`scripts/harvest_arxiv.py`)

On-demand lookups cover papers people ask about. For arXiv papers we can also do
better: arXiv offers a free bulk service (OAI-PMH) with no key and no daily cap.
DBLP stores arXiv's computer-science papers as "CoRR" with keys built from the
arXiv id, so each record maps to our `Paper` node exactly, with no title guessing:

| arXiv id | DBLP key |
|---|---|
| `2601.19174` | `journals/corr/abs-2601-19174` |
| `cs/0308019` (cs.CL) | `journals/corr/cs-CL-0308019` or `journals/corr/abs-cs-0308019` |

How it works: request the `cs` set one page (~1,300 papers) at a time. Write each page
in one Neo4j batch, filling only empty abstracts, so re-runs are harmless. Save the
`resumptionToken` to `data/arxiv_harvest_state.json` so a stopped run resumes. Back off
when arXiv answers 503 + `Retry-After` and on network errors.

Design points:
* **Bulk vs lazy:** lazy lookup for sources with tight quotas (OpenAlex), bulk where the
  provider offers a bulk channel (arXiv). Both write the same fields, so the rest of the
  system doesn't care where an abstract came from.
* **Idempotent writes** (`WHERE coalesce(p.abstract,'') = ''`) make the job safe to
  restart at any point.
* **Checked the query plan first:** `EXPLAIN` shows `NodeIndexSeek` on `Paper.id`. Without
  the index, each batch would scan 12.8M nodes.
* **Measured:** about 92% of arXiv CS records match a DBLP paper; about 8 s per page.

Commands:
```
python scripts/harvest_arxiv.py --max-pages 2   # test
python scripts/harvest_arxiv.py                 # full run, resumable
```
A daily incremental update (OAI-PMH `from=<date>`) is a possible future addition. It only
pays off once the graph itself is refreshed from newer DBLP dumps, because arXiv papers
newer than the DBLP snapshot aren't in Neo4j.

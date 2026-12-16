"""
harvest_arxiv.py - bulk-fill abstracts of arXiv (CoRR) papers from arXiv's free
OAI-PMH service. No API key, no daily limit.

DBLP indexes arXiv's CS papers as "CoRR" with keys built from the arXiv id:
    2601.19174          -> journals/corr/abs-2601-19174
    cs/0308019 (cs.CL)  -> journals/corr/cs-CL-0308019  or  journals/corr/abs-cs-0308019
so we can match each arXiv record to our Paper node exactly, with no title guessing.

How it works:
  1. Ask arXiv for the "cs" set, one page (~1,300 papers) at a time.
  2. Each page ends with a resumptionToken that points to the next page.
  3. Write the page's abstracts to Neo4j in one batch (only papers with no
     abstract yet, so re-running is harmless).
  4. Save the token to a state file, so a stopped run resumes where it left off.

Usage:
  python scripts/harvest_arxiv.py                  # full harvest (~2 h), resumable
  python scripts/harvest_arxiv.py --max-pages 2    # small test
  python scripts/harvest_arxiv.py --restart        # harvest again from the start
"""
import argparse
import json
import re
import sys
import time
from pathlib import Path

import httpx
from lxml import etree
from neo4j import GraphDatabase

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from shared.config import NEO4J_URI, NEO4J_USER, NEO4J_PASSWORD   # noqa: E402
from kg_pipeline.enrichment.abstract_fetcher import clean_abstract  # noqa: E402

OAI_URL = "https://oaipmh.arxiv.org/oai"
NS = {"oai": "http://www.openarchives.org/OAI/2.0/",
      "arxiv": "http://arxiv.org/OAI/arXiv/"}
STATE_FILE = ROOT / "data" / "arxiv_harvest_state.json"

# Fill only empty abstracts; mark them like the on-demand enricher does.
WRITE_QUERY = """
UNWIND $rows AS r
MATCH (p:Paper) WHERE p.id IN r.keys
  AND coalesce(p.abstract, '') = ''
SET p.abstract        = r.abstract,
    p.abstract_source = 'arxiv',
    p.enrich_status   = 'found',
    p.enriched_at     = timestamp(),
    p.doi = CASE WHEN coalesce(p.doi, '') = '' AND r.doi <> '' THEN r.doi ELSE p.doi END
RETURN count(p) AS updated
"""


def dblp_keys(arxiv_id: str, categories: str) -> list:
    """All DBLP keys this arXiv paper could have."""
    if "/" not in arxiv_id:                                  # new style: 2601.19174
        return ["journals/corr/abs-" + arxiv_id.replace(".", "-")]
    archive, number = arxiv_id.split("/", 1)                 # old style: cs/0308019
    keys = [f"journals/corr/abs-{archive}-{number}"]
    primary = (categories.split() or [""])[0]                # e.g. "cs.CL"
    if "." in primary:
        keys.append(f"journals/corr/{primary.replace('.', '-')}-{number}")
    return keys


def parse_page(xml_bytes: bytes):
    """Return (rows for Neo4j, resumption token or None)."""
    root = etree.fromstring(xml_bytes)
    error = root.find("oai:error", NS)
    if error is not None:
        if error.get("code") == "noRecordsMatch":
            return [], None
        raise RuntimeError(f"OAI error {error.get('code')}: {error.text}")

    rows = []
    for meta in root.iterfind(".//oai:record/oai:metadata/arxiv:arXiv", NS):
        arxiv_id = meta.findtext("arxiv:id", "", NS).strip()
        abstract = clean_abstract(meta.findtext("arxiv:abstract", "", NS))
        if arxiv_id and abstract:
            rows.append({
                "keys": dblp_keys(arxiv_id, meta.findtext("arxiv:categories", "", NS)),
                "abstract": abstract,
                "doi": meta.findtext("arxiv:doi", "", NS).strip().lower(),
            })
    token = root.findtext(".//oai:resumptionToken", "", NS).strip() or None
    return rows, token


def fetch(http: httpx.Client, params: dict) -> bytes:
    """GET one page, retrying on arXiv's flow control (503 + Retry-After) and network errors."""
    for attempt in range(8):
        try:
            r = http.get(OAI_URL, params=params)
            if r.status_code == 503:
                wait = int(r.headers.get("Retry-After", "30"))
                print(f"  arXiv asks us to wait {wait}s", flush=True)
                time.sleep(wait)
                continue
            r.raise_for_status()
            return r.content
        except httpx.HTTPError as e:
            wait = min(300, 10 * 2 ** attempt)                # exponential backoff
            print(f"  network error ({e}); retry in {wait}s", flush=True)
            time.sleep(wait)
    raise RuntimeError("arXiv unreachable after 8 attempts")


def load_state() -> dict:
    return json.loads(STATE_FILE.read_text()) if STATE_FILE.exists() else {}


def save_state(state: dict):
    STATE_FILE.parent.mkdir(exist_ok=True)
    STATE_FILE.write_text(json.dumps(state, indent=2))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--max-pages", type=int, default=0, help="stop after N pages (testing)")
    ap.add_argument("--pause", type=float, default=3.0, help="seconds between pages")
    ap.add_argument("--restart", action="store_true", help="ignore saved progress")
    args = ap.parse_args()

    first_params = {"verb": "ListRecords", "metadataPrefix": "arXiv", "set": "cs"}
    state = {} if args.restart else load_state()
    token = state.get("token")
    if state.get("done"):
        print("Full harvest already finished. Use --restart to run it again.")
        return
    totals = {"pages": state.get("pages", 0), "records": state.get("records", 0),
              "updated": state.get("updated", 0)}
    if token:
        print(f"Resuming after page {totals['pages']} "
              f"({totals['updated']:,} abstracts written so far)")

    driver = GraphDatabase.driver(NEO4J_URI, auth=(NEO4J_USER, NEO4J_PASSWORD))
    http = httpx.Client(timeout=120, headers={"User-Agent": "ResearchPaperAssistant/0.1"})
    t0, pages_this_run = time.time(), 0
    try:
        while True:
            params = {"verb": "ListRecords", "resumptionToken": token} if token else first_params
            try:
                rows, token = parse_page(fetch(http, params))
            except RuntimeError as e:
                if token and "badResumptionToken" in str(e):
                    # tokens expire after about a day: start the listing again;
                    # pages already written are skipped by the WHERE clause.
                    print("Saved position expired; starting the listing again.")
                    token = None
                    continue
                raise

            updated = 0
            if rows:
                with driver.session() as s:
                    updated = s.run(WRITE_QUERY, rows=rows).single()["updated"]

            pages_this_run += 1
            totals["pages"] += 1
            totals["records"] += len(rows)
            totals["updated"] += updated
            save_state({**totals, "token": token, "done": token is None})
            print(f"page {totals['pages']}: {len(rows)} records, {updated} new abstracts "
                  f"(total {totals['updated']:,} / {totals['records']:,} records, "
                  f"{(time.time() - t0) / 60:.1f} min)", flush=True)

            if token is None or (args.max_pages and pages_this_run >= args.max_pages):
                break
            time.sleep(args.pause)
    finally:
        http.close()
        driver.close()
    print(f"Finished: {totals['updated']:,} abstracts written from "
          f"{totals['records']:,} arXiv records.")


if __name__ == "__main__":
    main()

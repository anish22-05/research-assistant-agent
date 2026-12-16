# Examples

Real outputs from the running system: a FastAPI web UI on top of an LLM agent
that calls 12 tools across three MCP servers (vector search over ChromaDB, a
Neo4j knowledge graph of DBLP, and a calendar API).

## Screenshots

**Semantic search.** The agent calls `rag__search_papers`; results link to DBLP.

![Semantic search](../../screenshots/01_semantic_search.png)

**Scheduling a reading session.** The agent looks up the paper's exact title in
the knowledge graph, books it, and the calendar panel shows it with authors from Neo4j.

![Schedule reading](../../screenshots/02_schedule_reading.png)

**Author profile from the knowledge graph.** Publication and citation counts,
top venues, recent papers and frequent collaborators.

![Author profile](../../screenshots/03_author_profile.png)

## Tool calls and retrieved data

[`demo_outputs.md`](demo_outputs.md) shows nine example questions. For each one
it lists every tool the agent called, the arguments it passed, the data the
tool returned, and the final answer:

- semantic search, with and without a year filter
- paper and author context from the knowledge graph
- a grounded summary whose footer states its source
- booking a reading session and reading the schedule back
- two hallucination checks (a made-up title and a made-up paper ID), where the
  agent reports that the paper does not exist instead of inventing one

The raw data is in [`demo_outputs.json`](demo_outputs.json). To regenerate both
files against your own running stack:

```bash
python scripts/run_demo.py                 # all examples
python scripts/run_demo.py explore_author  # re-run selected examples only
```

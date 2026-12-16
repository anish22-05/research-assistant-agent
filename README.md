# Research Assistant Agent

A small app that lets you search and explore computer science papers by asking questions in normal English. You can also add papers to a reading calendar.

It uses the DBLP dataset and combines two things:

- **RAG** (ChromaDB + Ollama embeddings) to find papers by meaning
- **Knowledge graph** (Neo4j) to look up authors, venues and paper details

## Demo

Demo video coming soon.

## Screenshots

**Searching for papers**

![Searching for papers](screenshots/01_semantic_search.png)

**Scheduling a paper to read**

![Scheduling a paper to read](screenshots/02_schedule_reading.png)

**Looking up an author**

![Looking up an author](screenshots/03_author_profile.png)

More example questions with their answers and tool calls are in [docs/examples](docs/examples/).

## How it works

You type a question in the web page or the terminal. An OpenAI model reads it and decides which tool to call. The tools live in three MCP servers:

| Server | Tools | What they do |
|---|---|---|
| `rag_server.py` | `search_papers` | semantic search over paper embeddings |
| `kg_server.py` | `explore_paper`, `explore_author`, `discover_research`, `summarize_paper` | queries on the Neo4j graph, plus paper summaries |
| `calendar_server_mcp.py` | `schedule_reading`, `get_reading_schedule` and a few more | add, move, finish or delete reading slots |

If a paper has no abstract, the app tries to fetch one from free APIs like OpenAlex, Crossref and Semantic Scholar.

## Folders

```
kg_pipeline/   parses DBLP and builds the Neo4j graph
mcp_servers/   the RAG, KG and calendar tools
mcp_host/      connects the servers to the LLM
calendar_api/  small FastAPI + SQLite calendar
web_app/       the web page
shared/        config, logging, LLM backend
scripts/       DOI backfill, arXiv harvest, demo runner
tests/         unit tests and an evaluation script
docs/          example outputs and design notes
screenshots/   images of the app
```

## Setup

You need Python 3.10+, Docker, Neo4j and [Ollama](https://ollama.com).

```bash
git clone <this-repo-url>
cd <repo-folder>

python -m venv venv
source venv/bin/activate
pip install -r requirements.txt

cp .env.example .env      # add your OpenAI key and Neo4j password

docker compose up -d      # starts ChromaDB on port 8001
ollama pull nomic-embed-text
ollama pull qwen2.5:1.5b  # used for summaries
```

## Getting the data

The dataset is too big for GitHub, so you build it locally.

1. Download `dblp.xml.gz` from https://dblp.org/xml/ and put it in the project folder (`dblp.dtd` is already here).
2. Build the knowledge graph:
   ```bash
   python build_kg.py
   ```
3. Build the vector store:
   ```bash
   python parser_script.py     # XML -> dblp_papers.jsonl
   python filters_dataset.py   # keep only recent papers
   python embed.py             # embed them into ChromaDB
   ```
   Check that `INPUT_FILE` in `embed.py` is the same file as `OUTPUT_FILE` in `filters_dataset.py`. You can change the year there too.

## Running it

Terminal 1, the calendar:

```bash
python calendar_server.py
```

Terminal 2, the web app:

```bash
uvicorn web_app.main:app --port 8080
```

Open http://localhost:8080. If you prefer the terminal, run `python run_host.py` instead.

Some things to try:

- `papers on graph neural networks`
- `who is Ashish Vaswani?`
- `summarize the first paper`
- `schedule it for tomorrow at 6pm`

## Tests

```bash
pip install pytest
pytest tests/test_enrichment.py
```

These run offline. `tests/eval_system.py` is a bigger check that needs the whole app running.

## Notes

- The full graph is about 12.8M papers. I only embedded around 500K of them because I run this on a laptop without a GPU. So semantic search covers that part, while author and paper lookups use the full graph.
- Give Neo4j a memory limit if you have 8 GB of RAM or less. Queries over the whole graph can use a lot of memory.
- Publisher and series nodes are created, but papers are not linked to them yet.
- The calendar API has a default key for local use. Set your own `CALENDAR_API_KEY` in `.env` if you run it anywhere else.

"""
Demo runner: sends example questions through the real agent and records
every tool call (arguments, retrieved result, latency) plus the final answer.

Uses the same code path as the web app (MCPClientManager + LLMAgent), so the
outputs show exactly what the system retrieves and how the agent uses it.

Output:
    docs/examples/demo_outputs.md    — readable showcase
    docs/examples/demo_outputs.json  — raw data

Usage (from the project root, with Neo4j, ChromaDB, Ollama and the
calendar API running):
    python scripts/run_demo.py
"""
import asyncio
import json
import sys
import time
from datetime import date, datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from mcp_host.client_manager import MCPClientManager  # noqa: E402
from mcp_host.llm_agent import LLMAgent  # noqa: E402

OUT_DIR = ROOT / "docs" / "examples"
SERVERS = [
    {"name": "rag", "script": "mcp_servers/rag_server.py"},
    {"name": "kg", "script": "mcp_servers/kg_server.py"},
    {"name": "calendar", "script": "mcp_servers/calendar_server_mcp.py"},
]
TOMORROW = (date.today() + timedelta(days=1)).isoformat()

# (id, title, what it demonstrates, query)
CASES = [
    ("semantic_search", "Semantic search (RAG over ChromaDB)",
     "Vector search over 500K embedded DBLP papers.",
     "Find papers about graph neural networks for recommendation systems"),
    ("search_with_year", "Semantic search with a year filter",
     "The agent extracts the year and passes it as a metadata filter.",
     "Find papers on federated learning and privacy published in 2023"),
    ("explore_paper", "Paper context from the knowledge graph",
     "Authors, citation network, venue and collaborators from Neo4j (12.8M papers).",
     "Tell me about paper reference/crc/TaheriZ05"),
    ("explore_author", "Author profile from the knowledge graph",
     "Publication count, citations, active years, top venues and collaborators.",
     "Who is Albert Y. Zomaya? Show his research profile."),
    ("summarize_paper", "Grounded summary with provenance",
     "Three-tier summarizer; the footer states what the summary is based on.",
     "Summarize paper reference/crc/TaheriZ05"),
    ("summarize_enriched", "Summary from an abstract fetched by the enrichment loop",
     "DBLP has no abstracts; this one was fetched once from OpenAlex (free) and cached in Neo4j.",
     "Summarize paper journals/tcc/XiongLZLZ26"),
    ("schedule_reading", "Scheduling a reading session (calendar)",
     "The agent resolves the paper title and a relative date, then books it.",
     "Schedule a reading session for paper reference/crc/TaheriZ05 tomorrow at 10:00"),
    ("reading_schedule", "Reading the schedule back",
     "Calendar lookup by date.",
     f"What is on my reading schedule for {TOMORROW}?"),
    ("negative_title", "Hallucination check: fabricated title",
     "The paper does not exist; the agent should say so instead of inventing one.",
     'Summarize the paper titled "Quantum Teleportation of Coffee Mugs".'),
    ("negative_id", "Hallucination check: fabricated paper ID",
     "Unknown ID; the KG returns not-found and the agent reports it.",
     "Summarize paper fake/nonexistent/2099/001"),
]


class RecordingManager:
    """Wraps MCPClientManager.call_tool to record every tool call."""

    def __init__(self, manager: MCPClientManager):
        self.manager = manager
        self.calls = []
        self._orig = manager.call_tool
        manager.call_tool = self._call

    async def _call(self, name, args):
        t0 = time.perf_counter()
        result = await self._orig(name, args)
        self.calls.append({
            "tool": name,
            "args": args,
            "seconds": round(time.perf_counter() - t0, 2),
            "result": result,
        })
        return result


def _md(records, meta):
    lines = [
        "# Example outputs",
        "",
        f"Generated {meta['generated_at']} by `scripts/run_demo.py` against the live stack "
        f"(agent model: `{meta['model']}`, {meta['tools']} MCP tools across "
        f"{meta['servers']} servers).",
        "",
        "Each example shows the user's question, every tool the agent called with the "
        "data it retrieved, and the final answer. Long tool results are trimmed.",
        "",
        "| Example | Tools called | Total time |",
        "|---|---|---|",
    ]
    for r in records:
        tools = ", ".join(f"`{c['tool']}`" for c in r["tool_calls"]) or "none"
        lines.append(f"| [{r['title']}](#{r['id'].replace('_', '-')}) | {tools} | {r['seconds']}s |")
    lines.append("")
    for r in records:
        lines += [
            f"<a id=\"{r['id'].replace('_', '-')}\"></a>",
            f"## {r['title']}",
            "",
            f"_{r['about']}_",
            "",
            f"**Question:** {r['query']}",
            "",
        ]
        for i, c in enumerate(r["tool_calls"], 1):
            res = c["result"]
            if len(res) > 1800:
                res = res[:1800].rstrip() + "\n… (trimmed)"
            lines += [
                f"**Tool call {i}:** `{c['tool']}` ({c['seconds']}s)",
                "",
                "```json",
                json.dumps(c["args"], ensure_ascii=False),
                "```",
                "",
                "<details><summary>Retrieved result</summary>",
                "",
                "```text",
                res,
                "```",
                "",
                "</details>",
                "",
            ]
        lines += [
            f"**Answer** ({r['seconds']}s total):",
            "",
            *[f"> {l}" if l.strip() else ">" for l in r["answer"].splitlines()],
            "",
            "---",
            "",
        ]
    return "\n".join(lines)


def _save(records, meta):
    (OUT_DIR / "demo_outputs.json").write_text(
        json.dumps({"meta": meta, "examples": records}, indent=2, ensure_ascii=False))
    (OUT_DIR / "demo_outputs.md").write_text(_md(records, meta))


async def main(selected):
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    manager = MCPClientManager()
    records = []
    # Re-running only some cases (python scripts/run_demo.py <id> ...) keeps the
    # other saved examples and replaces just the selected ones, in CASES order.
    existing = {}
    if selected and (OUT_DIR / "demo_outputs.json").exists():
        saved = json.loads((OUT_DIR / "demo_outputs.json").read_text())
        existing = {r["id"]: r for r in saved.get("examples", [])}
    try:
        t0 = time.perf_counter()
        await manager.connect_all(SERVERS)
        startup = round(time.perf_counter() - t0, 1)
        rec = RecordingManager(manager)
        agent = LLMAgent(manager)
        meta = {
            "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M"),
            "model": agent.model,
            "servers": len(manager.tools_by_server),
            "tools": sum(len(t) for t in manager.tools_by_server.values()),
            "startup_seconds": startup,
        }
        for cid, title, about, query in CASES:
            if selected and cid not in selected:
                if cid in existing:
                    records.append(existing[cid])
                continue
            print(f"\n>>> {cid}: {query}", flush=True)
            rec.calls = []
            t1 = time.perf_counter()
            try:
                answer = await asyncio.wait_for(agent.run(query), timeout=180)
            except asyncio.TimeoutError:
                answer = "[TIMEOUT after 180s]"
            secs = round(time.perf_counter() - t1, 1)
            records.append({"id": cid, "title": title, "about": about, "query": query,
                            "seconds": secs, "tool_calls": rec.calls, "answer": answer})
            for c in rec.calls:
                print(f"    tool {c['tool']} {c['args']} ({c['seconds']}s)", flush=True)
            print(f"    answer ({secs}s): {answer[:300]!r}", flush=True)
            # Save after every case so a crash doesn't lose finished results.
            _save(records, meta)
        # Final save: also covers kept (not re-run) cases that come after the
        # last re-run case in CASES order.
        _save(records, meta)
    finally:
        await manager.close()
    print(f"\nSaved {len(records)} examples to {OUT_DIR}")


if __name__ == "__main__":
    asyncio.run(main(set(sys.argv[1:])))

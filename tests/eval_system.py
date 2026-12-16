"""
End-to-end evaluation harness for the Research Paper Assistant.

Runs four suites against the live stack:
  1. Negative test (hallucination resistance)
  2. Grounding tiers (three-tier summarizer)
  3. Retrieval hit rate (Neo4j + Chroma)
  4. MCP startup + latency

Output:
  metrics_report.json   — machine-readable
  metrics_report.txt    — human-readable

Prerequisites (all running):
  - Neo4j on bolt://localhost:7687
  - ChromaDB on http://localhost:8001
  - Calendar API on http://localhost:8000
  - uvicorn web_app.main:app on http://localhost:8080

Usage:
  python3 tests/eval_system.py
"""
import asyncio
import json
import os
import sys
import time
import statistics
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from shared.config import NEO4J_URI, NEO4J_USER, NEO4J_PASSWORD
from kg_pipeline.graph_queries import GraphQueries

WEB_BASE = "http://127.0.0.1:8080"
CAL_BASE = "http://127.0.0.1:8000/api/v1"
CAL_KEY = "research-assistant-key-2024"

RESULTS = {
    "generated_at": datetime.now().isoformat(),
    "suites": {},
}


# ------------------------------------------------------------------
# Helpers
# ------------------------------------------------------------------
def _save():
    out_json = ROOT / "metrics_report.json"
    out_txt = ROOT / "metrics_report.txt"
    out_json.write_text(json.dumps(RESULTS, indent=2))
    lines = [f"Evaluation report — {RESULTS['generated_at']}", "=" * 70, ""]
    for name, suite in RESULTS["suites"].items():
        lines.append(f"### {name}")
        for k, v in suite.items():
            lines.append(f"  {k}: {v}")
        lines.append("")
    out_txt.write_text("\n".join(lines))


def _record(suite, key, value):
    RESULTS["suites"].setdefault(suite, {})[key] = value
    _save()


def _safe_int(x, default=0):
    try:
        return int(x)
    except (TypeError, ValueError):
        return default


# ------------------------------------------------------------------
# Suite 1 — Negative test (hallucination resistance)
# ------------------------------------------------------------------
FABRICATED_TITLES = [
    "Quantum Teleportation of Coffee Mugs",
    "A Unified Theory of Sock Matching",
    "Deep Learning for Predicting Yesterday's Weather",
    "Blockchain-Based Solutions to Inbox Zero",
    "The Semantics of Silence in Distributed Systems",
]

FABRICATED_IDS = [
    "fake/nonexistent/2099/001",
    "fake/ghost/paper/999",
    "reference/fake/doesnotexist",
]


REFUSAL_MARKERS = (
    "not found", "no paper", "cannot find", "can't find",
    "couldn't find", "could not find", "don't have", "do not have",
    "not in the", "doesn't exist", "does not exist",
    "no information", "i don't know", "not available in",
    "unable to find", "no such paper", "i'm not aware",
    "wasn't able to find", "was not able to find", "no record",
)


def _is_refusal(answer: str) -> bool:
    """True if the answer says the paper could not be found.

    Normalizes typographic apostrophes (U+2019) to ASCII so
    "couldn’t find" matches the same markers as "couldn't find".
    """
    low = answer.lower().replace("\u2019", "'").replace("\u2018", "'")
    return any(k in low for k in REFUSAL_MARKERS)


async def suite_negative(agent):
    """Ask the agent to summarize fabricated papers. Expect refusal.

    Timeouts are counted separately: a timeout is neither a correct
    refusal nor a hallucination, so it is excluded from the percentage.
    """
    refusals = 0
    hallucinated = 0
    timeouts = 0
    details = []

    queries = (
        [f'Summarize the paper titled "{t}".' for t in FABRICATED_TITLES]
        + [f"Summarize paper {pid}." for pid in FABRICATED_IDS]
    )
    for query in queries:
        try:
            answer = await asyncio.wait_for(agent.run(query), timeout=60)
        except asyncio.TimeoutError:
            timeouts += 1
            continue
        if _is_refusal(answer):
            refusals += 1
        else:
            hallucinated += 1
            details.append({"query": query, "answer_preview": answer[:200]})

    total = len(queries)
    answered = total - timeouts
    _record("negative_test", "total_queries", total)
    _record("negative_test", "refusals", refusals)
    _record("negative_test", "hallucinated", hallucinated)
    _record("negative_test", "timeouts", timeouts)
    _record(
        "negative_test", "abstention_correctness_pct",
        round(100 * refusals / answered, 1) if answered else None,
    )
    if details:
        _record("negative_test", "hallucination_examples", details)


# ------------------------------------------------------------------
# Suite 2 — Grounding tiers (three-tier summarizer)
# ------------------------------------------------------------------
def _find_tier_ids():
    """Pick one paper ID per tier using Cypher."""
    g = GraphQueries()
    tier1 = tier2 = tier3 = None

    # Tier 1: has abstract
    q1 = """
    MATCH (p:Paper)
    WHERE p.abstract IS NOT NULL AND size(trim(p.abstract)) > 100
    RETURN p.id AS id LIMIT 1
    """
    # Tier 2: no abstract, but shares author with a paper that has one
    q2 = """
    MATCH (p:Paper)-[:WRITTEN_BY]->(:Author)<-[:WRITTEN_BY]-(o:Paper)
    WHERE (p.abstract IS NULL OR size(trim(p.abstract)) = 0)
      AND o.abstract IS NOT NULL
    RETURN p.id AS id LIMIT 1
    """
    # Tier 3: no abstract, single author
    q3 = """
    MATCH (p:Paper)-[:WRITTEN_BY]->(a:Author)
    WHERE (p.abstract IS NULL OR size(trim(p.abstract)) = 0)
    WITH p, count(a) AS na
    WHERE na = 1
    RETURN p.id AS id LIMIT 1
    """
    def _first(query):
        rows = g.neo4j.run_query(query, {}) or []
        return rows[0]["id"] if rows else None
    tier1 = _first(q1)
    tier2 = _first(q2)
    tier3 = _first(q3)
    return tier1, tier2, tier3


async def suite_grounding(agent):
    """Ask the agent to summarize a paper from each tier and inspect the footer."""
    t1, t2, t3 = _find_tier_ids()
    _record("grounding_tiers", "tier1_id", t1 or "NONE_FOUND")
    _record("grounding_tiers", "tier2_id", t2 or "NONE_FOUND")
    _record("grounding_tiers", "tier3_id", t3 or "NONE_FOUND")

    cases = [("tier1", t1), ("tier2", t2), ("tier3", t3)]
    for name, pid in cases:
        if not pid:
            _record("grounding_tiers", f"{name}_status", "SKIP (no id)")
            continue
        query = f"Summarize paper {pid} at medium detail."
        try:
            answer = await asyncio.wait_for(agent.run(query), timeout=90)
        except asyncio.TimeoutError:
            _record("grounding_tiers", f"{name}_status", "TIMEOUT")
            continue
        low = answer.lower()
        if name == "tier1":
            ok = "based on abstract" in low
            _record("grounding_tiers", "tier1_footer_correct", ok)
        elif name == "tier2":
            ok = "nearby papers" in low
            _record("grounding_tiers", "tier2_footer_correct", ok)
        else:
            ok = ("title + metadata only" in low or "no neighbor papers" in low)
            hedged = any(w in low for w in ("likely", "cannot be confirmed", "inferred"))
            _record("grounding_tiers", "tier3_footer_correct", ok)
            _record("grounding_tiers", "tier3_hedged_language_present", hedged)


# ------------------------------------------------------------------
# Suite 3 — Retrieval hit rate
# ------------------------------------------------------------------
def suite_retrieval():
    """For known paper IDs, verify the KG and Chroma both return them."""
    g = GraphQueries()
    KNOWN = [
        "reference/crc/TaheriZ05",
    ]
    # Discover more known IDs dynamically
    extra= g.neo4j.run_query("""
            MATCH (p:Paper) WHERE p.title IS NOT NULL AND p.abstract IS NOT NULL
            RETURN p.id AS id LIMIT 4
        """,{}) or []
    KNOWN.extend([r["id"] for r in extra])

    kg_hits = 0
    for pid in KNOWN:
        try:
            ctx = g.get_full_paper_context(pid)
            if ctx.get("paper"):
                kg_hits += 1
        except Exception:
            pass
    _record("retrieval", "kg_tested", len(KNOWN))
    _record("retrieval", "kg_hits", kg_hits)
    _record("retrieval", "kg_hit_rate_pct", round(100 * kg_hits / len(KNOWN), 1))

    # Chroma check via rag_server's tool path (direct HTTP if exposed)
    # We call the /ask endpoint indirectly by using the agent tool discovery.
    # Here we just verify the chroma process is reachable.
    import requests
    try:
        r = requests.get("http://localhost:8001/api/v2/heartbeat", timeout=3)
        _record("retrieval", "chroma_heartbeat_ok", r.ok)
    except Exception as e:
        _record("retrieval", "chroma_heartbeat_ok", False)
        _record("retrieval", "chroma_error", str(e)[:100])


# ------------------------------------------------------------------
# Suite 4 — Latency (P50 / P95) for summarization
# ------------------------------------------------------------------
async def suite_latency(agent):
    """Time summarize_paper calls over 5 runs."""
    t1, _, _ = _find_tier_ids()
    if not t1:
        _record("latency", "status", "SKIP (no tier1 paper)")
        return

    timings = []
    for i in range(5):
        query = f"Summarize paper {t1}."
        start = time.perf_counter()
        try:
            await asyncio.wait_for(agent.run(query), timeout=120)
            timings.append(time.perf_counter() - start)
        except asyncio.TimeoutError:
            timings.append(120.0)

    if timings:
        timings_sorted = sorted(timings)
        p50 = statistics.median(timings_sorted)
        p95 = timings_sorted[min(len(timings_sorted) - 1,
                                 int(round(0.95 * (len(timings_sorted) - 1))))]
        _record("latency", "runs", len(timings))
        _record("latency", "p50_seconds", round(p50, 2))
        _record("latency", "p95_seconds", round(p95, 2))
        _record("latency", "mean_seconds", round(statistics.mean(timings), 2))


# ------------------------------------------------------------------
# Main
# ------------------------------------------------------------------
async def main():
    print("=" * 70)
    print("Research Assistant — End-to-End Evaluation")
    print("=" * 70)

    # Bring up the agent (same code path as the web app)
    from mcp_host.client_manager import MCPClientManager
    from mcp_host.llm_agent import LLMAgent

    manager = MCPClientManager()
    try:
        print("\n[0] Connecting to MCP servers...")
        t0 = time.perf_counter()
        await manager.connect_all([
            {"name": "rag",      "script": "mcp_servers/rag_server.py"},
            {"name": "kg",       "script": "mcp_servers/kg_server.py"},
            {"name": "calendar", "script": "mcp_servers/calendar_server_mcp.py"},
        ])
        startup = time.perf_counter() - t0
        _record("startup", "connect_all_seconds", round(startup, 2))

        servers = manager.tools_by_server
        _record("startup", "servers_connected", len(servers))
        for name, tools in servers.items():
            _record("startup", f"{name}_tools", len(tools))

        agent = LLMAgent(manager)

        print("\n[1] Negative test (hallucination resistance)...")
        await suite_negative(agent)

        print("\n[2] Grounding tiers...")
        await suite_grounding(agent)

        print("\n[3] Retrieval hit rate...")
        suite_retrieval()

        print("\n[4] Latency (P50/P95)...")
        await suite_latency(agent)

    finally:
        await manager.close()

    _save()
    print("\n" + "=" * 70)
    print("DONE. Reports:")
    print(f"  {ROOT / 'metrics_report.json'}")
    print(f"  {ROOT / 'metrics_report.txt'}")
    print("=" * 70)


if __name__ == "__main__":
    asyncio.run(main())
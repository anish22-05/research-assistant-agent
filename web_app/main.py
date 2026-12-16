"""
Web app: research assistant UI with dynamic calendar.
"""
from fastapi import FastAPI, Request, Form, HTTPException
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates
from contextlib import asynccontextmanager
import asyncio
import sys

import httpx
from neo4j import GraphDatabase
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from mcp_host.client_manager import MCPClientManager
from mcp_host.llm_agent import LLMAgent
# All settings come from shared/config.py, which loads .env. No secrets in code.
from shared.config import (
    CALENDAR_API_URL, CALENDAR_API_KEY,
    NEO4J_URI, NEO4J_USER, NEO4J_PASSWORD,
)

# ------------------------------------------------------------------
# Calendar API client (direct HTTP — no LLM in the loop)
# ------------------------------------------------------------------
# These helpers are called from async routes, so they must not block the
# event loop. One shared httpx.AsyncClient (created in lifespan) reuses
# connections; a blocking requests.get() here would freeze every other
# request (including /ask) until the calendar API answered.
CAL_API = CALENDAR_API_URL
CAL_KEY = CALENDAR_API_KEY
CAL_TIMEOUT = 5

_http: httpx.AsyncClient | None = None
_neo4j_driver = None


async def _cal_request(method: str, path: str, params: dict | None = None) -> dict:
    """Send one request to the calendar API; never raises (errors as data)."""
    if _http is None:
        return {"success": False, "error": "HTTP client not initialised"}
    try:
        r = await _http.request(method, f"{CAL_API}/{path}", params=params)
        return r.json() if r.is_success else {"success": False, "error": r.text}
    except (httpx.HTTPError, ValueError) as e:
        return {"success": False, "error": str(e)}


async def cal_get(path: str, params: dict | None = None) -> dict:
    return await _cal_request("GET", path, params)


async def cal_patch(path: str, params: dict | None = None) -> dict:
    return await _cal_request("PATCH", path, params)


async def cal_delete(path: str) -> dict:
    return await _cal_request("DELETE", path)


# ------------------------------------------------------------------
# Neo4j authors lookup for the today panel (best-effort)
# ------------------------------------------------------------------
def _fetch_authors_sync(paper_ids: list[str]) -> dict[str, list[str]]:
    """Blocking Neo4j lookup: {paper_id: [author names]} in ONE query."""
    if not paper_ids or _neo4j_driver is None:
        return {}
    try:
        with _neo4j_driver.session() as s:
            rows = s.run(
                "UNWIND $ids AS pid "
                "MATCH (p:Paper {id: pid})-[:WRITTEN_BY]->(a:Author) "
                "WITH pid, a.name AS name ORDER BY name "
                "RETURN pid, collect(name) AS names",
                ids=paper_ids,
            ).data()
        return {r["pid"]: [n for n in r["names"] if n] for r in rows}
    except Exception:
        return {}


async def fetch_authors(paper_ids: list[str]) -> dict[str, list[str]]:
    """Run the sync Neo4j driver in a worker thread so the event loop stays free."""
    return await asyncio.to_thread(_fetch_authors_sync, paper_ids)


# ------------------------------------------------------------------
# Lifespan: MCP servers + shared HTTP client + Neo4j driver
# ------------------------------------------------------------------
@asynccontextmanager
async def lifespan(app: FastAPI):
    global _http, _neo4j_driver
    _http = httpx.AsyncClient(headers={"X-API-Key": CAL_KEY}, timeout=CAL_TIMEOUT)
    try:
        # One driver for the app's lifetime (it pools connections and is
        # thread-safe); creating one per request is slow.
        _neo4j_driver = GraphDatabase.driver(NEO4J_URI, auth=(NEO4J_USER, NEO4J_PASSWORD))
    except Exception:
        _neo4j_driver = None
    manager = MCPClientManager()
    try:
        await manager.connect_all([
            {"name": "rag",      "script": "mcp_servers/rag_server.py"},
            {"name": "kg",       "script": "mcp_servers/kg_server.py"},
            {"name": "calendar", "script": "mcp_servers/calendar_server_mcp.py"},
        ])
        app.state.agent = LLMAgent(manager)
        yield
    finally:
        await manager.close()
        await _http.aclose()
        if _neo4j_driver is not None:
            _neo4j_driver.close()


app = FastAPI(lifespan=lifespan)
templates = Jinja2Templates(directory="web_app/templates")


# ------------------------------------------------------------------
# Pages
# ------------------------------------------------------------------
@app.get("/", response_class=HTMLResponse)
async def index(request: Request):
    return templates.TemplateResponse(request=request, name="index.html",
                                      context={"request": request})


@app.post("/ask", response_class=HTMLResponse)
async def ask(request: Request, query: str = Form(...)):
    agent = request.app.state.agent
    answer = await agent.run(query)
    return templates.TemplateResponse(request=request, name="result.html",
                                      context={"request": request, "answer": answer})


# ------------------------------------------------------------------
# Calendar fragments
# ------------------------------------------------------------------
@app.get("/calendar/week", response_class=HTMLResponse)
async def calendar_week(request: Request):
    """Current week (Mon–Sun), today highlighted, with per-day event counts."""
    today = datetime.now().date()
    monday = today - timedelta(days=today.weekday())
    dates = [monday + timedelta(days=i) for i in range(7)]
    # Fetch all 7 days concurrently instead of one after another.
    results = await asyncio.gather(
        *(cal_get("events", {"date": d.isoformat()}) for d in dates)
    )
    days = []
    for d, res in zip(dates, results):
        day_events = res.get("events", [])
        days.append({
            "date": d,
            "iso": d.isoformat(),
            "weekday": d.strftime("%a"),
            "daynum": d.day,
            "is_today": d == today,
            "events": day_events,
        })
    return templates.TemplateResponse(
        request=request, name="_week.html", context={"request": request, "days": days}
    )


@app.get("/calendar/today", response_class=HTMLResponse)
async def calendar_today(request: Request):
    """Today's undismissed readings with authors, for the panel below the calendar."""
    events = (await cal_get("events/today")).get("events", [])
    paper_ids = [e["paper_id"] for e in events if e.get("paper_id")]
    authors_by_id = await fetch_authors(paper_ids)
    enriched = []
    for e in events:
        enriched.append({
            **e,
            "authors": authors_by_id.get(e.get("paper_id") or "", []),
        })
    return templates.TemplateResponse(
        request=request, name="_today.html",
        context={"request": request, "events": enriched,
                 "today_label": datetime.now().strftime("%A, %d %b %Y")}
    )


# ------------------------------------------------------------------
# Calendar actions (called by HTMX buttons)
# ------------------------------------------------------------------
@app.patch("/calendar/{event_id}/dismiss")
async def calendar_dismiss(request: Request, event_id: int):
    await cal_patch(f"events/{event_id}/dismiss")
    # Return the refreshed panel so the item disappears immediately
    return await calendar_today(request)


@app.patch("/calendar/{event_id}/status")
async def calendar_status(request: Request, event_id: int, status: str):
    await cal_patch(f"events/{event_id}/status", {"status": status})
    return await calendar_today(request)


@app.patch("/calendar/{event_id}/reschedule")
async def calendar_reschedule(request: Request, event_id: int,
                              date: str = Form(...), time: str = Form("")):
    await cal_patch(f"events/{event_id}/reschedule", {"date": date, "time": time})
    # Return both panels so the calendar and today list stay in sync
    return await calendar_today(request)


@app.delete("/calendar/{event_id}")
async def calendar_delete(request: Request, event_id: int):
    await cal_delete(f"events/{event_id}")
    return await calendar_today(request)
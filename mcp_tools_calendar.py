"""
MCP tools using the custom calendar API
Maps to the simplified calendar API:
    POST /api/v1/events?title=&date=&time=&paper_id=&paper_title=
    GET /api/v1/events?date=YYYY-MM-DD
    GET /api/v1/events/today
    GET /api/v1/events/{id}
    PATCH /api/v1/events/{id}/reschedule?date=&time=
    PATCH /api/v1/events/{id}/status?status=done|cancelled|scheduled
    PATCH /api/v1/events/{id}/dismiss
    DELETE /api/v1/events/{id}
"""
import re
import requests
from typing import Optional, Dict, List
# API Configuration
API_BASE_URL= "http://localhost:8000/api/v1"
API_KEY = "research-assistant-key-2024"
DEFAULT_TIMEOUT = 10
_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_TIME_RE = re.compile(r"^\d{2}:\d{2}$")

def _call_api(method: str, endpoint: str, params: Optional[Dict]=None) -> Dict:
    """
    Make a request to the calendar service.
    All parameters go on the query string - the simplified API takes
    query params, not json bodies.
    """
    headers = {"X-API-Key": API_KEY}
    url = f"{API_BASE_URL}/{endpoint.lstrip('/')}"
    method = method.upper()
    try:
        if method == "GET":
            resp = requests.get(url, headers=headers, params=params,timeout=DEFAULT_TIMEOUT)
        elif method == "POST":
            resp = requests.post(url, headers=headers, params= params, timeout=DEFAULT_TIMEOUT)
        elif method == "POST":
            resp = requests.post(url, headers=headers, params=params, timeout=DEFAULT_TIMEOUT)
        elif method == "PATCH":
            resp = requests.patch(url, headers=headers, params= params, timeout=DEFAULT_TIMEOUT)
        elif method == "DELETE":
            resp = requests.delete(url, headers=headers, params=params, timeout= DEFAULT_TIMEOUT)
        else:
            return {"success": False, "error": f"Unsupported method: {method}"}
    except requests.RequestException as e:
        return {"success": False, "error": f"Calendar API unreachable: {e}"}
    try:
        payload = resp.json()
    except ValueError:
        payload = {"success": False, "error": f"Non-JSON response ({resp.status_code})"}
    if not resp.ok:
        payload.setdefault("success",False)
        payload.setdefault("http_status", resp.status_code)
    return payload
# Validation helpers
def _validate_date(date: str) -> Optional[str]:
    if not date or not _DATE_RE.match(date):
        return "date must be YYYY-MM-DD"
    return None
def _validate_time(time:str) -> Optional[str]:
    if time == "":
        return None
    if not _TIME_RE.match(time):
        return "time must be HH:MM or empty"
    return None
# MCP tools-----------
def schedule_paper_reading(paper_id: str, paper_title: str, date: str, time: str="",)-> Dict:
    """Schedule a paper reading session.
    Args:
        paper_id: Paper id from the knowledge graph / chromadb
        paper_title: Human-readable title
        date: 'YYYY-MM-DD'
        time: "HH:MM'(optional)
    Returns:
        Created event dict
    """
    err = _validate_date(date) or _validate_time(time)
    if err:
        return {"success": False, "error": err}
    params = {
        "title": f"Read: {paper_title[:80]}" if paper_title else "Reading session",
        "date": date,
        "time": time,
        "paper_id": paper_id or "",
        "paper_title": paper_title or "",
    }
    return _call_api("POST","events",params)
def get_today_events() -> List[Dict]:
    """Today's scheduled, undismissed events."""
    result = _call_api("GET", "events/today")
    return result.get("events",[]) if result.get("success") else []
def get_events_by_date(date: str) -> List[Dict]:
    """All events on a specific 'YYYY-MM-DD'"""
    if _validate_date(date):
        return []
    result = _call_api("GET","events",{"date": date})
    return result.get("events",[]) if result.get("success") else []
def get_event(event_id: int) -> Optional[Dict]:
    """Fetch one event by ID."""
    result = _call_api("GET",f"events/{event_id}")
    return result.get("event") if result.get("success") else None
def reschedule_event(event_id: int, date: str, time:str) -> Dict:
    """Move an event to a different date/time."""
    err = _validate_date(date) or _validate_time(time)
    if err:
        return {"success": False, "error": err}
    return _call_api("PATCH", f"events/{event_id}/reschedule",{"date": date, "time":time})
def mark_event_status(event_id: int, status: str) -> Dict:
    """Mark an event scheduled | done | cancelled"""
    if status not in ("scheduled", "done", "cancelled"):
        return {"success": False, "error": "status must be schedule"}
    return _call_api("PATCH", f"events/{event_id}/status",{"status": status})
def dismiss_event(event_id: int) ->Dict:
    """Dismiss the popup notification for an event."""
    return _call_api("PATCH", f"events/{event_id}/dismiss")
def delete_event(event_id: int) -> bool:
    """Delete a calendar event."""
    result = _call_api("DELETE", f"events/{event_id}")
    return bool(result.get("success", False))

                                   


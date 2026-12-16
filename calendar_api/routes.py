"""
FastAPI routes for the calendar service - simplified
"""
import re
from typing import Optional
from datetime import datetime
from fastapi import APIRouter , HTTPException, Depends, Query
from .models import Event
from .database import Calendardatabase
from .auth import validate_api_key

router = APIRouter()
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
TIME_RE = re.compile(r"^\d{2}:\d{2}$")

def _check_date(value:str, field:str="date") ->str:
    if not DATE_RE.match(value):
        raise HTTPException(status_code=400, detail=f"{field} must be YYYY-MM-DD")
    try:
        datetime.strptime(value, "%Y-%m-%d")
    except ValueError:
        raise HTTPException(status_code=400, detail=f"{field} is not a real date")
    return value
def _check_time(value:str) -> str:
    if value == "":
        return value
    if not TIME_RE.match(value):
        raise HTTPException(status_code=400, detail="time must be HH:MM or empty")
    try:
        datetime.strptime(value,"%H:%M")
    except ValueError:
        raise HTTPException(status_code=400, detail="time is not a real time")
    return value
#----Read routes
@router.get("/events/today", response_model=dict)
async def get_today_events(api_key: str = Depends(validate_api_key)):
    """Today's scheduled, undismissed events."""
    db = Calendardatabase()
    events = db.get_today_events()
    return {'success': True, 'count': len(events),
            'events': [e.to_dict() for e in events]}
@router.get("/events", response_model=dict)
async def get_events(
    date: Optional[str] = Query(None, description="YYYY-MM-DD"),
    api_key:str = Depends(validate_api_key),
):
    """List events, optionally filtered by date."""
    if date:
        _check_date(date)
    db = Calendardatabase()
    events = db.get_events(date)
    return {'success': True, 'count': len(events),
            'events': [e.to_dict() for e in events]}
@router.get("/events/{event_id}",response_model=dict)
async def get_event(event_id: int, api_key: str = Depends(validate_api_key)):
    db = Calendardatabase()
    event = db.get_event(event_id)
    if not event:
        raise HTTPException(status_code=404, detail="Event not found")
    return {'success': True, 'event': event.to_dict()}
#-----Create
@router.post("/events", response_model=dict)
async def create_event(
    title: str,
    date: str, 
    time: str="",
    paper_id: str = "",
    paper_title: str = "",
    api_key: str = Depends(validate_api_key),
):
    """Schedule a new reading/study event."""
    _check_date(date)
    _check_time(time)
    db = Calendardatabase()
    event = Event(
        title=title,
        paper_id=paper_id or None,
        paper_title = paper_title,
        date = date,
        time = time,
        status = "scheduled",
        dismissed = 0,
    )
    created = db.create_event(event)
    return {'success': True, 'event': created.to_dict()}
#-----Updater / reschedule / status / dismiss / delete
@router.patch("/events/{event_id}/reschedule", response_model=dict)
async def reschedule_event(
    event_id: int,
    date: str = Query(...,description="YYYY-MM-DD"),
    time: str = Query("",description="HH:MM or empty"),
    api_key: str = Depends(validate_api_key),
):
    """Move an event to a different date/time."""
    _check_date(date)
    _check_time(time)
    db = Calendardatabase()
    if not db.get_event(event_id):
        raise HTTPException(status_code=404, detail="Event not found")
    db.reschedule_event(event_id, date, time)
    return {'success': True, 'event': db.get_event(event_id).to_dict()}
@router.patch("/events/{event_id}/status", response_model=dict)
async def update_status(
    event_id: int,
    status: str = Query(..., pattern="^(scheduled|done|cancelled)$"),
    api_key: str = Depends(validate_api_key)
):
    """Mark an event scheduled / done / cancelled."""
    db = Calendardatabase()
    if not db.set_status(event_id, status):
        raise HTTPException(status_code=404, detail="Event not found")
    return {'success': True, 'event': db.get_event(event_id).to_dict()}
@router.patch("/events/{event_id}/dismiss", response_model=dict)
async def dismiss_event(event_id: int, api_key: str = Depends(validate_api_key)):
    """Dismiss the popup modification for an event."""
    db = Calendardatabase()
    if not db.dismiss_event(event_id):
        raise HTTPException(status_code=404, detail="Event not found")
    return {'success': True, 'message': f"Event {event_id} dismissed"}
@router.delete("/events/{event_id}", response_model=dict)
async def delete_event(event_id: int, api_key: str = Depends(validate_api_key)):
    db = Calendardatabase()
    if not db.delete_event(event_id):
        raise HTTPException(status_code=404, detail="Event not found")
    return {'success': True, 'message': f"Event {event_id} deleted"}

                          


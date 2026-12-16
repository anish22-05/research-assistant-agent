"""
Mcp Server for calendar operations.
RESPONSIBILITY:
    - Expose calendar scheduling as MCP tools.
    - Adapter between MCP protocol and the HTTP calendar API.
    - Delegate all buisness logic to mcp_tools_calendar.py.
"""
import sys
from pathlib import Path

# Make project root importable from the subprocess
sys.path.insert(0,str(Path(__file__).resolve().parent.parent))

from mcp.server import MCPServer 
from mcp.types import TextContent

from shared.config import CALENDAR_API_URL, CALENDAR_API_KEY
from shared.logging_setup import setup_logger

from mcp_tools_calendar import (
    schedule_paper_reading,
    get_today_events,
    get_events_by_date,
    reschedule_event,
    mark_event_status,
    dismiss_event,
    delete_event,
)
logger = setup_logger("calendar_server_mcp")
logger.info(f"Calendar API URL: {CALENDAR_API_URL}")
logger.info(f"Calendar API KEY: {CALENDAR_API_KEY[:8]}...")
mcp = MCPServer("calendar-server")

#----Tool 1: schedule_reading
@mcp.tool()
def schedule_reading(paper_id: str, paper_title: str, date: str, time: str = "") -> list:
    """
    Schedule a research paper reading session in the calendar.
    Creates a calendar event with the paepr's title and the choosen date/time.
    use this when the user wants to plan dedicated time to read a specific paper.
    Args:
        paper_id: The paper's ID from search_papers or explore_paper.
        paper_title: The paper's title.
        date: Date in YYYY-MM-DD format.
        time: Time in HH:MM 24-hour format
    """
    logger.info(f"schedule_reading: paper='{paper_title[:40]}...' date={date} time={time}")
    try:
        result = schedule_paper_reading(
            paper_id = paper_id,
            paper_title = paper_title,
            date = date,
            time = time,
        )
        if result.get("success"):
            event = result.get("event", {})
            output = [
                "**Reading Session Scheduled!**",
                "=" * 40,
                f"Paper: {paper_title[:60]}",
                f"Date: {date}",
                f"Time: {time or '(anytime)'}",
                f"Event ID: {event.get('id','?')}",
                "",
                "**Reading Tips:**",
                "1. Read the abstract first",
                "2. Focus on methodology",
                "3. Note key findings",
                "4. Write follow-up questions",
            ]
            return [TextContent(type="text",text="\n".join(output))]
        return [TextContent(
            type = "text",
            text=(f"Failed to schedule reading session.\n\n"
                  f"Reason: {result.get('error', 'Unknown error')}\n\n"
                  f"Tip: Verify the calendar API is running at {CALENDAR_API_URL}."),
        )]
    except Exception as e:
        logger.error(f"schedule_reading failed: {e}")
        return [TextContent(type="text", text=f"Error scheduling session: {e}")]
#---Tool 2: get_reading_schedule 
@mcp.tool()

def get_reading_schedule(date: str) -> list:
    """
    List: reading session for a specific date.
    Args:
        date: YYYY-MM-DD.
    """
    logger.info(f"get_reading_schedule: date={date}")
    try:
        events = get_events_by_date(date)
        if not events:
            return [TextContent(
                type ="text",
                text=(f"No reading sessions scheduled for {date}.\n\n"
                      f"Tip: use 'schedule_reading' to add one."),
            )]
        output = [f"**Reading Schedule for {date}**", "=" * 40]
        for e in events:
            t = e.get("time") or "(anytime)"
            status = e.get("status", "scheduled")
            output.append(
                f"{t} [{status}] {e.get('paper_title') or e.get('title', '')}"
            )
        output.append("")
        output.append(f"Total: {len(events)} session(s)")
        return [TextContent(type="text", text="\n".join(output))]
    except Exception as e:
        logger.error(f"get_reading_schedule failed: {e}")
        return [TextContent(type="text",text=f"Error fetching schedule: {e}")]
#---Tool 3: get_today_reading 
@mcp.tool()
def get_today_reading() -> list:
    """
    List today's reading sessions that have not been dismissed.
    Use this when the user asks what they should read today.
    """
    try:
        events = get_today_events()
        if not events:
            return [TextContent(type="text", text="Nothing scheduled for today.")]
        output = ["**Today's Reading**", "=" *40]
        for e in events:
            t = e.get("time") or "(anytime)"
            output.append(f"[id={e.get('id')}] {t} {e.get('paper_title') or e.get('title','')}")
        return [TextContent(type="text", text="\n".join(output))]
    except Exception as e:
        logger.error(f"get_today_reading failed: {e}")
        return [TextContent(type="text", text=f"Error: {e}")]
#---Tool 4: reschedule_reading
@mcp.tool()
def reschedule_reading(event_id: int, date: str, time: str = "")-> list:
    """
    Move as existing reading session to a different date/time.
    Args: 
        event_id: numeric id returned by schedule_reading / get_reading_schedule.
        date: new YYYY-MM-DD.
        time: new HH:MM
    """
    try:
        result = reschedule_event(event_id, date, time)
        if result.get("success"):
            return [TextContent(
                type = "text",
                text = f"Event {event_id} moved to {date} {time or '(anytime)'}.",
            )]
        return [TextContent(type="text", text=f"Reschedule failed: {result.get('error')}")]
    except Exception as e:
        return [TextContent(type="text", text=f"Error: {e}")]

#---Tool 5: mark_reading_status
@mcp.tool()
def mark_reading_status(event_id: int, status: str) -> list:
    """
    Mark a reading event as scheduled, done, or cancelled.
    """
    try:
        result = mark_event_status(event_id, status)
        if result.get("success"):
            return [TextContent(type="text",text=f"Event {event_id} marked {status}.")]
        return [TextContent(type="text", text=f"status update failed: {result.get('error')}")]
    except Exception as e:
        return [TextContent(type="text", text=f"Error: {e}")]
#---Tool 6: dismiss_reading_notification
@mcp.tool()
def dismiss_reading_notification(event_id: int) -> list:
    """
    Dismiss the popup notificaiton for a reading event.
    """
    try:
        result = dismiss_event(event_id)
        if result.get("success"):
            return [TextContent(type="text", text=f"Event {event_id} dismissed.")]
        return [TextContent(type="text", text=f"Dismiss failed: {result.get('error')}")]
    except Exception as e:
        return [TextContent(type="text", text=f"Error: {e}")]
#---Tool7: delete reading
@mcp.tool()
def delete_reading(event_id: int) -> list:
    """
    Delete a reading event entirely
    """
    try:
        if delete_event(event_id):
            return [TextContent(type="text", text=f"Event {event_id} deleted.")]
        return [TextContent(type="text", text=f"Event {event_id} not found.")]
    except Exception as e:
        return [TextContent(type="text", text=f"Error: {e}")]
#-----ENTRY POINT-----------
def main():
    logger.info("=" * 60)
    logger.info("Calendar Server starting")
    logger.info("=" * 60)
    mcp.run()
if __name__ == "__main__":
    main()
    
        



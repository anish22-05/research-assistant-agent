
"""
SQLite database operations — simplified schema.
"""
import sqlite3
from typing import List, Optional
from datetime import datetime
from .models import Event


class Calendardatabase:
    """Database operations for calendar events."""

    def __init__(self, db_path: str = "calender.db"):
        self.db_path = db_path
        self._init_db()

    # ---------------------------------------------------------------
    # Schema
    # ---------------------------------------------------------------
    def _init_db(self):
        """Create the table (or migrate an old one)."""
        with sqlite3.connect(self.db_path) as conn:
            cursor = conn.cursor()

            cursor.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name='events'"
            )
            exists = cursor.fetchone() is not None
            if exists:
                cols = {row[1] for row in cursor.execute("PRAGMA table_info(events)").fetchall()}
                if 'start_time' in cols or 'end_time' in cols:
                    cursor.execute("ALTER TABLE events RENAME TO events_legacy")
                    print("Migrated: old 'events' table moved to 'events_legacy'")

            cursor.execute("""
                CREATE TABLE IF NOT EXISTS events(
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    title TEXT NOT NULL,
                    paper_id TEXT,
                    paper_title TEXT,
                    event_date TEXT NOT NULL,
                    event_time TEXT DEFAULT '',
                    status TEXT DEFAULT 'scheduled',
                    dismissed INTEGER DEFAULT 0,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
            """)
            conn.commit()

    def get_connection(self):
        return sqlite3.connect(self.db_path)

    # ---------------------------------------------------------------
    # CRUD
    # ---------------------------------------------------------------
    def create_event(self, event: Event) -> Event:
        with self.get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("""
                INSERT INTO events (
                    title, paper_id, paper_title,
                    event_date, event_time, status, dismissed,
                    created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                event.title, event.paper_id, event.paper_title,
                event.date, event.time, event.status, event.dismissed,
                event.created_at, event.updated_at,
            ))
            conn.commit()
            event.id = cursor.lastrowid
            return event

    def get_event(self, event_id: int) -> Optional[Event]:
        with self.get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT * FROM events WHERE id = ?", (event_id,))
            row = cursor.fetchone()
            return self._row_to_event(row) if row else None

    def get_events(self, date: Optional[str] = None) -> List[Event]:
        query = "SELECT * FROM events"
        params = []
        if date:
            query += " WHERE event_date = ?"
            params.append(date)
        query += " ORDER BY event_date ASC, event_time ASC"
        with self.get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute(query, params)
            return [self._row_to_event(r) for r in cursor.fetchall()]

    def get_today_events(self) -> List[Event]:
        today = datetime.now().date().isoformat()
        with self.get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("""
                SELECT * FROM events
                WHERE event_date = ?
                  AND (status = 'scheduled' OR status IS NULL)
                  AND (dismissed = 0 OR dismissed IS NULL)
                ORDER BY event_time ASC
            """, (today,))
            return [self._row_to_event(r) for r in cursor.fetchall()]

    def update_event(self, event_id: int, event: Event) -> Optional[Event]:
        event.updated_at = datetime.now().isoformat()
        with self.get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("""
                UPDATE events SET
                    title = ?, paper_id = ?, paper_title = ?,
                    event_date = ?, event_time = ?, status = ?,
                    updated_at = ?
                WHERE id = ?
            """, (
                event.title, event.paper_id, event.paper_title,
                event.date, event.time, event.status,
                event.updated_at, event_id,
            ))
            conn.commit()
            return self.get_event(event_id) if cursor.rowcount > 0 else None

    def delete_event(self, event_id: int) -> bool:
        with self.get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("DELETE FROM events WHERE id = ?", (event_id,))
            conn.commit()
            return cursor.rowcount > 0

    def reschedule_event(self, event_id: int, date: str, time: str = "") -> bool:
        # Moving a reading means it is planned again: reset status and
        # un-dismiss it, so it shows up in the reminder on the new date.
        with self.get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute(
                "UPDATE events SET event_date = ?, event_time = ?, status = 'scheduled', "
                "dismissed = 0, updated_at = ? WHERE id = ?",
                (date, time, datetime.now().isoformat(), event_id))
            conn.commit()
            return cursor.rowcount > 0

    def set_status(self, event_id: int, status: str) -> bool:
        with self.get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute(
                "UPDATE events SET status = ?, updated_at = ? WHERE id = ?",
                (status, datetime.now().isoformat(), event_id))
            conn.commit()
            return cursor.rowcount > 0

    def dismiss_event(self, event_id: int) -> bool:
        with self.get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute(
                "UPDATE events SET dismissed = 1, updated_at = ? WHERE id = ?",
                (datetime.now().isoformat(), event_id))
            conn.commit()
            return cursor.rowcount > 0

    def _row_to_event(self, row) -> Event:
        return Event(
            id=row[0], title=row[1],
            paper_id=row[2], paper_title=row[3],
            date=row[4], time=row[5] or '',
            status=row[6] or 'scheduled',
            dismissed=row[7] if row[7] is not None else 0,
            created_at=row[8], updated_at=row[9],
        )


    

"""
    Calendar event model.
"""
from datetime import datetime
from typing import Optional

class Event:
    """Calendar event model."""
    def __init__(
            self,
            id: Optional[int] = None,
            title: str = "",
            paper_id: Optional[str] = None,
            paper_title: str = "",
            date: str = "",
            time: str = "",
            status: str = "scheduled",
            dismissed: int = 0,
            created_at: Optional[str] = None,
            updated_at: Optional[str] = None,
    ):
        self.id = id
        self.title = title
        self.paper_id = paper_id
        self.paper_title = paper_title
        self.date = date
        self.time = time
        self.status = status
        self.dismissed = dismissed
        self.created_at = created_at or datetime.now().isoformat()
        self.updated_at = updated_at or datetime.now().isoformat()
    def to_dict(self) -> dict:
        return {
            'id': self.id,
            'title': self.title,
            'paper_id': self.paper_id,
            'paper_title': self.paper_title,
            'date': self.date,
            'time': self.time,
            'status': self.status,
            'dismissed': self.dismissed,
            'created_at': self.created_at,
            'updated_at': self.updated_at,
        }
    @classmethod
    def from_dict(cls, data: dict) -> 'Event':
        return cls(
            id=data.get('id'),
            title=data.get('title',''),
            paper_id=data.get('paper_id'),
            paper_title=data.get('paper_title',''),
            date=data.get('date',''),
            time=data.get('time',''),
            status=data.get('status','scheduled'),
            dismissed=data.get('dismissed',0),
            created_at=data.get('created_at'),
            updated_at=data.get('updated_at'),
        )
    
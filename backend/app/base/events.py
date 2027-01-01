"""Run events (the visible trace of a background job) and the system activity log."""

from __future__ import annotations

from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.base.utils import new_id, utcnow
from app.models import ActivityLog, RunEvent


class Emitter:
    """Appends events to a run and commits immediately, so the UI can follow progress live."""

    def __init__(self, session: Session, run_id: str):
        self.session = session
        self.run_id = run_id
        self._seq = session.execute(
            select(func.coalesce(func.max(RunEvent.seq), 0)).where(RunEvent.run_id == run_id)
        ).scalar_one()

    def __call__(self, kind: str, message: str, data: dict[str, Any] | None = None) -> None:
        self._seq += 1
        self.session.add(
            RunEvent(id=new_id(), run_id=self.run_id, seq=self._seq, kind=kind, message=message, data=data or {})
        )
        self.session.commit()


def log_activity(session: Session, kind: str, message: str, data: dict[str, Any] | None = None) -> None:
    session.add(ActivityLog(id=new_id(), kind=kind, message=message, data=data or {}, created_at=utcnow()))
    session.flush()


def recent_activity(session: Session, limit: int = 50) -> list[ActivityLog]:
    return list(session.execute(select(ActivityLog).order_by(ActivityLog.created_at.desc()).limit(limit)).scalars())

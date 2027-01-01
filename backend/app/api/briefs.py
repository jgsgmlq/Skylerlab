"""The briefs as the home page and 探索 › 简报 read them: every finished daily scan with what it wrote."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api import get_session
from app.models import Run
from app.schemas.me import (
    BriefsResponse,
)
from app.serializers import run_detail

router = APIRouter(prefix="/briefs", tags=["briefs"])
routers = [router]


@router.get("", response_model=BriefsResponse)
def list_briefs(
    session: Session = Depends(get_session), scope: str | None = None, limit: int = 30, full: int = 100
) -> dict[str, Any]:
    """Finished radar scans, newest first: each with its counts, lines, article and sources, without its event log.

    One request gives the home page and the list of past briefs what they need; ``/runs/{id}`` would cost one
    request per brief and carry the events along. Only the newest ``full`` carry the whole result; the rest keep
    the counts and the lines and say ``trimmed``, and are read in full when one is opened."""
    stmt = select(Run).where(Run.type == "radar", Run.status == "completed")
    if scope in ("industry", "agent"):
        stmt = stmt.where(Run.scope == scope)
    rows = session.execute(stmt.order_by(Run.created_at.desc()).limit(max(1, min(limit, 100)))).scalars()
    briefs = []
    for index, row in enumerate(rows):
        data = run_detail(row, [])
        del data["events"]
        if index >= max(0, full):
            brief = (data["result"] or {}).get("brief") or {}
            data["result"] = {"brief": {key: brief.get(key) for key in ("counts", "lines", "since")}}
            data["trimmed"] = True
        briefs.append(data)
    return {"briefs": briefs}

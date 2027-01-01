"""System: configuration status, connection checks, sample data and the activity log."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from typing import Any

from fastapi import APIRouter, Depends, Request
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app import __version__
from app.api import get_services, get_session
from app.base.events import recent_activity
from app.base.preferences import get_preferences
from app.base.utils import utcnow
from app.collect.analysis import analyze_items
from app.collect.backlog import worth_analysing
from app.knowledge import signal
from app.models import Item, Run, RunEvent
from app.pipeline.seed import load_demo_papers
from app.schemas.base import (
    ModelsResponse,
    SystemStatus,
)
from app.serializers import active_run, activity_dict

router = APIRouter(prefix="/system", tags=["system"])
routers = [router]


@router.get("/status", response_model=SystemStatus)
def status(services=Depends(get_services), session: Session = Depends(get_session)) -> dict[str, Any]:
    prefs = get_preferences(session)

    def count(model: Any, *conditions: Any) -> int:
        stmt = select(func.count()).select_from(model)
        return int(session.execute(stmt.where(*conditions) if conditions else stmt).scalar_one())

    def last_event(run: Run) -> RunEvent | None:
        stmt = select(RunEvent).where(RunEvent.run_id == run.id).order_by(RunEvent.seq.desc())
        return session.execute(stmt).scalars().first()

    active = session.execute(
        select(Run).where(Run.status.in_(("queued", "running"))).order_by(Run.created_at)
    ).scalars()
    return {
        "app": {"name": services.settings.app_name, "version": __version__, "today": f"{utcnow():%Y-%m-%d}"},
        "llm": services.describe_llm(),
        "demo_mode": services.is_demo,
        "search": services.search.status(),
        "groups": services.search.groups(),
        "auto_scan": bool(prefs["auto_scan"]),
        "daily_scan_by": prefs["daily_scan_by"],
        "active_runs": [active_run(run, last_event(run)) for run in active],
        "counts": {
            "items": count(Item),
            "items_7d": count(Item, func.coalesce(Item.published_at, Item.created_at) >= utcnow() - timedelta(days=7)),
            "pending_analysis": count(Item, worth_analysing(signal.allowed())),
            "opened": count(Item, Item.opened_at.is_not(None)),
            "reports": count(Run, Run.type == "research", Run.status == "completed"),
        },
    }


@router.post("/check")
def check(services=Depends(get_services), _session: Session = Depends(get_session)) -> dict[str, Any]:
    """Live round trips: one tiny model call and one small search per configured source."""
    with ThreadPoolExecutor(max_workers=2) as pool:
        model_task = pool.submit(lambda: None if services.is_demo else services.llm.check())
        search_task = pool.submit(services.search.check_all)
        return {"llm": model_task.result(), "search": search_task.result()}


@router.get("/models", response_model=ModelsResponse)
def models(services=Depends(get_services)) -> dict[str, Any]:
    return {"models": [] if services.is_demo else services.llm.list_models()}


@router.post("/demo-data")
def add_demo_data(services=Depends(get_services), session: Session = Depends(get_session)) -> dict[str, Any]:
    """Load the sample set: real papers fetched from arXiv, stored and flagged as sample data."""
    result = load_demo_papers(services, session)
    items = list(session.execute(select(Item).where(Item.id.in_(result["items"]))).scalars())
    outcome = analyze_items(services, session, items)
    return {**result, "analyzed": len(outcome.done), "failed": len(outcome.failed)}


@router.delete("/demo-data")
def clear_demo_data(_request: Request, session: Session = Depends(get_session)) -> dict[str, Any]:
    return {"deleted": session.execute(delete(Item).where(Item.is_demo.is_(True))).rowcount}


@router.get("/activity")
def activity(session: Session = Depends(get_session), limit: int = 50) -> dict[str, Any]:
    return {"activity": [activity_dict(row) for row in recent_activity(session, max(1, min(limit, 200)))]}

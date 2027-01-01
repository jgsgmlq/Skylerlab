"""Deep Research runs and research leads (directions worth a closer look)."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api import get_services, get_session
from app.base.events import log_activity
from app.collect import radar as radar_service
from app.collect.schemas import (
    LeadsResponse,
)
from app.models import Lead, ResearchTopic, Run
from app.pipeline import scan as scan_service
from app.pipeline.research import start_research as start_run
from app.schemas.base import (
    RunsResponse,
)
from app.serializers import lead_dict, run_brief
from app.services import research as research_service

research = APIRouter(prefix="/research", tags=["research"])
leads = APIRouter(prefix="/leads", tags=["leads"])
routers = [research, leads]
_OPEN = ("queued", "running")


class ResearchRequest(BaseModel):
    question: str = Field(min_length=4, max_length=1000)
    depth: str = "standard"
    hints: str = Field(default="", max_length=2000)
    # the 课题 the research belongs to, when it was started from one
    topic_id: str | None = None


class LeadRequest(BaseModel):
    title: str = Field(min_length=4, max_length=500)
    reason: str = Field(default="", max_length=2000)


class LeadPatch(BaseModel):
    status: str


def _guard_capacity(services: Any, session: Session) -> None:
    active = session.execute(select(Run).where(Run.status.in_(_OPEN))).scalars().all()
    if len(active) >= max(1, services.settings.max_concurrent_jobs):
        raise ValueError("已有任务在运行，请等待它完成或先取消")


@research.post("", status_code=202)
def start_research(
    body: ResearchRequest, services=Depends(get_services), session: Session = Depends(get_session)
) -> dict[str, Any]:
    _guard_capacity(services, session)
    if body.topic_id:
        if session.get(ResearchTopic, body.topic_id) is None:
            raise LookupError("课题不存在")
    run = research_service.create_research(
        session, question=body.question, depth=body.depth, hints=body.hints, topic_id=body.topic_id
    )
    start_run(services, run)
    return run_brief(run)


@research.get("", response_model=RunsResponse)
def list_research(session: Session = Depends(get_session), limit: int = 20) -> dict[str, Any]:
    rows = session.execute(
        select(Run).where(Run.type == "research").order_by(Run.created_at.desc()).limit(max(1, min(limit, 100)))
    ).scalars()
    return {"runs": [run_brief(row) for row in rows]}


# -- leads --------------------------------------------------------------------------
@leads.get("", response_model=LeadsResponse)
def list_leads(session: Session = Depends(get_session), status: str | None = None) -> dict[str, Any]:
    stmt = select(Lead)
    if status in ("new", "accepted", "dismissed"):
        stmt = stmt.where(Lead.status == status)
    rows = session.execute(stmt.order_by(Lead.created_at.desc()).limit(200)).scalars()
    return {"leads": [lead_dict(row) for row in rows]}


@leads.post("", status_code=201)
def add_lead(body: LeadRequest, session: Session = Depends(get_session)) -> dict[str, Any]:
    row = Lead(title=body.title.strip(), reason=body.reason, origin="user", status="new")
    session.add(row)
    session.flush()
    return lead_dict(row)


def _load_lead(session: Session, lead_id: str) -> Lead:
    row = session.get(Lead, lead_id)
    if row is None:
        raise LookupError("研究方向不存在")
    return row


@leads.patch("/{lead_id}")
def patch_lead(lead_id: str, body: LeadPatch, session: Session = Depends(get_session)) -> dict[str, Any]:
    row = _load_lead(session, lead_id)
    if body.status not in ("new", "dismissed"):
        raise ValueError("请使用 research 或 track 接口接受一个方向")
    row.status = body.status
    return lead_dict(row)


@leads.delete("/{lead_id}", status_code=204)
def delete_lead(lead_id: str, session: Session = Depends(get_session)) -> None:
    session.delete(_load_lead(session, lead_id))


class LeadResearchRequest(BaseModel):
    depth: str = "standard"


@leads.post("/{lead_id}/research", status_code=202)
def research_lead(
    lead_id: str, body: LeadResearchRequest, services=Depends(get_services), session: Session = Depends(get_session)
) -> dict[str, Any]:
    """Turn a direction into a deep-research run."""
    _guard_capacity(services, session)
    lead = _load_lead(session, lead_id)
    run = research_service.create_research(session, question=lead.title, depth=body.depth, hints=lead.reason)
    start_run(services, run)
    lead.status, lead.target_type, lead.target_id = "accepted", "research", run.id
    return {"lead": lead_dict(lead), "run": run_brief(run)}


class TrackRequest(BaseModel):
    dig: bool = False


@leads.post("/{lead_id}/track", status_code=201)
def track_lead(
    lead_id: str,
    body: TrackRequest | None = None,
    services=Depends(get_services),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    """Turn a direction into a 课题 the reader follows for long (plan 5.4: 跟一跟). ``dig`` starts a dig of it
    at once; the page asks first."""
    lead = _load_lead(session, lead_id)
    existing = (
        session.execute(
            select(ResearchTopic).where(ResearchTopic.question == lead.title, ResearchTopic.status != "archived")
        )
        .scalars()
        .first()
    )
    if existing is None:
        existing = ResearchTopic(question=lead.title, why=lead.reason, origin="lead", lead_id=lead.id)
        session.add(existing)
        session.flush()
    lead.status, lead.target_type, lead.target_id = "accepted", "topic", existing.id
    log_activity(session, "agent-radar", f"从研究方向转为课题：{lead.title[:60]}", {"id": existing.id})
    run = None
    if body is not None and body.dig:
        _guard_capacity(services, session)
        run = radar_service.create_scan(session, scope="agent", question=existing.question, topic_id=existing.id)
        scan_service.start_scan(services, run)
    return {"lead": lead_dict(lead), "topic_id": existing.id, "run": run_brief(run) if run is not None else None}

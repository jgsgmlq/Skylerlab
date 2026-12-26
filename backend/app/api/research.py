"""Deep Research runs and research leads (directions worth a closer look)."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api import get_services, get_session
from app.models import AgentQuestion, Lead, Run
from app.serializers import lead_dict, run_brief
from app.services import research as research_service
from app.services.events import log_activity

research = APIRouter(prefix="/research", tags=["research"])
leads = APIRouter(prefix="/leads", tags=["leads"])
routers = [research, leads]
_OPEN = ("queued", "running")


class ResearchRequest(BaseModel):
    question: str = Field(min_length=4, max_length=1000)
    depth: str = "standard"
    hints: str = Field(default="", max_length=2000)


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
    run = research_service.create_research(session, question=body.question, depth=body.depth, hints=body.hints)
    research_service.start_research(services, run)
    return run_brief(run)


@research.get("")
def list_research(session: Session = Depends(get_session), limit: int = 20) -> dict[str, Any]:
    rows = session.execute(
        select(Run).where(Run.type == "research").order_by(Run.created_at.desc()).limit(max(1, min(limit, 100)))
    ).scalars()
    return {"runs": [run_brief(row) for row in rows]}


# -- leads --------------------------------------------------------------------------
@leads.get("")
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
    research_service.start_research(services, run)
    lead.status, lead.target_type, lead.target_id = "accepted", "research", run.id
    return {"lead": lead_dict(lead), "run": run_brief(run)}


@leads.post("/{lead_id}/track", status_code=201)
def track_lead(lead_id: str, session: Session = Depends(get_session)) -> dict[str, Any]:
    """Turn a direction into a question the Agent radar keeps tracking."""
    lead = _load_lead(session, lead_id)
    existing = session.execute(select(AgentQuestion).where(AgentQuestion.question == lead.title)).scalars().first()
    if existing is None:
        existing = AgentQuestion(question=lead.title, rationale=lead.reason, origin="user", status="active")
        session.add(existing)
        session.flush()
    lead.status, lead.target_type, lead.target_id = "accepted", "question", existing.id
    log_activity(session, "agent-radar", f"从研究方向转为跟踪问题：{lead.title[:60]}", {"id": existing.id})
    return {"lead": lead_dict(lead), "question_id": existing.id}

"""Radar scans, background runs and the Agent Research Radar's tracked questions."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api import get_services, get_session
from app.api.research import _guard_capacity
from app.models import AgentQuestion, RadarPreset, Run, RunEvent
from app.models_topics import ResearchTopic
from app.schemas.base import (
    AnyRunDetail,
    RunEventsResponse,
    RunsResponse,
)
from app.schemas.collect import (
    PresetsResponse,
    QuestionsResponse,
)
from app.serializers import question_dict, run_brief, run_detail
from app.services import radar as radar_service
from app.services.events import log_activity
from app.services.jobs import retry as retry_run

radar = APIRouter(prefix="/radar", tags=["radar"])
runs = APIRouter(prefix="/runs", tags=["runs"])
questions = APIRouter(prefix="/agent-questions", tags=["agent-questions"])
routers = [radar, runs, questions]
_OPEN = ("queued", "running")


class PresetRequest(BaseModel):
    scope: str = "industry"
    label: str = Field(min_length=1, max_length=60)
    question: str = Field(min_length=4, max_length=500)
    queries_hint: list[str] = []


def _load_run(session: Session, run_id: str) -> Run:
    run = session.get(Run, run_id)
    if run is None:
        raise LookupError("任务不存在")
    return run


# -- presets -----------------------------------------------------------------------
@radar.get("/presets", response_model=PresetsResponse)
def list_presets(session: Session = Depends(get_session)) -> dict[str, Any]:
    rows = session.execute(select(RadarPreset).order_by(RadarPreset.scope, RadarPreset.sort_order)).scalars()
    return {
        "presets": [
            {"id": row.id, "scope": row.scope, "label": row.label, "question": row.question, "origin": row.origin}
            for row in rows
        ]
    }


@radar.post("/presets", status_code=201)
def add_preset(body: PresetRequest, session: Session = Depends(get_session)) -> dict[str, Any]:
    order = (
        session.execute(
            select(RadarPreset.sort_order)
            .where(RadarPreset.scope == body.scope)
            .order_by(RadarPreset.sort_order.desc())
        )
        .scalars()
        .first()
        or 0
    )
    row = RadarPreset(
        scope=body.scope,
        label=body.label,
        question=body.question,
        queries_hint=body.queries_hint,
        origin="user",
        sort_order=order + 1,
    )
    session.add(row)
    session.flush()
    return {"id": row.id, "scope": row.scope, "label": row.label, "question": row.question, "origin": row.origin}


@radar.delete("/presets/{preset_id}", status_code=204)
def delete_preset(preset_id: str, session: Session = Depends(get_session)) -> None:
    row = session.get(RadarPreset, preset_id)
    if row is not None:
        session.delete(row)


# -- scans --------------------------------------------------------------------------
# There is no route that starts a scan: the scheduler starts the daily one, 深挖 starts one per tracked
# question (ADR 0009), and a 课题 has its own dig (api/research_topics_jobs.py). What is left here is the history.
@radar.get("/runs", response_model=RunsResponse)
def list_scans(
    session: Session = Depends(get_session), scope: str | None = None, limit: int = 20, type: str | None = None
) -> dict[str, Any]:
    """The issues. With ``type`` another kind of run is listed instead, such as ``synthesis``."""
    stmt = select(Run).where(Run.type == (type if type in ("radar", "research", "synthesis", "slide") else "radar"))
    if scope in ("industry", "agent"):
        stmt = stmt.where(Run.scope == scope)
    rows = session.execute(stmt.order_by(Run.created_at.desc()).limit(max(1, min(limit, 100)))).scalars()
    return {"runs": [run_brief(row) for row in rows]}


# -- runs (shared by scans and research) --------------------------------------------
@runs.get("", response_model=RunsResponse)
def list_runs(session: Session = Depends(get_session), type: str | None = None, limit: int = 20) -> dict[str, Any]:
    stmt = select(Run)
    if type in ("radar", "research", "slide", "synthesis", "import", "review"):
        stmt = stmt.where(Run.type == type)
    rows = session.execute(stmt.order_by(Run.created_at.desc()).limit(max(1, min(limit, 100)))).scalars()
    return {"runs": [run_brief(row) for row in rows]}


@runs.post("/{run_id}/retry", status_code=202)
def retry_failed(
    run_id: str, services=Depends(get_services), session: Session = Depends(get_session)
) -> dict[str, Any]:
    """「重试」: start a failed run's work again as a new run with the same question, depth and links. The daily
    scan is refused here (ADR 0009); the page says why."""
    run = session.get(Run, run_id)
    if run is None:
        raise LookupError("运行不存在")
    _guard_capacity(services, session)
    return {"run": run_brief(retry_run(services, session, run))}


@runs.get("/{run_id}", response_model=AnyRunDetail)
def get_run(run_id: str, session: Session = Depends(get_session)) -> dict[str, Any]:
    events = session.execute(select(RunEvent).where(RunEvent.run_id == run_id).order_by(RunEvent.seq)).scalars()
    return run_detail(_load_run(session, run_id), list(events))


@runs.get("/{run_id}/events", response_model=RunEventsResponse)
def run_events(run_id: str, session: Session = Depends(get_session), after: int = 0) -> dict[str, Any]:
    """Polling endpoint: only events newer than ``after``."""
    run = _load_run(session, run_id)
    stmt = select(RunEvent).where(RunEvent.run_id == run_id)
    if after > 0:
        stmt = stmt.where(RunEvent.seq > after)
    events = session.execute(stmt.order_by(RunEvent.seq)).scalars()
    return {
        "id": run.id,
        "status": run.status,
        "error": run.error,
        "events": [
            {
                "seq": event.seq,
                "kind": event.kind,
                "message": event.message,
                "data": event.data or {},
                "created_at": event.created_at.isoformat() + "Z",
            }
            for event in events
        ],
    }


@runs.post("/{run_id}/cancel")
def cancel_run(run_id: str, services=Depends(get_services), session: Session = Depends(get_session)) -> dict[str, Any]:
    run = _load_run(session, run_id)
    if run.status not in _OPEN:
        raise ValueError("任务已经结束")
    if not services.jobs.cancel(run_id):  # already finished or unknown
        run.status, run.finished_at = "cancelled", run.finished_at
    return {"ok": True}


@runs.delete("/{run_id}", status_code=204)
def delete_run(run_id: str, session: Session = Depends(get_session)) -> None:
    run = session.get(Run, run_id)
    if run is not None and run.status not in _OPEN:
        session.delete(run)


# -- Agent Research Radar -------------------------------------------------------------
def _load_question(session: Session, question_id: str) -> AgentQuestion:
    row = session.get(AgentQuestion, question_id)
    if row is None:
        raise LookupError("问题不存在")
    return row


@questions.get("", response_model=QuestionsResponse)
def list_questions(session: Session = Depends(get_session)) -> dict[str, Any]:
    rows = session.execute(
        select(AgentQuestion).where(AgentQuestion.status != "archived").order_by(AgentQuestion.created_at)
    ).scalars()
    active, proposed = [], []
    for row in rows:
        (proposed if row.status == "proposed" else active).append(
            question_dict(row, session.get(Run, row.last_run_id) if row.last_run_id else None)
        )
    return {"active": active, "proposed": proposed}


class QuestionRequest(BaseModel):
    question: str = Field(min_length=4, max_length=500)
    rationale: str = ""
    topic_id: str | None = None


class QuestionPatch(BaseModel):
    status: str | None = None
    question: str | None = None
    rationale: str | None = None
    topic_id: str | None = None


@questions.post("", status_code=201)
def add_question(body: QuestionRequest, session: Session = Depends(get_session)) -> dict[str, Any]:
    row = AgentQuestion(
        question=body.question.strip(), rationale=body.rationale, topic_id=body.topic_id, origin="user", status="active"
    )
    session.add(row)
    session.flush()
    log_activity(session, "agent-radar", f"新增跟踪问题：{row.question[:60]}", {"id": row.id})
    return question_dict(row)


@questions.patch("/{question_id}")
def patch_question(question_id: str, body: QuestionPatch, session: Session = Depends(get_session)) -> dict[str, Any]:
    row = _load_question(session, question_id)
    if body.status is not None:
        if body.status not in ("active", "paused", "archived"):
            raise ValueError("状态只能是 active、paused 或 archived")
        row.status = body.status
    if body.question:
        row.question = body.question.strip()
    if body.rationale is not None:
        row.rationale = body.rationale
    if "topic_id" in body.model_fields_set:
        row.topic_id = body.topic_id
    session.flush()
    return question_dict(row)


@questions.delete("/{question_id}", status_code=204)
def delete_question(question_id: str, session: Session = Depends(get_session)) -> None:
    session.delete(_load_question(session, question_id))


class DigRequest(BaseModel):
    time_range: str | None = None
    depth: str = "standard"


@questions.post("/{question_id}/dig", status_code=202)
def dig(
    question_id: str, body: DigRequest, services=Depends(get_services), session: Session = Depends(get_session)
) -> dict[str, Any]:
    row = _load_question(session, question_id)
    if row.status == "proposed":
        row.status = "active"  # digging into a proposed question is accepting it
    active = session.execute(select(Run).where(Run.status.in_(_OPEN))).scalars().all()
    if len(active) >= max(1, services.settings.max_concurrent_jobs):
        raise ValueError("已有任务在运行，请等待它完成或先取消")
    # a 课题 made from this question takes the dig as its own
    topic = (
        session.execute(select(ResearchTopic.id).where(ResearchTopic.legacy_question_id == row.id)).scalars().first()
    )
    run = radar_service.create_scan(
        session,
        scope="agent",
        question=row.question,
        question_id=row.id,
        topic_id=topic,
        time_range=body.time_range,
        depth=body.depth,
    )
    radar_service.start_scan(services, run)
    return run_brief(run)

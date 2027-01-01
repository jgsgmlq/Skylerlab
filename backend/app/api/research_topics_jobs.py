"""Jobs on a 课题: a dig, a report, and writing its 研究现状 (services/synthesis.py). Each answers the run it queued;
the page follows it on ``/api/runs/{id}``."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api import get_services, get_session
from app.collect import radar as radar_service
from app.models import ResearchTopic, Run
from app.pipeline import scan as scan_service
from app.pipeline.research import start_research as start_run
from app.schemas.research import (
    TopicEstimate,
)
from app.serializers import run_brief
from app.services import research as research_service
from app.services import synthesis

router = APIRouter(prefix="/research-topics", tags=["research-topics"])
routers = [router]
_OPEN = ("queued", "running")


def _load_topic(session: Session, topic_id: str) -> ResearchTopic:
    row = session.get(ResearchTopic, topic_id)
    if row is None:
        raise LookupError("课题不存在")
    return row


def _guard_capacity(services: Any, session: Session) -> None:
    active = session.execute(select(Run).where(Run.status.in_(_OPEN))).scalars().all()
    if len(active) >= max(1, services.settings.max_concurrent_jobs):
        raise ValueError("已有任务在运行，请等待它完成或先取消")


class DigRequest(BaseModel):
    time_range: str | None = None
    depth: str = "standard"


class ReportRequest(BaseModel):
    depth: str = "standard"


@router.post("/{topic_id}/synthesize", status_code=202)
def synthesize(
    topic_id: str, services=Depends(get_services), session: Session = Depends(get_session)
) -> dict[str, Any]:
    """Write a new version of the 研究现状 by hand."""
    topic = _load_topic(session, topic_id)
    if services.is_demo:
        raise ValueError("演示模式不写研究现状")
    if synthesis.open_synthesis(session, topic.id) is not None:
        raise ValueError("这个课题的研究现状正在整理")
    _guard_capacity(services, session)
    if not synthesis.gather_evidence(session, topic).rows:
        # refused before any run is made: the model would be asked to write from nothing
        raise ValueError(synthesis.NO_EVIDENCE)
    run = synthesis.create_synthesis(session, topic, trigger="manual")
    synthesis.start_synthesis(services, run)
    return {"run": run_brief(run)}


@router.get("/{topic_id}/estimate", response_model=TopicEstimate)
def estimate(topic_id: str, session: Session = Depends(get_session)) -> dict[str, Any]:
    """What a dig, a report and a synthesis are likely to take, each ``{runs, tokens, minutes}`` or null, and how
    much there is to write a 研究现状 from (``evidence``)."""
    topic = _load_topic(session, topic_id)
    return {**synthesis.estimate(session, topic), "evidence": synthesis.evidence_counts(session, topic)}


@router.post("/{topic_id}/dig", status_code=202)
def dig(
    topic_id: str,
    body: DigRequest,
    services=Depends(get_services),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    """The same scan the dig of a tracked question starts, with the 课题's question and, while the old tables
    exist, the question it was made from (so it goes on from that question's last issue)."""
    topic = _load_topic(session, topic_id)
    _guard_capacity(services, session)
    run = radar_service.create_scan(
        session,
        scope="agent",
        question=topic.question,
        question_id=topic.legacy_question_id,
        topic_id=topic.id,
        time_range=body.time_range,
        depth=body.depth,
    )
    scan_service.start_scan(services, run)
    return {"run": run_brief(run)}


@router.post("/{topic_id}/report", status_code=202)
def report(
    topic_id: str,
    body: ReportRequest,
    services=Depends(get_services),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    """A research run on the 课题's question."""
    topic = _load_topic(session, topic_id)
    _guard_capacity(services, session)
    run = research_service.create_research(session, question=topic.question, depth=body.depth, topic_id=topic.id)
    start_run(services, run)
    return {"run": run_brief(run)}

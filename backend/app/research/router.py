"""Deep Research over HTTP: research runs and leads (directions worth a closer look), the 课题 and what the reader
notes on them, and the jobs started from one: a synthesis of its 研究现状, a dig, a report."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Query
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
from app.research import report as report_service
from app.research import synthesis
from app.research import topics as topic_service
from app.research.schemas import (
    CardSearchResponse,
    ResearchTopicsResponse,
    TopicDetailResponse,
    TopicDiff,
    TopicEstimate,
    TopicVersionResponse,
)
from app.schemas.base import (
    RunsResponse,
)
from app.serializers import lead_dict, run_brief

research = APIRouter(prefix="/research", tags=["research"])
leads = APIRouter(prefix="/leads", tags=["leads"])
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
    run = report_service.create_research(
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
    run = report_service.create_research(session, question=lead.title, depth=body.depth, hints=lead.reason)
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


topics = APIRouter(prefix="/research-topics", tags=["research-topics"])


# The bodies are read loosely and checked in the service, so that an empty body or a wrong value is a 400 with a
# Chinese sentence rather than the framework's 422.
class TopicCreate(BaseModel):
    question: str | None = None
    why: str | None = None
    lead_id: str | None = None
    run_id: str | None = None


class TopicPatch(BaseModel):
    question: str | None = None
    why: str | None = None
    status: str | None = None


class CardLink(BaseModel):
    node_id: str | None = None


class NoteCreate(BaseModel):
    text: str | None = None


class OpenCreate(BaseModel):
    text: str | None = None


class OpenPatch(BaseModel):
    done: bool | None = None


class ClaimPatch(BaseModel):
    state: str | None = None
    text: str | None = None


def _body(body: Any, message: str) -> Any:
    """The body of a request that must have one: without it, a 400 in Chinese rather than the framework's 422."""
    if body is None:
        raise ValueError(message)
    return body


@topics.get("", response_model=ResearchTopicsResponse)
def list_topics(session: Session = Depends(get_session), status: str = "tracking") -> dict[str, Any]:
    return topic_service.list_topics(session, status)


@topics.post("", status_code=201)
def create_topic(
    body: TopicCreate | None = None, services=Depends(get_services), session: Session = Depends(get_session)
) -> dict[str, Any]:
    """Start following a question: typed by the reader, from a lead (跟一跟) or from a finished report. A report
    saved as a topic is the first evidence the topic has, so its 研究现状 is written from it at once; in demo
    mode there is no model and nothing is started."""
    body = _body(body, "请填写课题的问题")
    topic = topic_service.create_topic(
        session, question=body.question, why=body.why or "", lead_id=body.lead_id, run_id=body.run_id
    )
    if topic.origin == "report":
        synthesis.enqueue(services, session, topic, "report")
    return {"topic": topic_service.topic_dict(session, topic)}


@topics.get("/{topic_id}", response_model=TopicDetailResponse)
def get_topic(topic_id: str, session: Session = Depends(get_session)) -> dict[str, Any]:
    return topic_service.detail(session, topic_service.load_topic(session, topic_id))


@topics.patch("/{topic_id}")
def patch_topic(
    topic_id: str, body: TopicPatch | None = None, session: Session = Depends(get_session)
) -> dict[str, Any]:
    """Change the question or the reason, archive the topic, or bring it back."""
    body = _body(body, "请给出要修改的内容")
    topic = topic_service.patch_topic(
        session, topic_service.load_topic(session, topic_id), question=body.question, why=body.why, status=body.status
    )
    return {"topic": topic_service.topic_dict(session, topic)}


@topics.get("/{topic_id}/versions/{number}", response_model=TopicVersionResponse)
def get_version(topic_id: str, number: int, session: Session = Depends(get_session)) -> dict[str, Any]:
    version = topic_service.version_by_number(session, topic_service.load_topic(session, topic_id).id, number)
    return {"version": topic_service.version_dict(session, version)}


@topics.get("/{topic_id}/diff", response_model=TopicDiff)
def get_diff(
    topic_id: str,
    session: Session = Depends(get_session),
    from_number: int | None = Query(None, alias="from"),
    to_number: int | None = Query(None, alias="to"),
) -> dict[str, Any]:
    """What changed in the 研究现状 between two versions, by their numbers."""
    if from_number is None or to_number is None:
        raise ValueError("请给出要比较的两个版本号")
    return topic_service.diff(session, topic_service.load_topic(session, topic_id), from_number, to_number)


# -- the cards a topic rests on ---------------------------------------------------------
@topics.post("/{topic_id}/cards", status_code=201)
def link_card(topic_id: str, body: CardLink | None = None, session: Session = Depends(get_session)) -> dict[str, Any]:
    body = _body(body, "请给出要关联的卡片")
    return {"cards": topic_service.link_card(session, topic_service.load_topic(session, topic_id), body.node_id)}


@topics.delete("/{topic_id}/cards/{node_id}")
def unlink_card(topic_id: str, node_id: str, session: Session = Depends(get_session)) -> dict[str, Any]:
    return {"cards": topic_service.unlink_card(session, topic_service.load_topic(session, topic_id), node_id)}


@topics.get("/{topic_id}/card-search", response_model=CardSearchResponse)
def search_cards(topic_id: str, session: Session = Depends(get_session), q: str = "") -> dict[str, Any]:
    return {"cards": topic_service.search_cards(session, topic_service.load_topic(session, topic_id), q)}


# -- the reader's own words --------------------------------------------------------------
@topics.post("/{topic_id}/notes", status_code=201)
def add_note(topic_id: str, body: NoteCreate | None = None, session: Session = Depends(get_session)) -> dict[str, Any]:
    body = _body(body, "请写下笔记")
    added = topic_service.add_note(session, topic_service.load_topic(session, topic_id), body.text)
    return {"notes": topic_service.note_dicts(added)}


@topics.delete("/{topic_id}/notes/{note_id}")
def delete_note(topic_id: str, note_id: str, session: Session = Depends(get_session)) -> dict[str, Any]:
    left = topic_service.delete_note(session, topic_service.load_topic(session, topic_id), note_id)
    return {"notes": topic_service.note_dicts(left)}


@topics.post("/{topic_id}/open", status_code=201)
def add_open(topic_id: str, body: OpenCreate | None = None, session: Session = Depends(get_session)) -> dict[str, Any]:
    """The reader adds a question that is not resolved yet."""
    body = _body(body, "请写下未解的问题")
    return {"open": topic_service.add_open(session, topic_service.load_topic(session, topic_id), body.text)}


@topics.patch("/{topic_id}/open/{open_id}")
def set_open(
    topic_id: str, open_id: str, body: OpenPatch | None = None, session: Session = Depends(get_session)
) -> dict[str, Any]:
    body = _body(body, "请给出这条未解的问题是否已解决")
    if body.done is None:
        raise ValueError("请给出这条未解的问题是否已解决")
    return {"open": topic_service.set_open(session, topic_service.load_topic(session, topic_id), open_id, body.done)}


# -- what the reader says of a statement -------------------------------------------------
@topics.patch("/claims/{claim_id}")
def set_reader_state(
    claim_id: str, body: ClaimPatch | None = None, session: Session = Depends(get_session)
) -> dict[str, Any]:
    """确认、仍然确认、修正或驳回. A correction carries the reader's wording; the machine's stays. A rejected
    statement is kept, never deleted."""
    body = _body(body, "请给出对这条结论的态度")
    claim = topic_service.set_reader_state(session, claim_id, body.state, body.text)
    return {"claim": topic_service.claim_dicts(session, [claim])[0]}


topic_jobs = APIRouter(prefix="/research-topics", tags=["research-topics"])


def _load_topic(session: Session, topic_id: str) -> ResearchTopic:
    row = session.get(ResearchTopic, topic_id)
    if row is None:
        raise LookupError("课题不存在")
    return row


class DigRequest(BaseModel):
    time_range: str | None = None
    depth: str = "standard"


class ReportRequest(BaseModel):
    depth: str = "standard"


@topic_jobs.post("/{topic_id}/synthesize", status_code=202)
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


@topic_jobs.get("/{topic_id}/estimate", response_model=TopicEstimate)
def estimate(topic_id: str, session: Session = Depends(get_session)) -> dict[str, Any]:
    """What a dig, a report and a synthesis are likely to take, each ``{runs, tokens, minutes}`` or null, and how
    much there is to write a 研究现状 from (``evidence``)."""
    topic = _load_topic(session, topic_id)
    return {**synthesis.estimate(session, topic), "evidence": synthesis.evidence_counts(session, topic)}


@topic_jobs.post("/{topic_id}/dig", status_code=202)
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


@topic_jobs.post("/{topic_id}/report", status_code=202)
def report(
    topic_id: str,
    body: ReportRequest,
    services=Depends(get_services),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    """A research run on the 课题's question."""
    topic = _load_topic(session, topic_id)
    _guard_capacity(services, session)
    run = report_service.create_research(session, question=topic.question, depth=body.depth, topic_id=topic.id)
    start_run(services, run)
    return {"run": run_brief(run)}


routers = (research, leads, topics, topic_jobs)

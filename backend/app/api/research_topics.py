"""课题 over HTTP: the list, one topic's page, and what the reader changes on a topic or on one of its claims.
The jobs on a topic (a dig, a report, writing its 研究现状) are in ``api/research_topics_jobs.py``."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.api import get_services, get_session
from app.schemas.research import (
    CardSearchResponse,
    ResearchTopicsResponse,
    TopicDetailResponse,
    TopicDiff,
    TopicVersionResponse,
)
from app.services import research_topics as topics
from app.services import synthesis

router = APIRouter(prefix="/research-topics", tags=["research-topics"])
routers = [router]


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


@router.get("", response_model=ResearchTopicsResponse)
def list_topics(session: Session = Depends(get_session), status: str = "tracking") -> dict[str, Any]:
    return topics.list_topics(session, status)


@router.post("", status_code=201)
def create_topic(
    body: TopicCreate | None = None, services=Depends(get_services), session: Session = Depends(get_session)
) -> dict[str, Any]:
    """Start following a question: typed by the reader, from a lead (跟一跟) or from a finished report. A report
    saved as a topic is the first evidence the topic has, so its 研究现状 is written from it at once; in demo
    mode there is no model and nothing is started."""
    body = _body(body, "请填写课题的问题")
    topic = topics.create_topic(
        session, question=body.question, why=body.why or "", lead_id=body.lead_id, run_id=body.run_id
    )
    if topic.origin == "report":
        synthesis.enqueue(services, session, topic, "report")
    return {"topic": topics.topic_dict(session, topic)}


@router.get("/{topic_id}", response_model=TopicDetailResponse)
def get_topic(topic_id: str, session: Session = Depends(get_session)) -> dict[str, Any]:
    return topics.detail(session, topics.load_topic(session, topic_id))


@router.patch("/{topic_id}")
def patch_topic(
    topic_id: str, body: TopicPatch | None = None, session: Session = Depends(get_session)
) -> dict[str, Any]:
    """Change the question or the reason, archive the topic, or bring it back."""
    body = _body(body, "请给出要修改的内容")
    topic = topics.patch_topic(
        session, topics.load_topic(session, topic_id), question=body.question, why=body.why, status=body.status
    )
    return {"topic": topics.topic_dict(session, topic)}


@router.get("/{topic_id}/versions/{number}", response_model=TopicVersionResponse)
def get_version(topic_id: str, number: int, session: Session = Depends(get_session)) -> dict[str, Any]:
    version = topics.version_by_number(session, topics.load_topic(session, topic_id).id, number)
    return {"version": topics.version_dict(session, version)}


@router.get("/{topic_id}/diff", response_model=TopicDiff)
def get_diff(
    topic_id: str,
    session: Session = Depends(get_session),
    from_number: int | None = Query(None, alias="from"),
    to_number: int | None = Query(None, alias="to"),
) -> dict[str, Any]:
    """What changed in the 研究现状 between two versions, by their numbers."""
    if from_number is None or to_number is None:
        raise ValueError("请给出要比较的两个版本号")
    return topics.diff(session, topics.load_topic(session, topic_id), from_number, to_number)


# -- the cards a topic rests on ---------------------------------------------------------
@router.post("/{topic_id}/cards", status_code=201)
def link_card(topic_id: str, body: CardLink | None = None, session: Session = Depends(get_session)) -> dict[str, Any]:
    body = _body(body, "请给出要关联的卡片")
    return {"cards": topics.link_card(session, topics.load_topic(session, topic_id), body.node_id)}


@router.delete("/{topic_id}/cards/{node_id}")
def unlink_card(topic_id: str, node_id: str, session: Session = Depends(get_session)) -> dict[str, Any]:
    return {"cards": topics.unlink_card(session, topics.load_topic(session, topic_id), node_id)}


@router.get("/{topic_id}/card-search", response_model=CardSearchResponse)
def search_cards(topic_id: str, session: Session = Depends(get_session), q: str = "") -> dict[str, Any]:
    return {"cards": topics.search_cards(session, topics.load_topic(session, topic_id), q)}


# -- the reader's own words --------------------------------------------------------------
@router.post("/{topic_id}/notes", status_code=201)
def add_note(topic_id: str, body: NoteCreate | None = None, session: Session = Depends(get_session)) -> dict[str, Any]:
    body = _body(body, "请写下笔记")
    added = topics.add_note(session, topics.load_topic(session, topic_id), body.text)
    return {"notes": topics.note_dicts(added)}


@router.delete("/{topic_id}/notes/{note_id}")
def delete_note(topic_id: str, note_id: str, session: Session = Depends(get_session)) -> dict[str, Any]:
    left = topics.delete_note(session, topics.load_topic(session, topic_id), note_id)
    return {"notes": topics.note_dicts(left)}


@router.post("/{topic_id}/open", status_code=201)
def add_open(topic_id: str, body: OpenCreate | None = None, session: Session = Depends(get_session)) -> dict[str, Any]:
    """The reader adds a question that is not resolved yet."""
    body = _body(body, "请写下未解的问题")
    return {"open": topics.add_open(session, topics.load_topic(session, topic_id), body.text)}


@router.patch("/{topic_id}/open/{open_id}")
def set_open(
    topic_id: str, open_id: str, body: OpenPatch | None = None, session: Session = Depends(get_session)
) -> dict[str, Any]:
    body = _body(body, "请给出这条未解的问题是否已解决")
    if body.done is None:
        raise ValueError("请给出这条未解的问题是否已解决")
    return {"open": topics.set_open(session, topics.load_topic(session, topic_id), open_id, body.done)}


# -- what the reader says of a statement -------------------------------------------------
@router.patch("/claims/{claim_id}")
def set_reader_state(
    claim_id: str, body: ClaimPatch | None = None, session: Session = Depends(get_session)
) -> dict[str, Any]:
    """确认、仍然确认、修正或驳回. A correction carries the reader's wording; the machine's stays. A rejected
    statement is kept, never deleted."""
    body = _body(body, "请给出对这条结论的态度")
    claim = topics.set_reader_state(session, claim_id, body.state, body.text)
    return {"claim": topics.claim_dicts(session, [claim])[0]}

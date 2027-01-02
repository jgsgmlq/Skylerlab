"""The 「我的」 domain over HTTP: the home page's 「今天」, the explainer of an item and the talk under it, the
preferences page (the rows are the base's), the conversations, and the trails."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Body, Depends
from pydantic import BaseModel, Field
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.api import get_services, get_session
from app.base import preferences as preferences_service
from app.base.events import log_activity
from app.base.utils import iso, truncate, utcnow
from app.collect.router import load_item
from app.knowledge import signal, stale
from app.me import conversations as conversation_service
from app.me import trails as trail_service
from app.me import tutor as tutor_service
from app.me.dashboard import build_dashboard
from app.me.schemas import (
    ConversationMessages,
    ConversationsResponse,
    CurrentConversation,
    Dashboard,
    ExplainerResponse,
    PreferencesResponse,
    TrailsResponse,
    TutorMessages,
)
from app.models import Conversation, Explainer, Preference, Topic, Trail, TrailStop, TutorMessage
from app.pipeline.scheduler import LEAD_MINUTES

home = APIRouter(tags=["dashboard"])
tutor = APIRouter(prefix="/items", tags=["tutor"])
preferences = APIRouter(prefix="/preferences", tags=["preferences"])
conversations = APIRouter(prefix="/conversations", tags=["conversations"])
trails = APIRouter(prefix="/trails", tags=["trails"])
# build_api_router() (app/api/__init__.py) mounts each by name where its file stood before they were one module:
# the five were not next to each other. The tuple lists them in the order they are mounted.
routers = (home, tutor, preferences, conversations, trails)


# -- the home page's 「今天」 -----------------------------------------------------------
@home.get("/dashboard", response_model=Dashboard)
def dashboard(
    services=Depends(get_services), session: Session = Depends(get_session), days: int = 7, unopened: bool = False
) -> dict[str, Any]:
    return build_dashboard(
        session,
        days,
        focus_size=max(6, min(int(services.settings.analysis_batch_size * 1.5), 20)),
        unopened=unopened,
    )


# -- the explainer of an item, and the talk under it --------------------------------
def _explainer_dict(explainer: Explainer) -> dict[str, Any]:
    return {
        "id": explainer.id,
        "item_id": explainer.item_id,
        "markdown": explainer.markdown,
        "basis": explainer.basis,
        "generated_by": explainer.generated_by,
        "model": explainer.model,
        "citations": explainer.citations or [],
        "created_at": iso(explainer.created_at),
    }


def _message_dict(message: TutorMessage) -> dict[str, Any]:
    return {
        "id": message.id,
        "role": message.role,
        "content": message.content,
        "citations": message.citations or [],
        "meta": message.meta or {},
        "created_at": iso(message.created_at),
    }


@tutor.get("/{item_id}/explainer", response_model=ExplainerResponse)
def get_explainer(item_id: str, session: Session = Depends(get_session)) -> dict[str, Any]:
    load_item(session, item_id)
    explainer = (
        session.execute(select(Explainer).where(Explainer.item_id == item_id).order_by(Explainer.created_at.desc()))
        .scalars()
        .first()
    )
    return {"explainer": _explainer_dict(explainer) if explainer else None}


class ExplainRequest(BaseModel):
    force: bool = False


@tutor.post("/{item_id}/explainer")
def create_explainer(
    item_id: str, body: ExplainRequest, services=Depends(get_services), session: Session = Depends(get_session)
) -> dict[str, Any]:
    explainer = tutor_service.explain(services, session, item_id, force=body.force)
    return {"explainer": _explainer_dict(explainer)}


@tutor.get("/{item_id}/tutor/messages", response_model=TutorMessages)
def tutor_messages(item_id: str, session: Session = Depends(get_session)) -> dict[str, Any]:
    tutor_session = tutor_service.get_or_create_session(session, item_id)
    return {
        "session_id": tutor_session.id,
        "messages": [_message_dict(row) for row in tutor_service.list_messages(session, tutor_session.id)],
    }


class ChatRequest(BaseModel):
    content: str = Field(min_length=1, max_length=4000)


@tutor.post("/{item_id}/tutor/messages", status_code=201)
def tutor_chat(
    item_id: str, body: ChatRequest, services=Depends(get_services), session: Session = Depends(get_session)
) -> dict[str, Any]:
    tutor_session = tutor_service.get_or_create_session(session, item_id)
    message = tutor_service.chat(services, session, tutor_session, body.content)
    return {"session_id": tutor_session.id, "message": _message_dict(message)}


# -- the preferences page (the storage is base/preferences.py) ----------------------
def _meta(services: Any, session: Session) -> dict[str, Any]:
    # A ScalarResult is a one-shot iterator: materialise it, or the second pass below sees nothing.
    topics = list(session.execute(select(Topic).where(Topic.status == "active").order_by(Topic.sort_order)).scalars())
    affinity = preferences_service.affinity_map(session)
    names = {topic.id: topic.name for topic in topics}
    return {
        "topics": [
            {"id": topic.id, "name": topic.name, "name_en": topic.name_en, "parent_id": topic.parent_id}
            for topic in topics
        ],
        "providers": services.search.status(),
        "provider_labels": {name: provider.label for name, provider in services.search.providers.items()},
        "learned_interest": [
            {"topic_id": topic_id, "topic": names.get(topic_id, topic_id), "score": round(score, 1)}
            for topic_id, score in sorted(affinity.items(), key=lambda row: -abs(row[1]))
        ],
        "llm": services.describe_llm(),
        "demo_mode": services.is_demo,
        "scan_lead_minutes": LEAD_MINUTES,
    }


def _saved_at(session: Session) -> dict[str, Any]:
    """When the reader last saved; None until the first save."""
    row = session.get(Preference, 1)
    return {"updated_at": iso(row.updated_at) if row is not None and row.updated_at is not None else None}


@preferences.get("", response_model=PreferencesResponse)
def get_preferences_endpoint(services=Depends(get_services), session: Session = Depends(get_session)) -> dict[str, Any]:
    data = preferences_service.get_preferences(session)
    return {"preferences": data, "meta": _meta(services, session), **_saved_at(session)}


@preferences.put("")
def put_preferences(
    services=Depends(get_services), session: Session = Depends(get_session), patch: dict[str, Any] = Body(...)
) -> dict[str, Any]:
    thresholds = ("repo_min_stars", "paper_min_citations")
    before = preferences_service.get_preferences(session)
    saved = preferences_service.save_preferences(session, patch)
    log_activity(session, "preferences", "更新了研究偏好", {"keys": sorted(patch)})
    settled: dict[str, int] = {}
    if any(saved[key] != before[key] for key in thresholds):
        # A threshold moved: what each paper and repository has recorded is judged again, and the tree follows.
        signal.rejudge(session, saved)
        settled = stale.settle_signal(session)
    return {"preferences": saved, "meta": _meta(services, session), "settled": settled, **_saved_at(session)}


@preferences.post("/reset-learning")
def reset_learning(services=Depends(get_services), session: Session = Depends(get_session)) -> dict[str, Any]:
    preferences_service.reset_learning(session)
    preferences_service.preferences_changed(session, preferences_service.get_preferences(session))
    log_activity(session, "preferences", "清除了根据反馈学到的兴趣权重")
    return {"preferences": preferences_service.get_preferences(session), "meta": _meta(services, session)}


# -- conversations ------------------------------------------------------------------
def _conversation_dict(conversation: Conversation, session: Session | None = None) -> dict[str, Any]:
    return {
        "id": conversation.id,
        "context_type": conversation.context_type,
        "context_id": conversation.context_id,
        "context_label": (
            conversation_service.context_ref(session, conversation.context_type, conversation.context_id)
            if session is not None and conversation.context_type
            else ""
        ),
        "title": conversation.title,
        "created_at": iso(conversation.created_at),
        "updated_at": iso(conversation.updated_at),
    }


class CreateRequest(BaseModel):
    context_type: str | None = None  # None (the library) | card
    context_id: str | None = None


class MessageRequest(BaseModel):
    content: str = Field(min_length=1, max_length=4000)


@conversations.get("/current", response_model=CurrentConversation)
def current(
    context_type: str | None = None,
    context_id: str | None = None,
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    conversation = conversation_service.latest(session, context_type, context_id)
    messages = conversation_service.list_messages(session, conversation.id) if conversation else []
    return {
        "conversation": _conversation_dict(conversation, session) if conversation else None,
        "messages": [_message_dict(row) for row in messages],
    }


@conversations.get("", response_model=ConversationsResponse)
def listing(session: Session = Depends(get_session), limit: int = 50) -> dict[str, Any]:
    """Every conversation that was talked in, newest first: for 「我的 › 对话」."""
    return {"conversations": conversation_service.listing(session, limit=limit)}


@conversations.post("", status_code=201)
def create(body: CreateRequest, session: Session = Depends(get_session)) -> dict[str, Any]:
    conversation = conversation_service.create(session, body.context_type, body.context_id)
    return {"conversation": _conversation_dict(conversation, session)}


@conversations.get("/{conversation_id}/messages", response_model=ConversationMessages)
def messages(conversation_id: str, session: Session = Depends(get_session)) -> dict[str, Any]:
    conversation = conversation_service.get(session, conversation_id)
    return {
        "conversation": _conversation_dict(conversation, session),
        "messages": [_message_dict(row) for row in conversation_service.list_messages(session, conversation.id)],
    }


@conversations.post("/{conversation_id}/messages", status_code=201)
def send(
    conversation_id: str,
    body: MessageRequest,
    services=Depends(get_services),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    conversation = conversation_service.get(session, conversation_id)
    message = conversation_service.chat(services, session, conversation, body.content)
    return {"conversation_id": conversation.id, "message": _message_dict(message)}


# -- trails -------------------------------------------------------------------------
class Step(BaseModel):
    # card | source | case | other
    kind: str = Field(min_length=1, max_length=16)
    label: str = Field(default="", max_length=160)
    ref: dict[str, Any] = {}
    via: str = Field(default="", max_length=160)


class TrailRequest(BaseModel):
    steps: list[Step] = Field(min_length=2, max_length=trail_service.MAX_STEPS)
    page: str = Field(default="", max_length=8)  # map | text: 漫游的地形图 or 文字页; kept when empty


class TrailPatch(BaseModel):
    saved: bool | None = None
    name: str | None = Field(default=None, max_length=200)


def _load(session: Session, trail_id: str) -> Trail:
    trail = session.get(Trail, trail_id)
    if trail is None:
        raise LookupError("足迹不存在")
    return trail


def _full(session: Session, trail: Trail) -> dict[str, Any]:
    return trail_service.trail_dict(trail, trail_service.stops_of(session, trail.id))


@trails.get("", response_model=TrailsResponse)
def list_trails(session: Session = Depends(get_session), limit: int = 50) -> dict[str, Any]:
    # kept walks first, then the most recent
    rows = session.execute(select(Trail).order_by(Trail.saved.desc(), Trail.updated_at.desc()).limit(limit)).scalars()
    return {"trails": [_full(session, trail) for trail in rows]}


@trails.post("", status_code=201)
def create_trail(body: TrailRequest, session: Session = Depends(get_session)) -> dict[str, Any]:
    trail = Trail(page=body.page)
    session.add(trail)
    session.flush()
    trail_service.write_stops(session, trail, [step.model_dump() for step in body.steps])
    return _full(session, trail)


@trails.put("/{trail_id}")
def replace(trail_id: str, body: TrailRequest, session: Session = Depends(get_session)) -> dict[str, Any]:
    trail = _load(session, trail_id)
    trail_service.write_stops(session, trail, [step.model_dump() for step in body.steps])
    if body.page:
        trail.page = body.page
    trail.updated_at = utcnow()
    return _full(session, trail)


@trails.patch("/{trail_id}")
def patch(trail_id: str, body: TrailPatch, session: Session = Depends(get_session)) -> dict[str, Any]:
    """「保存足迹」: ``saved`` true keeps it for good (and names it from its stops unless a name came), false lets
    the 30 days run again."""
    trail = _load(session, trail_id)
    if body.saved is not None:
        trail.saved = body.saved
    if body.name is not None:
        trail.name = truncate(body.name.strip(), 200)
    elif trail.saved and not trail.name:
        trail.name = trail_service.name_of(
            trail_service.trail_dict(trail, trail_service.stops_of(session, trail.id))["steps"]
        )
    session.flush()
    return _full(session, trail)


@trails.delete("/{trail_id}", status_code=204)
def remove(trail_id: str, session: Session = Depends(get_session)) -> None:
    trail = _load(session, trail_id)
    session.execute(delete(TrailStop).where(TrailStop.trail_id == trail.id))
    session.delete(trail)
    session.flush()

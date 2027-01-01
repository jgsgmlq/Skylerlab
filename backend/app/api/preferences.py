"""Personal research preferences and the followed official feeds."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Body, Depends, Request
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api import get_services, get_session
from app.models import Feed, Preference, Topic
from app.schemas.collect import (
    FeedsResponse,
)
from app.schemas.me import (
    PreferencesResponse,
)
from app.serializers import feed_dict
from app.services import kb, signal
from app.services import preferences as preferences_service
from app.services.events import log_activity
from app.services.poll import poll_feeds
from app.services.scheduler import LEAD_MINUTES
from app.utils import host_of, iso, utcnow

preferences = APIRouter(prefix="/preferences", tags=["preferences"])
feeds = APIRouter(prefix="/feeds", tags=["feeds"])
routers = [preferences, feeds]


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
        settled = kb.settle_signal(session)
    return {"preferences": saved, "meta": _meta(services, session), "settled": settled, **_saved_at(session)}


@preferences.post("/reset-learning")
def reset_learning(services=Depends(get_services), session: Session = Depends(get_session)) -> dict[str, Any]:
    preferences_service.reset_learning(session)
    preferences_service.refresh_all(session, preferences_service.get_preferences(session)["weights"])
    log_activity(session, "preferences", "清除了根据反馈学到的兴趣权重")
    return {"preferences": preferences_service.get_preferences(session), "meta": _meta(services, session)}


# -- feeds ------------------------------------------------------------------------------
class FeedRequest(BaseModel):
    url: str = Field(min_length=8, max_length=2000)
    name: str = Field(default="", max_length=120)
    topic_id: str | None = None


class FeedPatch(BaseModel):
    enabled: bool | None = None
    name: str | None = Field(default=None, max_length=120)


def _load_feed(session: Session, feed_id: str) -> Feed:
    feed = session.get(Feed, feed_id)
    if feed is None:
        raise LookupError("订阅源不存在")
    return feed


@feeds.get("", response_model=FeedsResponse)
def list_feeds(request: Request, session: Session = Depends(get_session)) -> dict[str, Any]:
    return {"feeds": [feed_dict(feed) for feed in session.execute(select(Feed).order_by(Feed.created_at)).scalars()]}


@feeds.post("", status_code=201)
def add_feed(
    body: FeedRequest, services=Depends(get_services), session: Session = Depends(get_session)
) -> dict[str, Any]:
    url = body.url.strip()
    provider = services.search.providers.get("feeds")
    try:
        title, entries = provider.fetch_feed(url)
    except Exception as exc:
        raise ValueError(f"无法读取该订阅源：{getattr(exc, 'message', exc)}") from exc
    if session.execute(select(Feed).where(Feed.url == url)).scalars().first() is not None:
        raise ValueError("该订阅源已存在")
    feed = Feed(
        url=url,
        name=body.name.strip() or title or host_of(url),
        enabled=True,
        topic_id=body.topic_id,
        origin="user",
        last_status="ok",
        last_fetched_at=utcnow(),
    )
    session.add(feed)
    session.flush()
    log_activity(session, "feeds", f"新增官方博客源：{feed.name}", {"id": feed.id})
    return {**feed_dict(feed), "entries": len(entries)}


@feeds.patch("/{feed_id}")
def patch_feed(feed_id: str, body: FeedPatch, session: Session = Depends(get_session)) -> dict[str, Any]:
    feed = _load_feed(session, feed_id)
    if body.enabled is not None:
        feed.enabled = body.enabled
    if body.name is not None and body.name.strip():
        feed.name = body.name.strip()
    session.flush()
    return feed_dict(feed)


@feeds.delete("/{feed_id}", status_code=204)
def delete_feed(feed_id: str, session: Session = Depends(get_session)) -> None:
    session.delete(_load_feed(session, feed_id))


@feeds.post("/check")
def check_feeds(services=Depends(get_services), session: Session = Depends(get_session)) -> dict[str, Any]:
    """Fetch every feed once and record whether it is reachable."""
    provider = services.search.providers.get("feeds")
    rows = []
    for feed in session.execute(select(Feed).where(Feed.enabled.is_(True)).order_by(Feed.created_at)).scalars():
        try:
            _, entries = provider.fetch_feed(feed.url)
            feed.last_status, feed.last_error = "ok", ""
            rows.append({"id": feed.id, "ok": True, "entries": len(entries)})
        except Exception as exc:
            message = getattr(exc, "message", str(exc))
            feed.last_status, feed.last_error = "error", message
            rows.append({"id": feed.id, "ok": False, "error": message})
        feed.last_fetched_at = utcnow()
    session.flush()
    return {"results": rows}


@feeds.post("/poll")
def poll_followed_feeds(services=Depends(get_services), session: Session = Depends(get_session)) -> dict[str, Any]:
    """Fetch the followed feeds once and keep what is new. The Hub asks for this when it is opened."""
    result = poll_feeds(services, session)
    if result.get("added"):
        log_activity(session, "feeds", f"拉取订阅：新收录 {result['added']} 条", {"added": result["added"]})
    return result

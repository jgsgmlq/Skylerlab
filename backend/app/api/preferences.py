"""Personal research preferences. The followed feeds moved to ``app/collect/router.py``."""

from __future__ import annotations

from typing import Any

from fastapi import (
    APIRouter,
    Body,
    Depends,
)
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api import get_services, get_session
from app.base import preferences as preferences_service
from app.base.events import log_activity
from app.base.utils import iso
from app.knowledge import signal, stale
from app.models import Preference, Topic
from app.pipeline.scheduler import LEAD_MINUTES
from app.schemas.me import PreferencesResponse

preferences = APIRouter(prefix="/preferences", tags=["preferences"])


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


routers = [preferences]

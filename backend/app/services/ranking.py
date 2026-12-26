"""How items are ordered. Popularity and technical significance stay separate assessments;
the ordering score below is a transparent, user-weighted mix used only for display."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Item, TagAffinity
from app.utils import clamp, utcnow

DEFAULT_WEIGHTS = {"technical": 35, "popularity": 15, "relevance": 20, "recency": 30}
NEUTRAL = 2.5  # an unassessed dimension neither helps nor hurts
PUBLISHER_BONUS = 0.06  # a followed company's own writing, about as much as three extra sources


def normalised_weights(weights: dict | None) -> dict[str, float]:
    raw = {key: max(0.0, float((weights or {}).get(key, default))) for key, default in DEFAULT_WEIGHTS.items()}
    total = sum(raw.values()) or 1.0
    return {key: value / total for key, value in raw.items()}


def attention(
    item: Item, weights: dict | None = None, half_life_days: float = 10.0, affinity: dict[str, float] | None = None
) -> float:
    """Ordering score in roughly ``[0, 1]``.

    Recency uses a half-life so a three-week-old item counts for half as much as a fresh one.
    Corroboration (seen through several sources) and learned interest add small bounded bonuses, and so
    does coming from a followed company first-hand.
    """
    w = normalised_weights(weights)
    reference = item.published_at or item.created_at or utcnow()
    age_days = max((utcnow() - reference).total_seconds() / 86400, 0.0)
    recency = 0.5 ** (age_days / max(half_life_days, 0.5))
    technical = (item.tech_level or NEUTRAL) / 5
    popularity = (item.pop_level or NEUTRAL) / 5
    relevance = (item.relevance_level or NEUTRAL) / 5
    corroboration = min(max((item.mention_count or 1) - 1, 0), 4) * 0.025
    interest = clamp(sum((affinity or {}).get(topic.id, 0.0) for topic in item.topics) * 0.01, -0.08, 0.08)
    origin = PUBLISHER_BONUS if item.publisher else 0.0
    return round(
        w["technical"] * technical
        + w["popularity"] * popularity
        + w["relevance"] * relevance
        + w["recency"] * recency
        + corroboration
        + interest
        + origin,
        4,
    )


def update_attention(
    session: Session,
    items: list[Item],
    weights: dict | None,
    half_life_days: float = 10.0,
    affinity: dict[str, float] | None = None,
) -> None:
    for item in items:
        item.attention_score = attention(item, weights, half_life_days, affinity)
    session.flush()


def refresh_all(session: Session, weights: dict | None, half_life_days: float = 10.0) -> int:
    """Recompute every score, e.g. after the weights or the taxonomy changed."""
    affinity = {
        row.topic_id: row.score for row in session.execute(select(TagAffinity).where(TagAffinity.score != 0)).scalars()
    }
    count = 0
    for item in session.execute(select(Item)).scalars():
        item.attention_score = attention(item, weights, half_life_days, affinity)
        count += 1
        if count % 500 == 0:
            session.flush()
    session.flush()
    return count


def recency_days(item: Item) -> float:
    reference = item.published_at or item.created_at or datetime.min
    return max((utcnow() - reference).total_seconds() / 86400, 0.0)

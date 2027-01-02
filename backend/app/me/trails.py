"""Trails: the walks the reader made through the tree, recorded as they grow.

One the reader asked to keep (``saved``) stays; the others are pruned after ``KEEP_DAYS`` (``prune``, run at
startup). A stop keeps what opens it again (``ref``: a card or case id, or an issue and a source number).
"""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.base.utils import iso, squash_ws, truncate, utcnow
from app.models import Trail, TrailStop

KEEP_DAYS = 30
MAX_STEPS = (
    15  # what the text page's trail keeps (the newest 15 stops, the user's word on 2026-12-31); a trail is never longer
)


def name_of(steps: list[dict[str, Any]]) -> str:
    """``first › … › last``, from the stops' own labels."""
    labels = [step.get("label", "") for step in steps if step.get("label")]
    if not labels:
        return ""
    if len(labels) == 1:
        return labels[0]
    return f"{labels[0]} › … › {labels[-1]}" if len(labels) > 2 else " › ".join(labels)


def stops_of(session: Session, trail_id: str) -> list[TrailStop]:
    return list(
        session.execute(select(TrailStop).where(TrailStop.trail_id == trail_id).order_by(TrailStop.position)).scalars()
    )


def write_stops(session: Session, trail: Trail, steps: list[dict[str, Any]]) -> None:
    """The trail is these steps, in this order; whatever it held before goes."""
    session.execute(delete(TrailStop).where(TrailStop.trail_id == trail.id))
    for position, step in enumerate(steps[:MAX_STEPS]):
        session.add(
            TrailStop(
                trail_id=trail.id,
                position=position,
                kind=str(step.get("kind") or "other")[:16],
                label=truncate(squash_ws(str(step.get("label") or "")), 160),
                ref={k: v for k, v in (step.get("ref") or {}).items() if isinstance(v, (str, int))},
                via=truncate(squash_ws(str(step.get("via") or "")), 160),
            )
        )
    session.flush()


def trail_dict(trail: Trail, stops: list[TrailStop]) -> dict[str, Any]:
    return {
        "id": trail.id,
        "name": trail.name,
        "saved": trail.saved,
        "page": trail.page or "",
        "created_at": iso(trail.created_at),
        "updated_at": iso(trail.updated_at),
        "steps": [{"kind": s.kind, "label": s.label, "ref": s.ref or {}, "via": s.via} for s in stops],
    }


def prune(session: Session, *, days: int = KEEP_DAYS) -> int:
    """Trails nobody asked to keep that have not grown for ``days``; their stops go with them."""
    stale = (
        session.execute(
            select(Trail.id).where(Trail.saved.is_(False), Trail.updated_at < utcnow() - timedelta(days=days))
        )
        .scalars()
        .all()
    )
    if not stale:
        return 0
    session.execute(delete(TrailStop).where(TrailStop.trail_id.in_(stale)))
    session.execute(delete(Trail).where(Trail.id.in_(stale)))
    session.flush()
    return len(stale)

"""Trails over HTTP: the walks through the tree, recorded as they grow, kept or let go by the reader."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.api import get_session
from app.base.utils import truncate, utcnow
from app.models import Trail, TrailStop
from app.schemas.me import (
    TrailsResponse,
)
from app.services import trails

router = APIRouter(prefix="/trails", tags=["trails"])
routers = [router]


class Step(BaseModel):
    # card | source | case | other
    kind: str = Field(min_length=1, max_length=16)
    label: str = Field(default="", max_length=160)
    ref: dict[str, Any] = {}
    via: str = Field(default="", max_length=160)


class TrailRequest(BaseModel):
    steps: list[Step] = Field(min_length=2, max_length=trails.MAX_STEPS)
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
    return trails.trail_dict(trail, trails.stops_of(session, trail.id))


@router.get("", response_model=TrailsResponse)
def list_trails(session: Session = Depends(get_session), limit: int = 50) -> dict[str, Any]:
    # kept walks first, then the most recent
    rows = session.execute(select(Trail).order_by(Trail.saved.desc(), Trail.updated_at.desc()).limit(limit)).scalars()
    return {"trails": [_full(session, trail) for trail in rows]}


@router.post("", status_code=201)
def create(body: TrailRequest, session: Session = Depends(get_session)) -> dict[str, Any]:
    trail = Trail(page=body.page)
    session.add(trail)
    session.flush()
    trails.write_stops(session, trail, [step.model_dump() for step in body.steps])
    return _full(session, trail)


@router.put("/{trail_id}")
def replace(trail_id: str, body: TrailRequest, session: Session = Depends(get_session)) -> dict[str, Any]:
    trail = _load(session, trail_id)
    trails.write_stops(session, trail, [step.model_dump() for step in body.steps])
    if body.page:
        trail.page = body.page
    trail.updated_at = utcnow()
    return _full(session, trail)


@router.patch("/{trail_id}")
def patch(trail_id: str, body: TrailPatch, session: Session = Depends(get_session)) -> dict[str, Any]:
    """「保存足迹」: ``saved`` true keeps it for good (and names it from its stops unless a name came), false lets
    the 30 days run again."""
    trail = _load(session, trail_id)
    if body.saved is not None:
        trail.saved = body.saved
    if body.name is not None:
        trail.name = truncate(body.name.strip(), 200)
    elif trail.saved and not trail.name:
        trail.name = trails.name_of(trails.trail_dict(trail, trails.stops_of(session, trail.id))["steps"])
    session.flush()
    return _full(session, trail)


@router.delete("/{trail_id}", status_code=204)
def remove(trail_id: str, session: Session = Depends(get_session)) -> None:
    trail = _load(session, trail_id)
    session.execute(delete(TrailStop).where(TrailStop.trail_id == trail.id))
    session.delete(trail)
    session.flush()

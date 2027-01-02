"""/api/reviews: the reviews written so far, the material one would be written from (for the confirm sheet), and
starting one as a run the tasks panel follows."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.api import get_services, get_session
from app.research.router import _guard_capacity
from app.schemas.studio import (
    ReviewMaterial,
    ReviewsResponse,
    ReviewsWithLatest,
)
from app.serializers import run_brief
from app.services import reviews

router = APIRouter(prefix="/reviews", tags=["reviews"])
routers = [router]


class ReviewRequest(BaseModel):
    days: int = 30


@router.get("", response_model=ReviewsResponse | ReviewsWithLatest)
def list_reviews(days: int | None = None, limit: int = 20, session: Session = Depends(get_session)) -> dict[str, Any]:
    """Finished reviews, newest first; with ``days``, the newest of that range as ``latest`` too."""
    listing = reviews.listing(session, limit)
    data: dict[str, Any] = {"reviews": listing}
    if days is not None:
        latest = reviews.latest(session, days)
        data["latest"] = reviews.review_dict(latest) if latest is not None else None
    return data


@router.get("/material", response_model=ReviewMaterial)
def material(days: int, session: Session = Depends(get_session)) -> dict[str, Any]:
    """What a review of ``days`` days would be written from: the numbered facts as the model sees them, and how
    many entries it may cite. No model call."""
    data = reviews.collect(session, days=days)
    return {
        "days": days,
        "since": data["since"],
        "until": data["until"],
        "lines": [{"label": label, "text": sentence} for label, sentence in data["lines"]],
        "entries": len(data["entries"]),
        "notes": len(data["notes"]),
        "chars": len(reviews.user_prompt(data)),
    }


@router.post("", status_code=202)
def start_review(
    body: ReviewRequest, services: Any = Depends(get_services), session: Session = Depends(get_session)
) -> dict[str, Any]:
    _guard_capacity(services, session)
    run = reviews.enqueue(services, session, days=body.days)
    return {"run": run_brief(run)}

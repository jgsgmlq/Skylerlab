"""The home page payload."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.api import get_services, get_session
from app.schemas.me import (
    Dashboard,
)
from app.services.dashboard import build_dashboard

router = APIRouter(tags=["dashboard"])
routers = [router]


@router.get("/dashboard", response_model=Dashboard)
def dashboard(
    services=Depends(get_services), session: Session = Depends(get_session), days: int = 7, unopened: bool = False
) -> dict[str, Any]:
    return build_dashboard(
        session,
        days,
        focus_size=max(6, min(int(services.settings.analysis_batch_size * 1.5), 20)),
        unopened=unopened,
    )

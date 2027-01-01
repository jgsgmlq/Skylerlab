"""What the reader's own pages read from the data directory: the model's account by day, and the backups."""

from __future__ import annotations

import sqlite3
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, Request
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api import get_session
from app.base.utils import utcnow
from app.models import ModelCall
from app.schemas.base import (
    BackupsResponse,
    UsageResponse,
)

router = APIRouter(tags=["data"])
routers = [router]


@router.get("/usage", response_model=UsageResponse)
def usage(session: Session = Depends(get_session), days: int = 30, tz: int = 0) -> dict[str, Any]:
    """Model calls grouped by day, kind and model: how many, and the tokens they used.

    ``tz`` is the minutes east of UTC that decide where a day starts for the reader; without it the day is UTC."""
    days = max(1, min(days, 365))
    day = func.date(func.datetime(ModelCall.created_at, f"+{int(tz)} minutes"))
    rows = session.execute(
        select(day, ModelCall.kind, ModelCall.model, func.count(), func.sum(ModelCall.total_tokens))
        .where(ModelCall.created_at >= utcnow() - timedelta(days=days))
        .group_by(day, ModelCall.kind, ModelCall.model)
        .order_by(day.desc(), func.count().desc())
    ).all()
    return {
        "days": days,
        "calls": [
            {"day": day, "kind": kind, "model": model, "count": int(count), "tokens": int(tokens or 0)}
            for day, kind, model, count, tokens in rows
        ],
    }


def _backups(request: Request) -> Path:
    return request.app.state.settings.data_dir / "backups"


def _one(path: Path) -> dict[str, Any]:
    stat = path.stat()
    return {
        "name": path.name,
        "mb": round(stat.st_size / 1_000_000, 1),
        "at": datetime.fromtimestamp(stat.st_mtime).isoformat(),
    }


@router.get("/backups", response_model=BackupsResponse)
def list_backups(request: Request) -> dict[str, Any]:
    folder = _backups(request)
    files = sorted(folder.glob("*.db"), key=lambda path: path.stat().st_mtime, reverse=True) if folder.is_dir() else []
    return {"backups": [_one(path) for path in files]}


@router.post("/backups", status_code=201)
def make_backup(request: Request) -> dict[str, Any]:
    """A consistent copy of the database made with SQLite's own backup API, while the server keeps running."""
    settings = request.app.state.settings
    source_path = settings.database_path or settings.data_dir / "hub.db"
    folder = _backups(request)
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / f"hub-{datetime.now():%Y%m%d-%H%M%S}.db"
    source = sqlite3.connect(str(source_path))
    try:
        dest = sqlite3.connect(str(target))
        try:
            source.backup(dest)
        finally:
            dest.close()
    finally:
        source.close()
    return {"backup": _one(target)}

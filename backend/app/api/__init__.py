"""HTTP layer: shared dependencies, error mapping and the aggregated ``/api`` router."""

from __future__ import annotations

import logging
from collections.abc import Iterator
from typing import Any

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from app import __version__
from app.base.llm import LLMError

logger = logging.getLogger(__name__)


def get_services(request: Request) -> Any:
    return request.app.state.services


def get_session(request: Request) -> Iterator[Session]:
    """One session per request, committed on success and rolled back on any exception."""
    session = request.app.state.services.db.session()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def install_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(LookupError)
    async def _not_found(_request: Request, exc: LookupError) -> JSONResponse:
        return JSONResponse(status_code=404, content={"detail": str(exc)})

    @app.exception_handler(ValueError)
    async def _bad_request(_request: Request, exc: ValueError) -> JSONResponse:
        return JSONResponse(status_code=400, content={"detail": str(exc)})

    @app.exception_handler(LLMError)
    async def _model_unavailable(_request: Request, exc: LLMError) -> JSONResponse:
        return JSONResponse(status_code=502, content={"detail": f"模型调用失败：{exc}"})


def build_api_router() -> Any:
    """Every router under ``/api``, mounted in the order the routes had before the domains got packages of their
    own, so `/api/openapi.json` lists them as it always did. A domain that has moved brings its routers itself
    (``app.collect.router``, ``app.knowledge.router``); the others stay in ``app/api/`` until their batch."""
    from fastapi import APIRouter

    from app.api import (
        conversations,
        dashboard,
        data,
        preferences,
        research,
        research_topics,
        research_topics_jobs,
        reviews,
        slides,
        system,
        trails,
        tutor,
    )
    from app.collect import router as collect
    from app.knowledge import router as knowledge

    api = APIRouter(prefix="/api")
    for router in (
        *system.routers,
        *dashboard.routers,
        collect.radar,
        collect.runs,
        collect.questions,
        *research.routers,
        *research_topics.routers,
        *research_topics_jobs.routers,
        *reviews.routers,
        *slides.routers,
        collect.items,
        *tutor.routers,
        collect.topics,
        *knowledge.routers,
        *preferences.routers,
        collect.feeds,
        collect.briefs,
        *data.routers,
        *conversations.routers,
        *trails.routers,
    ):
        api.include_router(router)
    return api


__all__ = ["__version__", "build_api_router", "get_services", "get_session", "install_error_handlers", "logger"]

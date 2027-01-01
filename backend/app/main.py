"""Application factory."""

from __future__ import annotations

import logging
import logging.handlers
from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from app import __version__
from app.api import build_api_router, install_error_handlers
from app.base.config import Settings, load_settings
from app.base.jobs import close_interrupted_runs
from app.container import Services
from app.pipeline.scheduler import Scheduler
from app.pipeline.seed import seed
from app.services.trails import prune as prune_trails

logger = logging.getLogger(__name__)


def configure_logging(settings: Settings) -> None:
    root = logging.getLogger()
    root.setLevel(getattr(logging, settings.log_level.upper(), logging.INFO))
    if root.handlers:
        return
    formatter = logging.Formatter("%(asctime)s %(levelname)-7s %(name)s: %(message)s")
    console = logging.StreamHandler()
    console.setFormatter(formatter)
    root.addHandler(console)
    try:
        log_dir = settings.data_dir / "logs"
        log_dir.mkdir(parents=True, exist_ok=True)
        file_handler = logging.handlers.RotatingFileHandler(
            log_dir / "hub.log", maxBytes=5_000_000, backupCount=3, encoding="utf-8"
        )
        file_handler.setFormatter(formatter)
        root.addHandler(file_handler)
    except OSError as exc:
        logger.warning("file logging disabled: %s", exc)
    for noisy in ("httpx", "httpcore", "feedparser"):
        logging.getLogger(noisy).setLevel(logging.WARNING)


def create_app(
    settings: Settings | None = None, *, services: Services | None = None, start_scheduler: bool = True
) -> FastAPI:
    settings = settings or load_settings()
    configure_logging(settings)
    services = services or Services.build(settings)
    services.db.ensure_schema()
    with services.db.session() as session:
        seed(session)
        interrupted = close_interrupted_runs(session)
        prune_trails(session)  # walks nobody kept that stopped growing 30 days ago
        session.commit()
    if interrupted:
        logger.warning("%d 个任务在服务停止时被中断，已标记为失败", interrupted)

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        scheduler = Scheduler(services) if start_scheduler else None
        if scheduler is not None:
            scheduler.start()
        status = (
            "演示模式（未配置模型 API Key）"
            if services.is_demo
            else f"已连接配置：{services.describe_llm().get('model')}"
        )
        logger.info("%s v%s 启动，%s；数据目录 %s", settings.app_name, __version__, status, settings.data_dir)
        logger.info(
            "可用信息源：%s", "、".join(name for names in services.search.groups().values() for name in names) or "无"
        )
        yield
        if scheduler is not None:
            scheduler.stop()

    app = FastAPI(
        title=settings.app_name,
        version=__version__,
        lifespan=lifespan,
        docs_url="/api/docs",
        openapi_url="/api/openapi.json",
    )
    app.state.services = services
    app.state.settings = settings
    install_error_handlers(app)
    app.include_router(build_api_router())
    if settings.cors_origins:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=[origin.strip() for origin in settings.cors_origins.split(",") if origin.strip()],
            allow_methods=["*"],
            allow_headers=["*"],
        )

    dist = settings.frontend_dist
    if (dist / "index.html").is_file():
        if (dist / "assets").is_dir():
            app.mount("/assets", StaticFiles(directory=dist / "assets"), name="assets")

        # The front end is read from disk with no build and no versioned file names, so a browser may not reuse a
        # script or a stylesheet without asking (``no-cache``: store it, revalidate every time; the ETag makes
        # an unchanged file a 304). Without this Chrome keeps a fresh-enough old ``app.js`` on a normal reload.
        no_cache = {"Cache-Control": "no-cache"}

        @app.get("/{path:path}", include_in_schema=False)
        def spa(path: str) -> Any:
            if path.startswith("api/"):
                raise HTTPException(status_code=404, detail="Not Found")
            candidate = dist / path
            if path and candidate.is_file():
                return FileResponse(candidate, headers=no_cache)
            return FileResponse(dist / "index.html", headers=no_cache)

    return app

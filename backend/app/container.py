"""Wiring. One object holds the configured services; the app and every background job read it
from a single place instead of importing module-level singletons."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING

import httpx

from app.config import Settings
from app.db import Database
from app.llm import BaseLLM, DemoLLM, OpenAICompatibleLLM
from app.search import SearchService
from app.services.fetch import FetchService
from app.services.usage import UsageLedger

if TYPE_CHECKING:
    from app.services.jobs import JobManager


def build_llms(settings: Settings) -> tuple[BaseLLM, BaseLLM]:
    """Return ``(research model, analysis model)``. With no key both are the demo stand-in.

    Each model client owns its connections and waits ``llm_timeout``. It must not share the client used
    for sources, which gives up after ``http_timeout``: a model that thinks for a minute would time out."""
    if settings.llm_mode == "demo":
        return DemoLLM(), DemoLLM()
    kwargs = {
        "api_key": settings.llm_api_key,
        "base_url": settings.resolved_base_url,
        "temperature": settings.llm_temperature,
        "timeout": settings.llm_timeout,
        "max_tokens": settings.llm_max_tokens,
        "extra_body": settings.extra_body,
        "provider": settings.provider_key,
    }
    main = OpenAICompatibleLLM(model=settings.resolved_model, **kwargs)
    if settings.llm_fast_model and settings.llm_fast_model != settings.resolved_model:
        # Per-item analysis is high-volume, low-difficulty work; a cheaper model suffices.
        return main, OpenAICompatibleLLM(model=settings.llm_fast_model, **kwargs)
    return main, main


@dataclass
class Services:
    settings: Settings
    db: Database
    llm: BaseLLM  # research, radar and tutoring
    analysis_llm: BaseLLM  # per-item analysis
    usage: UsageLedger
    search: SearchService
    fetcher: FetchService
    http: httpx.Client
    jobs: JobManager

    @property
    def is_demo(self) -> bool:
        return self.llm.is_demo

    @classmethod
    def build(
        cls,
        settings: Settings,
        *,
        llm: BaseLLM | None = None,
        analysis_llm: BaseLLM | None = None,
        search: SearchService | None = None,
        http: httpx.Client | None = None,
        url_resolver: Callable[..., list] | None = None,
    ) -> Services:
        from app.services.jobs import JobManager

        http = http or httpx.Client(
            timeout=httpx.Timeout(settings.http_timeout, connect=10.0),
            headers={"User-Agent": settings.http_user_agent, "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8"},
        )
        search = search or SearchService.from_settings(settings, http)
        llm, analysis_llm = llm, analysis_llm
        if llm is None:
            llm, analysis_llm = build_llms(settings)
        elif analysis_llm is None:
            analysis_llm = llm
        db = Database(settings.db_path)
        usage = UsageLedger(db.session)
        llm, analysis_llm = usage.wrap(llm, analysis_llm)
        return cls(
            settings=settings,
            db=db,
            llm=llm,
            analysis_llm=analysis_llm,
            usage=usage,
            search=search,
            fetcher=FetchService(
                http, arxiv=search.providers.get("arxiv"), github_token=settings.github_token, resolver=url_resolver
            ),
            http=http,
            jobs=JobManager(max_workers=max(1, settings.max_concurrent_jobs)),
        )

    def describe_llm(self) -> dict:
        info = self.llm.describe()
        if self.analysis_llm is not self.llm:
            info["analysis_model"] = self.analysis_llm.describe().get("model")
        return info

    def close(self) -> None:
        self.jobs.shutdown()
        self.llm.close()
        if self.analysis_llm is not self.llm:
            self.analysis_llm.close()
        self.http.close()
        self.usage.close()
        self.db.dispose()

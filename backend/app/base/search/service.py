"""Provider registry: runs a group of sources for one query and records per-source health."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from typing import Any

import httpx

from app.base.config import Settings
from app.base.search.arxiv import ArxivProvider
from app.base.search.base import ProviderError, SearchHit, SearchProvider, SearchQuery
from app.base.search.github import GitHubProvider
from app.base.search.hackernews import HackerNewsProvider
from app.base.search.huggingface import HuggingFaceProvider
from app.base.search.rss import FeedProvider
from app.base.search.tavily import TavilyProvider
from app.base.search.wechat import WechatProvider
from app.base.search.zhipu import ZhipuSearchProvider
from app.base.utils import iso, utcnow

# kind -> (label, providers in preference order)
KINDS: dict[str, tuple[str, tuple[str, ...]]] = {
    "web": ("网页搜索", ("tavily", "zhipu_search")),
    "papers": ("论文", ("arxiv", "huggingface")),
    "code": ("开源项目", ("github",)),
    "models": ("模型", ("huggingface",)),
    "community": ("社区讨论", ("hackernews",)),
    "feeds": ("官方博客", ("feeds",)),
    "wechat": ("公众号与官网", ("wechat",)),
}


@dataclass
class MultiResult:
    hits: list[SearchHit] = field(default_factory=list)
    status: dict[str, dict[str, Any]] = field(default_factory=dict)

    @property
    def errors(self) -> str:
        """What went wrong, when nothing went right.

        Every provider of a kind is asked at once, so one that is over quota while another answers is
        the fallback doing its job, not a failure of the search; it stays visible in ``status`` only."""
        if any(row.get("ok") for row in self.status.values()):
            return ""
        return "；".join(f"{name}：{row['error']}" for name, row in self.status.items() if not row.get("ok"))


class SearchService:
    def __init__(self, providers: list[SearchProvider]):
        self.providers: dict[str, SearchProvider] = {provider.name: provider for provider in providers}
        self.health: dict[str, dict[str, Any]] = {
            name: {"calls": 0, "last_success_at": None, "last_error": None} for name in self.providers
        }

    @classmethod
    def from_settings(cls, settings: Settings, http: httpx.Client) -> SearchService:
        tavily = TavilyProvider(http, settings.tavily_api_key, settings.tavily_fallback_key)
        zhipu = ZhipuSearchProvider(http, settings.zhipu_search_key_effective, settings.zhipu_search_engine)
        return cls(
            [
                tavily,
                zhipu,
                ArxivProvider(http),
                GitHubProvider(http, settings.github_token),
                HuggingFaceProvider(http),
                HackerNewsProvider(http),
                FeedProvider(http),
                WechatProvider(http, [tavily, zhipu]),  # searches through the web providers built above
            ]
        )

    def groups(self) -> dict[str, list[str]]:
        """Configured provider names per kind."""
        configured = {name for name, provider in self.providers.items() if provider.is_configured()}
        return {kind: [name for name in names if name in configured] for kind, (_, names) in KINDS.items()}

    def usable(self, kind: str, enabled: list[str] | None = None) -> list[str]:
        """Configured providers of one kind that the preferences allow. An empty ``enabled`` allows all."""
        return [name for name in self.groups().get(kind, []) if not enabled or name in enabled]

    def usable_groups(self, enabled: list[str] | None = None) -> dict[str, list[str]]:
        return {kind: self.usable(kind, enabled) for kind in KINDS}

    def search_multi(self, kind: str, query: SearchQuery, enabled: list[str] | None = None) -> MultiResult:
        names = self.usable(kind, enabled)
        if kind == "papers":
            query.options.setdefault("hf_scope", "papers")
        result = MultiResult()
        if not names:
            return result
        with ThreadPoolExecutor(max_workers=min(4, len(names))) as pool:
            outcomes = list(pool.map(lambda name: self._run(name, query), names))
        for name, (hits, error) in zip(names, outcomes, strict=True):
            result.status[name] = {"ok": error is None, "count": len(hits), **({"error": error} if error else {})}
            result.hits.extend(hits)
        return result

    def _run(self, name: str, query: SearchQuery) -> tuple[list[SearchHit], str | None]:
        health = self.health[name]
        health["calls"] += 1
        try:
            hits = self.providers[name].search(query)
        except ProviderError as exc:
            message = str(exc)  # already carries the source name
            health["last_error"] = message
            return [], message
        except Exception as exc:  # a broken source must not take the whole search down
            message = f"{self.providers[name].label}：意外错误（{exc.__class__.__name__}）"
            health["last_error"] = message
            return [], message
        health["last_error"] = None
        health["last_success_at"] = utcnow()
        return hits, None

    def status(self) -> list[dict[str, Any]]:
        rows = []
        for name, provider in self.providers.items():
            row = provider.describe()
            row["health"] = {
                "calls": self.health[name]["calls"],
                "last_success_at": iso(self.health[name]["last_success_at"]),
                "last_error": self.health[name]["last_error"],
            }
            rows.append(row)
        return rows

    def check_all(self) -> list[dict[str, Any]]:
        """Live connectivity check for every configured provider."""
        names = [
            name for name, provider in self.providers.items() if provider.is_configured() and provider.name != "feeds"
        ]
        with ThreadPoolExecutor(max_workers=min(6, max(1, len(names)))) as pool:
            outcomes = pool.map(lambda name: self.providers[name].check(), names)
        return [{"name": name, **outcome} for name, outcome in zip(names, outcomes, strict=True)]

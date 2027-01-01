"""Search provider contract shared by every source."""

from __future__ import annotations

import re
import threading
import time
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any

import httpx

from app.base.utils import host_of, squash_ws, truncate, utcnow

TIME_RANGE_DAYS = {"day": 1, "week": 7, "month": 30, "year": 365}

_TIME_RANGE_ALIASES = {
    "d": "day",
    "day": "day",
    "1d": "day",
    "oneday": "day",
    "w": "week",
    "week": "week",
    "7d": "week",
    "oneweek": "week",
    "m": "month",
    "month": "month",
    "30d": "month",
    "onemonth": "month",
    "y": "year",
    "year": "year",
    "365d": "year",
    "oneyear": "year",
    "nolimit": None,
    "any": None,
    "all": None,
    "": None,
}


def normalize_time_range(value: object) -> str | None:
    if value is None:
        return None
    return _TIME_RANGE_ALIASES.get(str(value).strip().lower())


@dataclass
class SearchQuery:
    query: str = ""
    max_results: int = 8
    time_range: str | None = None  # day | week | month | year | None
    domains: list[str] | None = None
    topic: str = "general"  # general | news
    options: dict[str, Any] = field(default_factory=dict)

    def cutoff(self) -> datetime | None:
        days = TIME_RANGE_DAYS.get(self.time_range or "")
        return utcnow() - timedelta(days=days) if days else None


@dataclass
class SearchHit:
    title: str
    url: str
    snippet: str = ""
    source_name: str = ""
    source_type: str = "web"  # paper | repo | model | blog | news | community | web
    published_at: datetime | None = None
    event_at: datetime | None = None
    author: str | None = None
    lang: str | None = None
    extra: dict[str, Any] = field(default_factory=dict)
    provider: str = ""


class ProviderError(Exception):
    def __init__(self, provider: str, message: str):
        super().__init__(f"{provider}：{message}")
        self.provider = provider
        self.message = message


def response_detail(response: httpx.Response) -> str:
    try:
        body = response.json()
    except ValueError:
        return truncate(response.text, 200)
    if isinstance(body, dict):
        error = body.get("error", body)
        if isinstance(error, dict):
            return truncate(str(error.get("message") or error.get("msg") or ""), 200)
    return truncate(str(body), 200)


class SearchProvider(ABC):
    name: str = ""
    label: str = ""
    kind: str = "web"  # web | papers | code | models | community | feed
    requires_key: bool = False
    notes: str = ""
    check_query: str = "artificial intelligence"
    min_interval: float = 0.0  # seconds between calls, for sources that ask for it
    retry_delay: float = 1.5  # seconds before the single retry of a timed-out or refused request
    _last_call: float = 0.0
    _lock = threading.Lock()

    def __init__(self, http: httpx.Client):
        self.http = http

    @abstractmethod
    def is_configured(self) -> bool: ...

    @abstractmethod
    def search(self, query: SearchQuery) -> list[SearchHit]: ...

    def describe(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "label": self.label,
            "kind": self.kind,
            "configured": self.is_configured(),
            "requires_key": self.requires_key,
            "notes": self.notes,
        }

    def check(self) -> dict[str, Any]:
        try:
            hits = self.search(SearchQuery(query=self.check_query, max_results=2))
        except ProviderError as exc:
            return {"ok": False, "error": exc.message}
        return {"ok": True, "count": len(hits)}

    def _throttle(self) -> None:
        if not self.min_interval:
            return
        with type(self)._lock:
            wait = type(self)._last_call + self.min_interval - time.monotonic()
            if wait > 0:
                time.sleep(wait)
            type(self)._last_call = time.monotonic()

    def _request(self, method: str, url: str, **kwargs: Any) -> httpx.Response:
        for attempt in (1, 2):
            try:
                return self.http.request(method, url, **kwargs)
            except (httpx.TimeoutException, httpx.ConnectError) as exc:
                # One more try: the key-free sources are more often slow from one request than down.
                if attempt == 2:
                    raise self._transport_error(exc) from exc
                time.sleep(type(self).retry_delay)
            except httpx.HTTPError as exc:
                raise self._transport_error(exc) from exc
        raise AssertionError("unreachable")

    def _transport_error(self, exc: httpx.HTTPError) -> ProviderError:
        if isinstance(exc, httpx.TimeoutException):
            return ProviderError(self.label, "请求超时")
        return ProviderError(self.label, f"无法连接（{exc.__class__.__name__}）")

    def _json(self, response: httpx.Response, hints: dict[int, str] | None = None) -> dict[str, Any]:
        if response.status_code >= 400:
            hint = (hints or {}).get(response.status_code, f"返回 HTTP {response.status_code}")
            detail = response_detail(response)
            raise ProviderError(self.label, f"{hint}（{detail}）" if detail else hint)
        try:
            data = response.json()
        except ValueError as exc:
            raise ProviderError(self.label, "返回了无法解析的数据") from exc
        if not isinstance(data, dict):
            raise ProviderError(self.label, "返回了无法识别的数据结构")
        return data

    @staticmethod
    def _within(hit: SearchHit, cutoff: datetime | None) -> bool:
        return cutoff is None or hit.published_at is None or hit.published_at >= cutoff


def domain_hits_only(hits: list[SearchHit], domains: list[str] | None) -> list[SearchHit]:
    if not domains:
        return hits
    wanted = {d.lower().removeprefix("www.") for d in domains}
    return [h for h in hits if host_of(h.url) in wanted or any(host_of(h.url).endswith("." + d) for d in wanted)]


def keyword_terms(query: str) -> list[str]:
    return [t for t in squash_ws(query).lower().replace("，", " ").replace("、", " ").split(" ") if t]


_STOP_WORDS = {
    "the",
    "a",
    "an",
    "of",
    "for",
    "and",
    "or",
    "to",
    "in",
    "on",
    "with",
    "via",
    "using",
    "by",
    "from",
    "at",
    "is",
    "are",
    "new",
    "toward",
    "towards",
    "based",
    "approach",
    "study",
    "paper",
    "its",
    "into",
    "over",
}
_QUOTED = re.compile(r'"([^"]{2,80})"')
_TOKEN = re.compile(r"[\u4e00-\u9fff]{2,}|[a-z0-9][a-z0-9-]+")


def relevance_terms(query: str) -> list[str]:
    """Quoted phrases plus content words, lower-cased. CJK runs are kept whole."""
    lowered = (query or "").lower()
    phrases = _QUOTED.findall(lowered)
    words = [w for w in _TOKEN.findall(_QUOTED.sub(" ", lowered)) if w not in _STOP_WORDS and len(w) > 1]
    return phrases + words


def rank_by_relevance(hits: list[SearchHit], query: str) -> list[SearchHit]:
    """Order a date-sorted candidate list by how strongly it matches ``query``.

    Within a short time window "newest first" says nothing about importance; a title match
    is the cheapest reliable signal that a result is on topic.
    """
    terms = relevance_terms(query)

    def score(hit: SearchHit) -> tuple[int, datetime]:
        title, summary = hit.title.lower(), (hit.snippet or "").lower()
        value = sum(6 for term in terms if term in title) + sum(1 for term in terms if term in summary)
        if terms and all(term in title for term in terms):
            value += 4
        return value, hit.published_at or datetime.min

    return sorted(hits, key=score, reverse=True)


def on_topic(text: str, query: str) -> bool:
    """Whether every content word of ``query`` occurs in ``text`` as a whole word.

    Fuzzy search matches "AI" inside "air"; an acronym therefore only counts when it keeps
    its case. Used to drop the false positives a broad query brings back.
    """
    checks: list[re.Pattern[str]] = []
    for token in re.findall(r"[A-Za-z0-9][A-Za-z0-9+#.\-]*", query or ""):
        if token.lower() in _STOP_WORDS or len(token) < 2:
            continue
        if token.isupper() and len(token) <= 5:
            checks.append(re.compile(rf"(?<![A-Za-z]){re.escape(token)}(?![A-Za-z0-9])"))
        else:
            checks.append(re.compile(rf"(?<![A-Za-z0-9]){re.escape(token)}(?:s)?(?![A-Za-z0-9])", re.IGNORECASE))
    return not checks or all(pattern.search(text) for pattern in checks)

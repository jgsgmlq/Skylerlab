"""Official blog and release feeds maintained by the user in Preferences. No key needed."""

from __future__ import annotations

import calendar
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from typing import Any

import feedparser

from app.base.registry import host_publisher
from app.base.search.base import ProviderError, SearchHit, SearchProvider, SearchQuery, keyword_terms
from app.base.utils import date_in_link, host_of, parse_date, squash_ws, strip_html


def _struct_time(value: Any) -> datetime | None:
    try:
        stamp = datetime.fromtimestamp(calendar.timegm(value), tz=UTC)
    except (TypeError, ValueError, OverflowError):
        return None
    return parse_date(stamp)


class FeedProvider(SearchProvider):
    name = "feeds"
    label = "官方博客 RSS"
    kind = "feed"
    notes = "你在偏好设置中维护的官方博客与发布页，每次扫描都会巡检"
    check_query = ""

    def is_configured(self) -> bool:
        return True

    def fetch_feed(self, url: str) -> tuple[str, list[dict[str, Any]]]:
        response = self._request("GET", url)
        if response.status_code >= 400:
            raise ProviderError(host_of(url), f"返回 HTTP {response.status_code}")
        if 300 <= response.status_code < 400:
            # Redirects are not followed: the address a feed moved to has to be checked like any other.
            raise ProviderError(
                host_of(url), f"订阅地址已移动到 {response.headers.get('location', '新地址')}，请在偏好设置里更新"
            )
        parsed = feedparser.parse(response.content)
        if not parsed.entries:
            raise ProviderError(host_of(url), "不是可解析的 RSS/Atom 源")
        return parsed.feed.get("title") or host_of(url), list(parsed.entries)

    def search(self, query: SearchQuery) -> list[SearchHit]:
        feeds: list[dict[str, Any]] = query.options.get("feeds") or []
        status: dict[str, dict[str, Any]] = query.options.setdefault("feed_status", {})
        terms = keyword_terms(query.query)
        cutoff = query.cutoff()
        per_feed = int(query.options.get("per_feed", 10))

        def one(feed: dict[str, Any]) -> list[SearchHit]:
            try:
                title, entries = self.fetch_feed(feed["url"])
            except ProviderError as exc:
                status[feed["id"]] = {"ok": False, "error": exc.message}
                return []
            scored: list[tuple[int, datetime, SearchHit]] = []
            for entry in entries:
                hit = self._entry_hit(entry, feed, title, cutoff)
                if hit is None:
                    continue
                text = f"{hit.title} {hit.snippet}".lower()
                score = sum(1 for term in terms if term in text)
                if not terms or score > 0:
                    scored.append((score, hit.published_at or datetime.min.replace(tzinfo=None), hit))
            scored.sort(key=lambda row: (row[0], row[1]), reverse=True)
            hits = [row[2] for row in scored[:per_feed]]
            status[feed["id"]] = {"ok": True, "count": len(hits)}
            return hits

        if not feeds:
            return []
        with ThreadPoolExecutor(max_workers=6) as pool:
            groups = list(pool.map(one, feeds))
        return [hit for group in groups for hit in group]

    def entry_hits(
        self, entries: list[dict[str, Any]], feed: dict[str, Any], title: str, cutoff: datetime | None, limit: int = 10
    ) -> list[SearchHit]:
        """The entries of one feed inside the time window, newest first. No keywords, so everything counts."""
        hits = [hit for hit in (self._entry_hit(entry, feed, title, cutoff) for entry in entries) if hit is not None]
        hits.sort(key=lambda hit: hit.published_at or datetime.min.replace(tzinfo=None), reverse=True)
        return hits[:limit]

    def _entry_hit(self, entry: dict[str, Any], feed: dict[str, Any], title: str, cutoff) -> SearchHit | None:
        link = entry.get("link")
        if not link:
            return None
        published = _struct_time(entry.get("published_parsed") or entry.get("updated_parsed"))
        if published is None:
            published = date_in_link(link)  # some feeds (Meituan) carry the date only in the address
        if cutoff and (published is None or published < cutoff):
            return None
        body = entry.get("summary") or entry.get("description") or ""
        content = entry.get("content")
        if not body and isinstance(content, list) and content:
            body = content[0].get("value", "")
        return SearchHit(
            title=squash_ws(entry.get("title") or ""),
            url=link,
            snippet=strip_html(body)[:4000],
            source_name=title or host_of(link),
            source_type="blog",
            published_at=published,
            author=entry.get("author"),
            provider=self.name,
            extra={
                "feed_id": feed.get("id"),
                "feed_name": feed.get("name") or title,
                "publisher": feed.get("publisher") or host_publisher(link),
            },
        )

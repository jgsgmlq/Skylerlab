"""Fetching the followed feeds when the Hub is opened. No model and no web search: it costs a few
seconds and nothing else, so that what was published today is in the library before the daily scan."""

from __future__ import annotations

import threading
from concurrent.futures import ThreadPoolExecutor, wait
from datetime import timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.base.preferences import get_preferences
from app.base.search.base import SearchHit, SearchQuery
from app.base.utils import iso, utcnow
from app.collect import ingest
from app.collect.publishers import feed_publisher
from app.models import Feed

TIMEOUT = 8.0  # seconds the whole poll may take; a feed still loading is left out this time
MIN_GAP = timedelta(minutes=5)  # two openings closer together share one poll
PER_FEED = 10

_lock = threading.Lock()
_last: dict[str, Any] = {"at": None}


def reset() -> None:
    """Forget when the last poll was. For tests."""
    _last["at"] = None


def poll_feeds(services: Any, session: Session, *, timeout: float = TIMEOUT) -> dict[str, Any]:
    """Fetch every enabled feed once and keep what is new."""
    last = _last["at"]
    if last is not None and utcnow() - last < MIN_GAP:
        return {"skipped": True, "reason": "recent", "at": iso(last), "added": 0}
    if not _lock.acquire(blocking=False):
        return {"skipped": True, "reason": "busy", "added": 0}
    try:
        return _poll(services, session, timeout)
    finally:
        _lock.release()


def _poll(services: Any, session: Session, timeout: float) -> dict[str, Any]:
    at = _last["at"] = utcnow()
    answer: dict[str, Any] = {"skipped": False, "at": iso(at), "added": 0}
    provider = services.search.providers.get("feeds")
    enabled = get_preferences(session).get("enabled_providers") or []  # empty: every provider
    if provider is None or (enabled and "feeds" not in enabled):
        return {**answer, "skipped": True, "reason": "off"}
    feeds = list(session.execute(select(Feed).where(Feed.enabled.is_(True)).order_by(Feed.created_at)).scalars())
    cutoff = SearchQuery(time_range="week").cutoff()

    def one(feed: Feed) -> list[SearchHit]:
        title, entries = provider.fetch_feed(feed.url)
        source = {"id": feed.id, "name": feed.name, "publisher": feed_publisher(feed.url)}
        return provider.entry_hits(entries, source, title, cutoff, PER_FEED)

    pool = ThreadPoolExecutor(max_workers=8)
    futures = {pool.submit(one, feed): feed for feed in feeds}
    try:
        done, _ = wait(futures, timeout=timeout)
    finally:
        pool.shutdown(wait=False, cancel_futures=True)

    hits: list[SearchHit] = []
    failed: dict[str, str] = {}
    timed_out: list[str] = []
    for future, feed in futures.items():
        name = feed.name or feed.url
        if future not in done:
            timed_out.append(name)  # left as it was: one slow answer says nothing about the feed
            continue
        feed.last_fetched_at = at
        try:
            hits.extend(future.result())
        except Exception as exc:  # ProviderError, or whatever the parser raised
            message = getattr(exc, "message", str(exc))
            feed.last_status, feed.last_error = "error", message
            failed[name] = message
            continue
        feed.last_status, feed.last_error = "ok", ""
    # The poll comes back many times a day: an article the library already holds gets no new sighting from it.
    result = ingest.ingest_hits(session, hits, query="poll", mention_known=False)
    session.commit()
    return {
        **answer,
        "added": len(result.created),
        "updated": len(result.updated),
        "found": len(hits),
        "feeds": len(done),
        "timed_out": timed_out,
        "failed": failed,
    }

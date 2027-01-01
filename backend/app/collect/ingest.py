"""Normalise search hits, merge duplicates and persist them as knowledge-base items."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.base.fetch import PageContent
from app.base.search.base import SearchHit
from app.base.utils import detect_lang, host_of, normalize_url, squash_ws, title_key, utcnow
from app.collect.publishers import account_publisher, item_publisher
from app.models import Item, ItemContent, ItemMention

# Lower is more primary: when the same document surfaces through several sources, the item
# points at the most first-hand address.
PRIMARY_RANK = {"paper": 0, "repo": 0, "model": 1, "blog": 2, "feed": 2, "news": 3, "web": 4, "community": 5}
_KIND_BY_TYPE = {"paper": "paper", "repo": "repo", "model": "model", "blog": "blog"}
_SIGNAL_KEYS = ("stars", "forks", "points", "num_comments", "likes", "downloads", "upvotes", "score")
_TITLE_WINDOW = timedelta(days=60)


@dataclass
class IngestResult:
    items: list[Item] = field(default_factory=list)
    created: list[Item] = field(default_factory=list)
    updated: list[Item] = field(default_factory=list)

    @property
    def counts(self) -> dict[str, int]:
        return {"found": len(self.items), "new": len(self.created), "known": len(self.updated)}


def _signals(extra: dict) -> dict:
    return {key: extra[key] for key in _SIGNAL_KEYS if isinstance(extra.get(key), (int, float))}


def ingest_hits(
    session: Session,
    hits: list[SearchHit],
    *,
    run_id: str | None = None,
    query: str = "",
    is_demo: bool = False,
    mention_known: bool = True,
) -> IngestResult:
    """Store what the sources returned.

    ``mention_known=False`` leaves no mention row on an item the library already holds. A pass that
    comes back every hour would otherwise fill the item's list of sightings with its own name.
    """
    result = IngestResult()
    seen: set[str] = set()
    for hit in hits:
        title = squash_ws(hit.title) or host_of(hit.url) or hit.url
        normalized = normalize_url(hit.url)
        if not normalized:
            continue
        canonical, key = normalized
        if key in seen:  # several providers returned the same address in one pass
            continue
        seen.add(key)

        item = session.execute(select(Item).where(Item.url_key == key)).scalars().first()
        tkey = title_key(title)
        if item is None and tkey and hit.published_at is not None:
            # Same title within a two-month window: mirrors and reposts of one document.
            item = (
                session.execute(
                    select(Item).where(
                        Item.title_key == tkey,
                        Item.published_at.between(hit.published_at - _TITLE_WINDOW, hit.published_at + _TITLE_WINDOW),
                    )
                )
                .scalars()
                .first()
            )

        signals = _signals(hit.extra)
        fresh = item is None
        if item is None:
            item = Item(
                url=canonical,
                url_key=key,
                title=title,
                title_key=tkey,
                source_name=hit.source_name or host_of(canonical),
                publisher=item_publisher(canonical, hit.extra),
                source_type=hit.source_type or "web",
                kind=_KIND_BY_TYPE.get(hit.source_type or "", "other"),
                author=hit.author,
                lang=hit.lang or detect_lang(f"{title} {hit.snippet}"),
                published_at=hit.published_at,
                event_at=hit.event_at,
                snippet=(hit.snippet or "")[:4000],
                provider=hit.provider,
                extra={**hit.extra, **({"found_via": hit.source_name} if hit.extra.get("found_via") else {})},
                mention_count=1,
                is_demo=is_demo,
                first_run_id=run_id,
                first_query=query,
            )
            session.add(item)
            session.flush()  # assign the id before the mention row refers to it
            result.created.append(item)
        else:
            known = set(session.execute(select(ItemMention.provider).where(ItemMention.item_id == item.id)).scalars())
            if hit.provider not in known:
                # Corroboration means another source picked the item up, not another query on the same source.
                item.mention_count = (item.mention_count or 1) + 1
            if len(hit.snippet or "") > len(item.snippet or ""):
                item.snippet = (hit.snippet or "")[:4000]
            if item.published_at is None and hit.published_at is not None:
                item.published_at = hit.published_at
            if item.event_at is None and hit.event_at is not None:
                item.event_at = hit.event_at
            if not item.author and hit.author:
                item.author = hit.author
            publisher = item_publisher(canonical, hit.extra)
            if publisher and not item.publisher:
                item.publisher = publisher
            if PRIMARY_RANK.get(hit.source_type, 9) < PRIMARY_RANK.get(item.source_type, 9):
                item.url, item.source_name, item.source_type, item.provider = (
                    canonical,
                    hit.source_name,
                    hit.source_type,
                    hit.provider,
                )
                if squash_ws(hit.title):
                    item.title = title
            merged = dict(item.extra or {})
            for signal_key, value in signals.items():
                merged[signal_key] = max(value, merged.get(signal_key) or 0)
            item.extra = merged
            result.updated.append(item)

        if fresh or mention_known:
            session.add(
                ItemMention(
                    item_id=item.id,
                    url=canonical,
                    provider=hit.provider,
                    source_name=hit.source_name or host_of(canonical),
                    run_id=run_id,
                    query=query,
                    extra=signals,
                )
            )
        result.items.append(item)
    session.flush()
    return result


def backfill_publishers(session: Session) -> list[Item]:
    """Tag the items collected before their publisher was recognised. Returns the ones that changed."""
    tagged: list[Item] = []
    for item in session.execute(select(Item).where(Item.publisher == "")).scalars():
        publisher = item_publisher(item.url, item.extra) or account_publisher(item.source_name)
        if publisher:
            item.publisher = publisher
            tagged.append(item)
    session.flush()
    return tagged


def store_content(session: Session, item: Item, page: PageContent) -> ItemContent:
    """Record what was actually read for an item, and fill gaps from the page metadata."""
    content = session.get(ItemContent, item.id) or ItemContent(item_id=item.id)
    content.text = page.text
    content.status = page.status
    content.method = page.method
    content.format = page.format
    content.error = page.error
    content.fetched_at = utcnow()
    session.add(content)
    if page.status == "failed":
        item.content_status = "failed" if item.content_status != "fulltext" else "fulltext"
    elif page.fulltext:
        item.content_status = "fulltext"
    elif item.content_status == "none":
        item.content_status = "snippet"
    if item.published_at is None and page.published_at is not None:
        item.published_at = page.published_at
    if not item.author and page.author:
        item.author = page.author
    if page.title and (
        not item.title or item.title.rstrip("/") == item.url.rstrip("/") or item.title == host_of(item.url)
    ):
        item.title, item.title_key = page.title, title_key(page.title)
    if page.extra:
        merged = dict(item.extra or {})
        for key, value in page.extra.items():
            if value is not None and (key not in merged or merged[key] in (None, 0)):
                merged[key] = value
        item.extra = merged
    session.flush()
    return content


def create_item_from_page(
    session: Session, page: PageContent, *, run_id: str | None = None, query: str = ""
) -> Item | None:
    """Persist a page that was read directly (a link followed from another document)."""
    normalized = normalize_url(page.url)
    if not normalized:
        return None
    canonical, key = normalized
    existing = session.execute(select(Item).where(Item.url_key == key)).scalars().first()
    if existing is not None:
        return existing
    title = page.title or host_of(canonical) or canonical
    item = Item(
        url=canonical,
        url_key=key,
        title=title,
        title_key=title_key(title),
        source_name=host_of(canonical),
        publisher=item_publisher(canonical, page.extra),
        source_type="web",
        published_at=page.published_at,
        author=page.author,
        snippet=(page.text or "")[:1200],
        provider="read",
        first_run_id=run_id,
        first_query=query,
    )
    session.add(item)
    session.flush()
    return item

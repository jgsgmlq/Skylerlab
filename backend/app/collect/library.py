"""The library's queries: filtering and searching the items, what relates to what, and the taxonomy they hang
under. It reads collect's tables only, so it is collect's; the name ``services/knowledge.py`` was older than
the domains (知识库条目 were "knowledge base items"). The knowledge domain calls ``match_parts`` and
``contains_any`` for its own full-text matching."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import String, cast, exists, func, or_, select
from sqlalchemy.orm import Session

from app.base.search.base import relevance_terms
from app.base.utils import host_of, similarity, utcnow
from app.models import AgentQuestion, Feed, Item, ItemAnalysis, ItemRelation, KbCase, KbPoint, Topic, item_topics

_CJK_RUN = re.compile(r"[\u4e00-\u9fff]{2,}")
_RELATION_LABEL = {"ai": "AI 判断相关", "user": "手动关联"}


@dataclass
class ItemFilter:
    q: str = ""
    topic_ids: list[str] = field(default_factory=list)
    include_descendants: bool = True
    source_types: list[str] = field(default_factory=list)
    kinds: list[str] = field(default_factory=list)
    publishers: list[str] = field(default_factory=list)  # publisher keys, or "*" for any followed company
    statuses: list[str] = field(default_factory=list)
    starred: bool = False
    has_note: bool = False
    unread: bool = False
    unopened: bool = False  # never opened by the reader
    opened: bool = False  # opened at least once
    focuses: list[str] = field(default_factory=list)  # build | eval | background
    has_content: bool = False  # the page was read in full (有全文)
    on_tree: bool = False  # gave a card a statement, or is the article a case was recorded from (上了知识树)
    first_hand: bool | None = None
    ids: list[str] = field(default_factory=list)
    pending_analysis: bool = False
    is_demo: bool | None = None
    min_tech: int | None = None
    max_pop: int | None = None
    since: datetime | None = None
    sort: str = "attention"  # attention | newest | created | tech | mentions
    page: int = 1
    page_size: int = 30


def _escape(term: str) -> str:
    return re.sub(r"[%_\\]", "", term)


def _text_match(term: str) -> Any:
    pattern = f"%{_escape(term)}%"

    def like(column: Any) -> Any:
        return column.ilike(pattern)

    analysis_match = exists(select(1).where(ItemAnalysis.item_id == Item.id, like(cast(ItemAnalysis.data, String))))
    topic_match = exists(
        select(1)
        .where(item_topics.c.item_id == Item.id, Topic.id == item_topics.c.topic_id)
        .where(or_(like(Topic.name), like(Topic.name_en)))
    )
    return or_(like(Item.title), like(Item.snippet), like(Item.user_note), analysis_match, topic_match)


def match_parts(term: str) -> list[str]:
    """What a term is matched by in running text: itself, or any of its 2-grams when it is a Chinese run.
    Chinese is not whitespace-delimited, so a run is matched piece by piece."""
    if _CJK_RUN.fullmatch(term) and len(term) > 2:
        return [term[i : i + 2] for i in range(len(term) - 1)]
    return [term]


def contains_any(column: Any, parts: list[str]) -> Any:
    """``column`` holds any of the parts, none of which is read as a wildcard."""
    return or_(*[column.ilike(f"%{_escape(part)}%") for part in parts])


def _term_condition(term: str) -> Any:
    return or_(*[_text_match(part) for part in match_parts(term)])


def query_items(session: Session, f: ItemFilter) -> tuple[list[Item], int]:
    """Items matching the filter plus the total count, for paging."""
    conditions: list[Any] = []
    terms = relevance_terms(f.q)
    if terms:
        conditions += [_term_condition(term) for term in terms]
    if f.topic_ids:
        ids = set(f.topic_ids)
        if f.include_descendants:
            ids |= topic_descendants(session, list(f.topic_ids))
        conditions.append(exists(select(1).where(item_topics.c.item_id == Item.id, item_topics.c.topic_id.in_(ids))))
    if f.source_types:
        conditions.append(Item.source_type.in_(f.source_types))
    if f.kinds:
        conditions.append(Item.kind.in_(f.kinds))
    if "*" in f.publishers:
        conditions.append(Item.publisher != "")
    elif f.publishers:
        conditions.append(Item.publisher.in_(f.publishers))
    if f.unread:
        conditions.append(Item.status.in_(["inbox", "reading"]))
    elif f.statuses:
        conditions.append(Item.status.in_(f.statuses))
    if f.unopened:
        conditions.append(Item.opened_at.is_(None))
    if f.opened:
        conditions.append(Item.opened_at.isnot(None))
    if f.first_hand is not None:
        conditions.append(Item.first_hand.is_(f.first_hand))
    if f.focuses:
        conditions.append(Item.focus.in_(f.focuses))
    if f.has_content:
        conditions.append(Item.content_status == "fulltext")
    if f.on_tree:
        conditions.append(
            or_(
                exists(select(1).where(KbPoint.item_id == Item.id)),
                exists(select(1).where(KbCase.item_id == Item.id, KbCase.status == "active")),
            )
        )
    if f.starred:
        conditions.append(Item.starred.is_(True))
    if f.has_note:
        conditions.append(Item.user_note != "")
    if f.is_demo is not None:
        conditions.append(Item.is_demo.is_(f.is_demo))
    if f.min_tech is not None:
        conditions.append(Item.tech_level >= f.min_tech)
    if f.max_pop is not None:
        conditions.append(Item.pop_level <= f.max_pop)
    if f.since is not None:
        conditions.append(func.coalesce(Item.published_at, Item.created_at) >= f.since)
    if f.ids:
        conditions.append(Item.id.in_(f.ids))
    if f.pending_analysis:
        conditions.append(Item.analysis_status.in_(("pending", "failed")))

    ordering = {
        "attention": (Item.attention_score.desc(), Item.published_at.desc()),
        "newest": (func.coalesce(Item.published_at, Item.created_at).desc(),),
        "created": (Item.created_at.desc(),),
        "tech": (Item.tech_level.desc().nullslast(), Item.attention_score.desc()),
        "mentions": (Item.mention_count.desc(), Item.attention_score.desc()),
    }.get(f.sort, (Item.attention_score.desc(),))
    stmt = select(Item).where(*conditions).order_by(*ordering)
    total = session.execute(select(func.count()).select_from(stmt.order_by(None).subquery())).scalar_one()
    page_size = max(1, min(int(f.page_size), 100))
    page = max(1, int(f.page))
    items = list(session.execute(stmt.offset((page - 1) * page_size).limit(page_size)).scalars())
    return items, int(total)


def quick_search(session: Session, query: str, limit: int = 8) -> list[Item]:
    """Lookup used by the agent's knowledge-base tool: title hits first, then by attention."""
    items, _ = query_items(session, ItemFilter(q=query, page_size=40, sort="attention"))
    if not items and query:
        # Mixed questions often fail on the Chinese part; the Latin keywords alone are a good fallback.
        terms = [term for term in relevance_terms(query) if term.isascii()] or relevance_terms(query)[:1]
        items, _ = query_items(session, ItemFilter(q=" ".join(terms[:3]), page_size=limit))
    terms = [term.lower() for term in relevance_terms(query)]

    def rank(item: Item) -> tuple[int, float]:
        title = item.title.lower()
        return (0 if any(term in title for term in terms) else 1, -item.attention_score)

    return sorted(items, key=rank)[:limit]


def hidden_gems(session: Session, limit: int = 6, *, unopened: bool = False) -> list[Item]:
    """High technical significance with low community attention."""
    items, _ = query_items(
        session,
        ItemFilter(min_tech=4, max_pop=2, unread=True, unopened=unopened, page_size=limit, sort="attention"),
    )
    return items


def related_items(session: Session, item: Item, limit: int = 8) -> list[tuple[Item, str, str, float]]:
    """``(item, reason, kind, score)`` from stored relations, shared topics, title and host similarity."""
    related: dict[str, tuple[Item, str, str, float]] = {}
    relations = session.execute(
        select(ItemRelation).where(or_(ItemRelation.from_item_id == item.id, ItemRelation.to_item_id == item.id))
    ).scalars()
    for relation in relations:
        other_id = relation.to_item_id if relation.from_item_id == item.id else relation.from_item_id
        other = session.get(Item, other_id)
        if other is not None and other.status != "ignored" and other.id != item.id:
            reason = relation.reason or _RELATION_LABEL.get(relation.kind, "相关")
            related[other.id] = (other, reason, relation.kind, float(relation.score or 1.0))

    my_topics = {topic.id for topic in item.topics}
    if my_topics:
        names = {topic.id: topic.name for topic in item.topics}
        candidates = session.execute(
            select(Item)
            .join(item_topics, item_topics.c.item_id == Item.id)
            .where(item_topics.c.topic_id.in_(my_topics), Item.id != item.id, Item.status != "ignored")
            .order_by(Item.attention_score.desc())
            .limit(200)
        ).scalars()
        for candidate in candidates:
            shared = my_topics & {topic.id for topic in candidate.topics}
            if not shared:
                continue
            title_sim = similarity(item.title, candidate.title)
            score = 2.0 * len(shared) + 1.5 * title_sim + (0.5 if host_of(candidate.url) == host_of(item.url) else 0.0)
            if candidate.id in related and related[candidate.id][3] >= score:
                continue
            parts = ["共同标签：" + "、".join(names[tid] for tid in sorted(shared, key=names.get)[:3])]
            if title_sim > 0.5:
                parts.append("标题相近")
            if host_of(candidate.url) == host_of(item.url):
                parts.append("同一站点")
            related[candidate.id] = (candidate, "；".join(parts), "topic_overlap", score)
    return sorted(related.values(), key=lambda row: row[3], reverse=True)[:limit]


# -- taxonomy -------------------------------------------------------------------
def topic_descendants(session: Session, root_ids: list[str]) -> set[str]:
    parents = dict(session.execute(select(Topic.id, Topic.parent_id)).all())
    children: dict[str, list[str]] = {}
    for child, parent in parents.items():
        if parent:
            children.setdefault(parent, []).append(child)
    found: set[str] = set()
    stack = list(root_ids)
    while stack:
        current = stack.pop()
        if current in found:
            continue
        found.add(current)
        stack.extend(children.get(current, []))
    return found - set(root_ids)


def topic_counts(session: Session, days: int = 7) -> dict[str, dict[str, int]]:
    since = utcnow() - timedelta(days=days)
    total = dict(session.execute(select(item_topics.c.topic_id, func.count()).group_by(item_topics.c.topic_id)).all())
    recent = dict(
        session.execute(
            select(item_topics.c.topic_id, func.count())
            .join(Item, Item.id == item_topics.c.item_id)
            .where(func.coalesce(Item.published_at, Item.created_at) >= since)
            .group_by(item_topics.c.topic_id)
        ).all()
    )
    return {
        topic_id: {"total": int(count), "recent": int(recent.get(topic_id, 0))} for topic_id, count in total.items()
    }


def _labels(topic: Topic) -> list[str]:
    return [label.lower() for label in [topic.name, topic.name_en, *(topic.aliases or [])] if label and label.strip()]


def match_topic(session: Session, name: str) -> Topic | None:
    """Find a topic by name, English name or alias; then by containment, preferring active
    topics and the longest label. Proposed topics match too, so the AI does not recreate them."""
    wanted = (name or "").strip().lower()
    if not wanted:
        return None
    topics = list(session.execute(select(Topic).where(Topic.status != "archived")).scalars())
    for topic in topics:
        if wanted in _labels(topic):
            return topic
    best: tuple[tuple[int, int], Topic] | None = None
    for topic in topics:
        for label in _labels(topic):
            if len(label) >= (2 if _CJK_RUN.search(label) else 3) and (label in wanted or wanted in label):
                rank = (0 if topic.status == "active" else 1, -len(label))
                if best is None or rank < best[0]:
                    best = (rank, topic)
    return best[1] if best else None


def merge_topics(session: Session, source_id: str, target_id: str) -> None:
    if source_id == target_id or session.get(Topic, target_id) is None:
        raise LookupError("合并目标不存在")
    source = session.get(Topic, source_id)
    if source is None:
        raise LookupError("要合并的分类不存在")
    for link in session.execute(select(item_topics).where(item_topics.c.topic_id == source_id)).all():
        session.execute(
            item_topics.delete().where(item_topics.c.item_id == link.item_id, item_topics.c.topic_id == target_id)
        )
        session.execute(
            item_topics.update()
            .where(item_topics.c.item_id == link.item_id)
            .where(item_topics.c.topic_id == source_id)
            .values(topic_id=target_id)
        )
    for child in session.execute(select(Topic).where(Topic.parent_id == source_id)).scalars():
        child.parent_id = source.parent_id if source.parent_id != source.id else None
    for question in session.execute(select(AgentQuestion).where(AgentQuestion.topic_id == source_id)).scalars():
        question.topic_id = target_id
    for feed in session.execute(select(Feed).where(Feed.topic_id == source_id)).scalars():
        feed.topic_id = target_id
    session.delete(source)
    session.flush()

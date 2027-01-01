"""Dashboard assembly: what is worth attention right now, ordered by a transparent score rather
than by time alone. Popularity and technical significance stay separate; the score only mixes
them for display, with weights the user can change."""

from __future__ import annotations

from datetime import datetime, timedelta
from functools import partial
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.base.preferences import get_preferences
from app.base.utils import iso, utcnow
from app.models import AgentQuestion, HomeVisit, Item, Lead, Run, Topic
from app.serializers import item_card, lead_dict, question_dict, run_brief, topic_dict
from app.services.knowledge import hidden_gems, query_items, topic_counts
from app.services.radar import last_completed_scan

_OPEN_STATUSES = ["inbox", "reading", "read"]
VISIT_GAP = timedelta(minutes=30)  # a pause this long between two openings ends a visit


def note_home_visit(session: Session, now: datetime) -> datetime | None:
    """Record that the home page was opened. Returns when the visit before this one started, or ``None``
    on the first visit."""
    row = session.get(HomeVisit, 1)
    if row is None:
        session.add(HomeVisit(id=1, started_at=now, seen_at=now))
        session.flush()
        return None
    previous = row.previous_at
    if now - row.seen_at > VISIT_GAP:
        row.previous_at = row.started_at
        row.started_at = now
        previous = row.previous_at
    row.seen_at = now
    session.flush()
    return previous


def _since(session: Session, previous: datetime) -> dict[str, Any]:
    """What arrived since the visit before this one: items collected, briefs and reports finished."""

    def count(model: Any, *conditions: Any) -> int:
        return int(session.execute(select(func.count()).select_from(model).where(*conditions)).scalar_one())

    return {
        "at": iso(previous),
        "new_items": count(Item, Item.created_at >= previous),
        "briefs": count(Run, Run.type == "radar", Run.status == "completed", Run.finished_at >= previous),
        "reports": count(Run, Run.type == "research", Run.status == "completed", Run.finished_at >= previous),
    }


def build_dashboard(session: Session, days: int = 7, *, focus_size: int = 12, unopened: bool = False) -> dict[str, Any]:
    prefs = get_preferences(session)
    now = utcnow()
    since = now - timedelta(days=max(1, min(days, 90)))
    previous_visit = note_home_visit(session, now)
    topics = {topic.name: topic for topic in session.execute(select(Topic).where(Topic.status == "active")).scalars()}

    # The lists of what to read next. Asked for what was not seen yet, they leave out every item the reader
    # opened; the reading list further down keeps those.
    pick = partial(_f, unopened=unopened)

    # 1. The focus feed. When the user narrowed a focus, a fixed share of slots is reserved for
    #    everything outside it, so the feed cannot close in on itself.
    focus_ids = [tid for tid in prefs["focus_topic_ids"] if tid]
    outside_share = round(focus_size * prefs["exploration_ratio"]) if focus_ids else 0
    focus_items, explore_items = [], []
    if focus_ids:
        focus_items, _ = query_items(
            session, pick(topic_ids=focus_ids, include_descendants=True, since=since, page_size=focus_size * 3)
        )
        candidates, _ = query_items(session, pick(since=since, page_size=80))
        focus_set = set(focus_ids)
        explore_items = [
            item
            for item in candidates
            if item.id not in {i.id for i in focus_items} and not _in_topics(item, focus_set)
        ]
    else:
        focus_items, _ = query_items(session, pick(since=since, page_size=focus_size))
    focus = [(item, "focus") for item in focus_items[: focus_size - outside_share]] + [
        (item, "explore") for item in explore_items[:outside_share]
    ]
    focus.sort(key=lambda row: row[0].attention_score, reverse=True)

    def section(name: str, n: int = 5, **filters: Any) -> list[dict[str, Any]]:
        topic = topics.get(name)
        if topic is None:
            return []
        items, _ = query_items(session, pick(topic_ids=[topic.id], page_size=n, **filters))
        return [item_card(item) for item in items]

    def by_type(types: list[str], n: int = 5) -> list[dict[str, Any]]:
        items, _ = query_items(session, pick(source_types=types, page_size=n))
        return [item_card(item) for item in items]

    leads = list(
        session.execute(select(Lead).where(Lead.status == "new").order_by(Lead.created_at.desc()).limit(6)).scalars()
    )
    proposed = list(
        session.execute(
            select(AgentQuestion)
            .where(AgentQuestion.status == "proposed")
            .order_by(AgentQuestion.created_at.desc())
            .limit(6)
        ).scalars()
    )
    reports = list(
        session.execute(
            select(Run)
            .where(Run.type == "research", Run.status == "completed")
            .order_by(Run.finished_at.desc())
            .limit(4)
        ).scalars()
    )
    starred, _ = query_items(session, _f(starred=True, statuses=_OPEN_STATUSES, page_size=6))
    queued, _ = query_items(session, _f(statuses=["reading"], page_size=8))  # put aside to read, not merely unseen
    reading = list({item.id: item for item in starred + queued}.values())
    reading.sort(key=lambda item: (item.starred, item.attention_score), reverse=True)

    counts = topic_counts(session, days)
    last_scan = last_completed_scan(session)
    return {
        "generated_at": utcnow().isoformat() + "Z",
        "range_days": days,
        "weights": prefs["weights"],
        "has_focus": bool(focus_ids),
        "unopened": unopened,
        "unopened_total": query_items(session, _f(unopened=True, page_size=1))[1],
        "focus": [{**item_card(item), "feed": tag} for item, tag in focus],
        "sections": {
            "models": section("基础模型"),
            "coding": section("AI Coding"),
            "agents": section("Agent 深度研究"),
            "papers": by_type(["paper"]),
            "repos": by_type(["repo"]),
        },
        "hidden_gems": [item_card(item) for item in hidden_gems(session, 6, unopened=unopened)],
        "leads": [lead_dict(lead) for lead in leads],
        "proposed_questions": [question_dict(question) for question in proposed],
        "reports": [run_brief(run) for run in reports],
        "reading_list": [item_card(item) for item in reading[:6]],
        "topics": [
            topic_dict(topic, counts)
            for topic in topics.values()
            if topic.parent_id is not None and counts.get(topic.id, {}).get("recent", 0) > 0
        ],
        "last_scan": run_brief(last_scan) if last_scan is not None else None,
        "since": _since(session, previous_visit) if previous_visit is not None else None,
    }


def _f(**kwargs: Any):
    from app.services.knowledge import ItemFilter

    defaults = {"statuses": _OPEN_STATUSES, "sort": "attention"}
    defaults.update(kwargs)
    return ItemFilter(**defaults)


def _in_topics(item: Item, topic_ids: set[str]) -> bool:
    return any(topic.id in topic_ids for topic in item.topics)

"""过时 and the signal: what stays on the tree.

``mark_stale`` asks the model, right after an extraction, which points the new article makes 过时
(``STALE_SYSTEM``). ``settle_signal`` decides from the reviews of the machine's points whether a card is taken
off the tree for lack of a source, and puts it back when a source is let in."""

from __future__ import annotations

import contextvars
import logging
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from typing import Any

from sqlalchemy import and_, func, or_, select
from sqlalchemy.orm import Session

from app.base.llm import LLMError, thinking_option
from app.base.utils import iso, squash_ws, truncate, utcnow
from app.collect.publishers import publisher_name
from app.knowledge import signal
from app.knowledge.nodes import EMPTY, protected
from app.knowledge.prompts import STALE_SYSTEM
from app.models import (
    Item,
    KbCase,
    KbDoc,
    KbDocPlace,
    KbNode,
    KbPoint,
    kb_node_items,
)

logger = logging.getLogger(__name__)


STALE_CANDIDATES = 40  # older statements an article is compared with, on the cards it is linked to


STALE_FRESH = 30  # of the article's own statements


@dataclass
class StaleOutcome:
    asked: int = 0
    marked: int = 0
    failed: int = 0


def stale_candidates(session: Session, item: Item) -> list[KbPoint]:
    """The statements an article may show to be 过时: those on the active cards it is linked to, from other
    articles or from none and published no later than it, not marked and never kept by the reader. Oldest first,
    at most ``STALE_CANDIDATES``."""
    cards = (
        session.execute(
            select(KbNode.id)
            .join(kb_node_items, kb_node_items.c.node_id == KbNode.id)
            .where(kb_node_items.c.item_id == item.id, KbNode.kind == "card", KbNode.status == "active")
        )
        .scalars()
        .all()
    )
    if not cards:
        return []
    # When a statement of no article was written: the earliest 成稿 that says it (ADR 0010)
    doc_dated = (
        select(func.min(func.coalesce(KbDoc.dated_at, KbDoc.imported_at)))
        .join(KbDocPlace, KbDocPlace.doc_id == KbDoc.id)
        .where(KbDocPlace.point_id == KbPoint.id)
        .correlate(KbPoint)
        .scalar_subquery()
    )
    when = func.coalesce(item.published_at, item.created_at)
    return list(
        session.execute(
            select(KbPoint)
            .outerjoin(Item, Item.id == KbPoint.item_id)
            .where(
                KbPoint.node_id.in_(cards),
                or_(KbPoint.item_id.is_(None), KbPoint.item_id != item.id),
                # only what was published no later than the article can be 过时 by its word
                or_(
                    and_(Item.id.is_(None), or_(doc_dated.is_(None), doc_dated <= when)),
                    func.coalesce(Item.published_at, Item.created_at) <= when,
                ),
                KbPoint.stale_by.is_(None),
                KbPoint.stale_kept.is_(False),
            )
            .order_by(KbPoint.created_at)
            .limit(STALE_CANDIDATES)
        ).scalars()
    )


def _stale_prompt(item: Item, fresh: list[KbPoint], held: list[KbPoint]) -> str:
    source = publisher_name(item.publisher) or item.source_name
    return (
        f"新文章《{truncate(item.title, 90)}》（{source}，{(iso(item.published_at) or '')[:10] or '日期不详'}）"
        "刚贡献的知识点：\n"
        + "\n".join(f"- {truncate(point.text, 120)}" for point in fresh)
        + "\n\n已有的知识点（id：陈述）：\n"
        + "\n".join(f"- {point.id}：{truncate(point.text, 120)}" for point in held)
    )


def mark_stale(
    services: Any,
    session: Session,
    items: list[Item],
    *,
    emit: Callable[..., None] | None = None,
    run_id: str | None = None,
) -> StaleOutcome:
    """Say of each article whether it shows statements already on its cards to be 过时, and mark those.

    One request per article that has statements of its own and something on its cards to compare them with.
    A mark carries the article, the passage it says so in and why (ADR 0008). What is marked already, and what
    the reader once kept, is not asked about. The statements themselves are never changed."""
    outcome = StaleOutcome()
    if services.is_demo:
        return outcome
    todo: list[tuple[Item, list[KbPoint], list[KbPoint]]] = []
    for item in items:
        fresh = list(
            session.execute(
                select(KbPoint)
                .where(KbPoint.item_id == item.id, KbPoint.node_id.isnot(None))
                .order_by(KbPoint.created_at)
                .limit(STALE_FRESH)
            ).scalars()
        )
        held = stale_candidates(session, item)
        if fresh and held:
            todo.append((item, fresh, held))
    if not todo:
        return outcome
    if emit:
        emit("status", f"核对 {len(todo)} 篇新文章是否让树上的知识点过时")
    prompts = [_stale_prompt(*row) for row in todo]
    session.commit()  # nothing is written while the model reads

    def ask(prompt: str) -> Any:
        return services.analysis_llm.complete_json(
            STALE_SYSTEM, prompt, temperature=0.1, extra_body=thinking_option(services.settings.provider_key, False)
        )

    workers = max(1, min(services.settings.analysis_workers, len(todo), 4))
    with (
        services.usage.scope("analysis", run_id),
        ThreadPoolExecutor(max_workers=workers, thread_name_prefix="hub-stale") as pool,
    ):
        queued = [
            (row, pool.submit(contextvars.copy_context().run, ask, prompt))
            for row, prompt in zip(todo, prompts, strict=True)
        ]
        for (item, _fresh, held), future in queued:
            try:
                data = future.result()
            except LLMError as exc:
                logger.warning("the 过时 check of %s failed: %s", item.id, exc)
                outcome.failed += 1
                continue
            rows = data.get("stale") if isinstance(data, dict) else data
            said = {str(row.get("id")): row for row in (rows or []) if isinstance(row, dict)}
            for point in held:
                row = said.get(point.id)
                # only what was asked about, and only what nobody marked or kept in the meantime
                if row is None or point.stale_by or point.stale_kept:
                    continue
                point.stale_by = item.id
                point.stale_quote = truncate(squash_ws(str(row.get("quote") or "")), 300)
                point.stale_why = truncate(squash_ws(str(row.get("why") or "")), 200)
                point.stale_at = utcnow()
                outcome.marked += 1
            session.commit()
            outcome.asked += 1
    if emit and outcome.marked:
        emit("status", f"{outcome.marked} 条知识点被新文章标为过时")
    return outcome


SIGNAL_REVIEW = "来源的 star 或引用没到门槛"


STALE_REVIEW = "出处超过了半年"


MACHINE_REVIEWS = (SIGNAL_REVIEW, STALE_REVIEW)  # what the machine writes on a case it turns down


READER_KEPT = "读者确认保留"


MACHINE = ("signal", "stale")  # why the machine took a card off the tree; both are undone when a source is let in


def _leaves(items: list[Item]) -> str:
    """Why nothing among a card's sources holds it up any more: ``signal`` when the signal refused them all,
    ``stale`` when those it took are all older than half a year. Empty while one still does."""
    passing = [item for item in items if signal.passes(item)]
    if not passing:
        return "signal"
    return "" if any(signal.fresh(item) is not False for item in passing) else "stale"


def settle_signal(session: Session) -> dict[str, int]:
    """Take off the tree what no source that passes and is recent holds up any more, and bring back what one
    does again.

    Nothing is asked from anyone: the verdict is read off each item, so it changes at once when the thresholds
    do, and a source grows stale on the day it passes half a year. A card goes when the signal refused every
    article it rests on, or when those it took are all too old, unless the reader made, placed or starred it.
    What hangs under a card that goes goes with it, unless an article of its own holds it up; and a card that
    holds a card which is on the tree and stays, stays. A card with nothing linked, nothing said on it and no
    card of the tree under it is taken off as ``empty``, and comes back when an article names it again. A case
    whose article was refused or grew stale is marked as no case, with the reason, and comes back when the
    article is let in again. A card that mixes refused and admitted sources stays whole."""
    counts = {"cards": 0, "cases": 0, "back": 0}
    cards = list(session.execute(select(KbNode).where(KbNode.kind == "card")).scalars())
    by_id = {node.id: node for node in cards}
    linked: dict[str, list[Item]] = {}
    for node_id, item in session.execute(
        select(kb_node_items.c.node_id, Item).join(Item, Item.id == kb_node_items.c.item_id)
    ):
        linked.setdefault(node_id, []).append(item)
    kids: dict[str, list[KbNode]] = {}
    for node in cards:
        if node.parent_id in by_id:
            kids.setdefault(node.parent_id, []).append(node)
    said_on = dict(session.execute(select(KbPoint.node_id, func.count()).group_by(KbPoint.node_id)).all())
    # A 成稿 says something on these cards: it holds them up whatever became of their articles (ADR 0010).
    doc_held = set(
        session.execute(
            select(KbPoint.node_id)
            .join(KbDocPlace, KbDocPlace.point_id == KbPoint.id)
            .where(KbPoint.node_id.isnot(None))
        ).scalars()
    )

    def gone(node: KbNode, seen: set[str]) -> str:
        """Why the node has to go by its own sources; by what it hangs under when it has none of its own."""
        if protected(node) or node.id in doc_held:
            return ""
        items = linked.get(node.id) or []
        if items:
            return _leaves(items)
        parent = by_id.get(node.parent_id or "")
        if parent is not None and parent.id not in seen:
            why = gone(parent, seen | {node.id})
            if why:
                return why
        # The parent stays, or the card hangs under a branch: with nothing linked, nothing said on it and no
        # card of the tree under it, it is empty (an article asked again named it no more, or nothing came to it).
        if not said_on.get(node.id) and not any(kid.status == "active" for kid in kids.get(node.id, [])):
            return EMPTY
        return ""

    def depth(node: KbNode) -> int:
        count, current = 0, by_id.get(node.parent_id or "")
        while current is not None:
            count, current = count + 1, by_id.get(current.parent_id or "")
        return count

    verdict = {node.id: gone(node, {node.id}) for node in cards}
    for node in sorted(cards, key=depth, reverse=True):  # deepest first, so what holds a staying card is lifted last
        held_up = any(kid.status == "active" and not verdict[kid.id] for kid in kids.get(node.id, []))
        if verdict[node.id] and held_up:
            verdict[node.id] = ""
    # decided for all before anything is written: a card under a card that comes back is judged by where it
    # hangs afterwards
    status = {node.id: node.status for node in cards}
    retired = {node.id: node.retired_by for node in cards}
    for node in sorted(cards, key=depth):
        why = verdict[node.id]
        # ``empty`` takes a card off the tree and does not re-mark one that is already off for another reason
        if why and (why != EMPTY or status[node.id] == "active"):
            counts["cards"] += status[node.id] == "active"
            status[node.id], retired[node.id] = "archived", why
        elif status[node.id] == "archived" and retired[node.id] in MACHINE:
            parent = by_id.get(node.parent_id or "")
            if parent is None or status[parent.id] == "active":
                status[node.id], retired[node.id] = "active", ""
                counts["back"] += 1
    for node in cards:
        node.status, node.retired_by = status[node.id], retired[node.id]
    for case in session.execute(select(KbCase).where(KbCase.item_id.is_not(None))).scalars():
        item = session.get(Item, case.item_id) if case.item_id else None
        if item is None or case.starred or case.review.startswith(READER_KEPT):
            continue
        why = _leaves([item])
        marked = case.review.startswith(MACHINE_REVIEWS)
        if not why:
            if marked:
                case.status, case.review, case.reviewed_at = "active", "", None
                counts["back"] += 1
            continue
        if case.status == "active":
            if why == "stale":
                case.review = STALE_REVIEW
            else:
                reason = str(((item.extra or {}).get("signal") or {}).get("why") or "")
                case.review = f"{SIGNAL_REVIEW}（{reason}）" if reason else SIGNAL_REVIEW
            case.status = "rejected"
            case.reviewed_at = utcnow()
            counts["cases"] += 1
    session.flush()
    return counts

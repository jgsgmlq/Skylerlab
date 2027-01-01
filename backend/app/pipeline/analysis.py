"""The chain that turns what a run collected into knowledge: judge, let through the signal gate, analyse, read
the pages worth reading, take their points onto the cards, tidy the tree. Each step belongs to a domain; the
order of the steps is nobody's domain, so it lives here (ADR 0014; `docs/目标结构.md` §3). A scan's second half
(``pipeline/scan``), a research run (``pipeline/research``) and ``kbcli`` all call it."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.base.preferences import get_preferences
from app.collect import judge
from app.collect.analysis import AnalysisOutcome, analyze_items
from app.collect.ingest import PRIMARY_RANK
from app.knowledge import extract, signal, tidy
from app.models import Item


def analyze_collected(
    services: Any,
    session: Session,
    item_ids: list[str],
    *,
    emit: Callable[..., None] | None = None,
    prioritize: list[str] | None = None,
    run_id: str | None = None,
) -> AnalysisOutcome:
    """Analyze what a run collected. Rule-based analysis is free, so demo mode covers everything;
    model analysis is capped per run, most first-hand and most cited items first.

    Everything collected is judged first (collect/judge.py): an item about neither 搭建 nor 测评 stays with its
    title and snippet. A paper or repository the signal keeps out stays there too (knowledge/signal.py), and
    takes no slot. What was analysed and is first-hand has its page read when it holds nothing but a snippet,
    then yields its points to the cards, and one round of tidying follows on the tree (``tidy.tidy``)."""

    items = list(session.execute(select(Item).where(Item.id.in_(item_ids))).scalars())
    judge.judge_items(services, session, items, emit=emit, run_id=run_id)
    pending = [item for item in items if item.analysis_status != "done" and item.focus in judge.FOCUS]
    outcome = AnalysisOutcome()
    left, limit, refused = 0, 0, 0
    if not services.is_demo:
        prefs = get_preferences(session)
        # The gate: too few citations or stars, and no wanted team behind it, and the source waits in the library
        # until its number rises.
        let_in = signal.check(services, session, pending, prefs, emit=emit)
        refused = outcome.refused = len(pending) - len(let_in)
        pending = let_in
    if pending:
        if not services.is_demo:
            limit = prefs["max_items_per_scan"]
            rank = {item_id: index for index, item_id in enumerate(prioritize or [])}
            pending.sort(
                key=lambda item: (
                    rank.get(item.id, len(rank)),
                    0 if item.first_hand else 1,
                    PRIMARY_RANK.get(item.source_type, 9),
                    -min(item.mention_count or 1, 5),
                )
            )
            left = max(0, len(pending) - limit)
            pending = pending[:limit]
        if emit:
            others = len(items) - len(pending) - left - refused
            emit(
                "status",
                f"开始分析 {len(pending)} 条（本次共收录 {len(items)} 条）"
                + (f"，{others} 条是背景或已经分析过，不再分析" if others > 0 else "")
                + (f"，{refused} 条的 star 或引用没到门槛，留在资料库里不分析" if refused else ""),
            )
        outcome = analyze_items(services, session, pending, emit=emit, run_id=run_id)
        outcome.refused = refused
        if left > 0 and emit:
            emit("status", f"{left} 条未分析（单次上限 {limit} 条），可在知识库中按需分析")
    if not services.is_demo:
        if pending:
            articles = [item for item in pending if item.analysis_status == "done"]
            # The page is read before the tree asks, so what it takes comes from the article and not its snippet.
            outcome.text = extract.fetch_text(services, session, extract.to_extract(session, articles), emit=emit)
            taken = extract.extract_items(services, session, articles, emit=emit, run_id=run_id)
            outcome.knowledge = {**taken.summary(), "failed": len(taken.failed)}
            if taken.stale:
                outcome.knowledge["stale"] = taken.stale
        outcome.tidy = tidy.tidy(services, session, emit=emit, run_id=run_id)
    return outcome

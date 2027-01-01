"""A scan from beginning to end: the run's status, the issue before, the first half in ``collect.radar``, then the
second half that crosses domains: the agent's proposals (a tracked question for research, a lead for research, a
category for collect), the analysis chain (``pipeline/analysis``), the daily brief (``pipeline/brief``) and, for a
dig of a 课题, its 研究现状 written again by the research domain. The order is nobody's domain, so it lives here
(ADR 0014; `docs/目标结构.md` §3). The scheduler, the routes and the registration for a retry start a scan here."""

from __future__ import annotations

import logging
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.base.agent import Cancelled, SourceRegistry, ToolContext, validate_citations
from app.base.events import Emitter, log_activity
from app.base.llm import LLMError
from app.base.utils import iso, squash_ws, utcnow
from app.collect import radar
from app.collect.library import match_topic
from app.models import AgentQuestion, Item, Run, RunEvent, Topic
from app.pipeline import analysis, brief
from app.services import research, synthesis

logger = logging.getLogger(__name__)


_PROPOSAL_LABEL = {"question": "追踪问题", "extension": "延伸方向", "topic": "新增分类"}


def start_scan(services: Any, run: Run) -> None:
    services.jobs.submit(run.id, lambda cancel: execute_scan(services, run.id, cancel))


def execute_scan(services: Any, run_id: str, cancel: Any) -> None:
    session = services.db.session()
    try:
        run = session.get(Run, run_id)
        if run is None:
            return
        if run.status == "cancelled" or (cancel is not None and cancel.is_set()):
            _mark(services, session, run_id, "cancelled", "已取消")
            return
        run.status, run.started_at = "running", utcnow()
        session.commit()
        emit = Emitter(session, run_id)
        mode = "demo" if services.is_demo else "live"
        emit(
            "status",
            f"开始扫描：{run.question}",
            {"mode": mode, "scope": run.scope, "time_range": run.time_range, "depth": run.depth},
        )
        ctx, registry, tools = radar.prepare(services, session, run, emit)
        # The scan carries on from the last issue of the same question: its sources come back marked, and its
        # opening and cited items go into the task description. The daily scan does not: it collects, the tree
        # takes what is first-hand, and its brief is written afterwards from what the tree says changed.
        previous = radar.previous_issue(session, run)
        daily = run.scope == "industry"
        memory, reported = (
            ("", set())
            if daily
            else radar.previous_issue_block(session, previous, synthesis.context_lines(session, run.topic_id))
        )
        raw = radar.search(
            services, session, run, cancel, emit, ctx, registry, tools, memory=memory, reported=reported
        )
        _finish(services, session, run, ctx, registry, raw, emit, mode, previous)
    except Cancelled:
        _mark(services, session, run_id, "cancelled", "用户取消了扫描")
    except Exception as exc:
        logger.exception("scan %s failed", run_id)
        session.rollback()
        message = str(exc) if isinstance(exc, LLMError) else f"扫描失败（{exc.__class__.__name__}）"
        _mark(services, session, run_id, "failed", message)
    finally:
        session.close()


def _mark(services: Any, session: Session, run_id: str, status: str, message: str) -> None:
    run = session.get(Run, run_id)
    if run is None:
        return
    services.usage.settle(run)
    run.status, run.error, run.finished_at = status, "" if status == "cancelled" else message, utcnow()
    last = session.execute(
        select(func.coalesce(func.max(RunEvent.seq), 0)).where(RunEvent.run_id == run_id)
    ).scalar_one()
    session.add(
        RunEvent(run_id=run_id, seq=last + 1, kind="error" if status == "failed" else "status", message=message)
    )
    session.commit()


def _apply_proposals(session: Session, run: Run, proposals: list[dict[str, Any]]) -> list[dict[str, Any]]:
    applied = []
    for proposal in proposals:
        kind = str(proposal.get("type") or "").lower()
        title = squash_ws(str(proposal.get("title") or proposal.get("question") or ""))[:500]
        reason = squash_ws(str(proposal.get("reason") or ""))[:1000]
        if not title:
            continue
        record: dict[str, Any] = {"type": kind, "title": title, "reason": reason, "created": True}
        if kind == "question":
            existing = (
                session.execute(select(AgentQuestion).where(func.lower(AgentQuestion.question) == title.lower()))
                .scalars()
                .first()
            )
            if existing is None:
                topic = match_topic(session, title)
                row = AgentQuestion(
                    question=title,
                    rationale=reason,
                    origin="ai",
                    status="proposed",
                    topic_id=topic.id if topic else None,
                )
                session.add(row)
                session.flush()
                record["id"] = row.id
            else:
                record["created"], record["id"] = False, existing.id
        elif kind in ("extension", "lead"):
            # a lead is the research domain's to write (ADR 0014): the scan asks, it does not add the row itself
            row, created = research.add_lead(session, title, reason, run.id)
            if created:
                record["id"] = row.id
            else:
                record.update(created=False, id=row.id, type="extension")
        elif kind == "topic":
            if match_topic(session, title) is None:
                session.add(
                    Topic(
                        name=title,
                        name_en=title if title.isascii() else "",
                        origin="ai",
                        status="proposed",
                        description=reason or "由 AI 提议新增，待确认",
                    )
                )
                session.flush()
            else:
                record["created"] = False
        else:
            continue
        applied.append(record)
    session.flush()
    return applied


def _finish(
    services: Any,
    session: Session,
    run: Run,
    ctx: ToolContext,
    registry: SourceRegistry,
    raw: dict[str, Any],
    emit: Any,
    mode: str,
    previous: Run | None = None,
) -> None:
    applied = _apply_proposals(session, run, raw["proposals"])
    for proposal in applied:
        label = _PROPOSAL_LABEL.get(proposal["type"], "建议")
        state = "已存在，未重复创建" if not proposal["created"] else "已记录，等待你决定"
        emit(
            "proposal",
            f"AI 提出{label}：{proposal['title']}（{state}）",
            {"type": proposal["type"], "title": proposal["title"], "reason": proposal["reason"]},
        )
    highlights = []
    for row in raw["highlights"]:
        item = session.get(Item, str(row.get("item_id") or ""))
        if item is not None:
            highlights.append({"item_id": item.id, "why": squash_ws(str(row.get("why") or ""))[:300]})
    # What the brief cited, and how much of it the issue before had already cited. The daily scan's agent
    # writes no digest: its citations are counted once its brief is written, below.
    daily = run.scope == "industry"
    digest, valid, unknown = ("", [], []) if daily else validate_citations(raw["digest"], registry)
    if unknown:
        emit("warn", f"简报中有 {len(unknown)} 处引用编号对不上检索记录，已标注为「未核实」", {"unknown": unknown})
    cited: list[str] = []
    for number in valid:
        ref = registry.get(number)
        if ref is not None:
            cited.append(ref.item_id)
    before = set(radar.cited_items(previous.result or {})) if previous is not None else set()
    again = sum(1 for item_id in cited if item_id in before)

    item_ids = list(dict.fromkeys(ref.item_id for ref in registry.refs))
    outcome = analysis.analyze_collected(
        services,
        session,
        item_ids,
        emit=emit,
        prioritize=[*cited, *(row["item_id"] for row in highlights)],
        run_id=run.id,
    )
    result: dict[str, Any] = {}
    if daily:
        # The brief is written from the tree, over everything that changed since the issue before.
        since = previous.finished_at if previous is not None else utcnow() - brief.FIRST_ISSUE
        collected = [item for item in (session.get(Item, item_id) for item_id in item_ids) if item is not None]
        written = brief.write(services, session, run, registry, since, collected, emit=emit)
        digest, cited, unknown = brief.preview(written), written["cited"], written["unknown_citations"]
        if mode == "demo":
            digest = "（演示模式：简报由程序按规则列出，没有结论。）\n" + digest
        result["brief"] = written
        delta = {"new": len(written["lines"]), "again": 0, "background": written["counts"]["background"]}
    else:
        delta = {"new": len(cited) - again, "again": again}

    run.result = {
        **result,
        "digest": digest,
        "highlights": highlights,
        "proposals": applied,
        "gaps": raw.get("gaps") or "",
        "sources": registry.to_list(),
        "mode": mode,
        "unknown_citations": unknown,
        "cited": cited,
        "previous": {"run_id": previous.id, "finished_at": iso(previous.finished_at)} if previous else None,
        "delta": delta,
    }
    run.stats = {
        **ctx.stats(),
        **(raw.get("stats") or {}),
        "items": len(item_ids),
        "analyzed": len(outcome.done),
        "analysis_failed": len(outcome.failed),
        **({"knowledge": outcome.knowledge} if outcome.knowledge else {}),
        **({"tidy": outcome.tidy} if outcome.tidy else {}),
        **({"text": outcome.text} if outcome.text else {}),
    }
    services.usage.settle(run)
    run.status, run.finished_at = "completed", utcnow()
    if run.question_id:
        tracked = session.get(AgentQuestion, run.question_id)
        if tracked is not None:
            tracked.last_run_id, tracked.last_checked_at = run.id, run.finished_at
    log_activity(
        session,
        "radar",
        f"完成扫描：{run.question}",
        {"run_id": run.id, "items": len(item_ids), "analyzed": len(outcome.done)},
    )
    emit(
        "done",
        f"扫描完成：收录 {len(item_ids)} 条，分析 {len(outcome.done)} 条"
        + (f"；{brief.preview(written)}" if daily else ""),
    )
    session.commit()
    if run.topic_id:
        # a dig of a 课题: its 研究现状 is rewritten from what this issue brought
        synthesis.after_run(services, session, run, "dig")

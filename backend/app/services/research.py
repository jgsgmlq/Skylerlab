"""Deep Research: a question in, a cited report out.

The model plans the investigation. This module supplies context (what the knowledge base already
holds), enforces the step and time budgets, checks every citation against what was really
retrieved and writes the report to disk.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.base.agent import (
    AgentRunner,
    Cancelled,
    SourceRef,
    SourceRegistry,
    ToolContext,
    build_tools,
    sources_section,
    unregistered_urls,
    validate_citations,
)
from app.base.events import Emitter, log_activity
from app.base.llm import LLMError
from app.base.preferences import get_preferences
from app.base.search import KINDS
from app.base.utils import squash_ws, truncate, utcnow
from app.collect.analysis import analyze_collected
from app.collect.prompts import describe_sources
from app.models import Lead, ResearchTopic, Run, RunEvent
from app.prompts import RESEARCH_SYSTEM
from app.services import synthesis
from app.services.knowledge import quick_search

logger = logging.getLogger(__name__)

DEPTH: dict[str, dict[str, Any]] = {
    "quick": {"max_steps": 6, "time_budget": 900},
    "standard": {"max_steps": 14, "time_budget": 2400},
    "deep": {"max_steps": 26, "time_budget": 4800},
}
_DEMO_KINDS = ("papers", "code", "community", "models")


def create_research(
    session: Session, *, question: str, depth: str = "standard", hints: str = "", topic_id: str | None = None
) -> Run:
    question = squash_ws(question)
    if len(question) < 4:
        raise ValueError("请描述要研究的问题")
    run = Run(
        type="research",
        scope="",
        question=question[:1000],
        topic_id=topic_id,
        status="queued",
        depth=depth if depth in DEPTH else "standard",
        params={"hints": squash_ws(hints)[:2000]},
    )
    session.add(run)
    session.commit()
    log_activity(session, "research", f"发起深度研究：{question[:80]}", {"run_id": run.id})
    session.commit()
    return run


def start_research(services: Any, run: Run) -> None:
    services.jobs.submit(run.id, lambda cancel: execute_research(services, run.id, cancel))


def execute_research(services: Any, run_id: str, cancel: Any) -> None:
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
        emit("status", f"开始研究：{run.question}", {"mode": mode, "depth": run.depth})
        registry = SourceRegistry()
        ctx = ToolContext(services=services, session=session, run_id=run_id, emit=emit, registry=registry)
        tools = {tool.name: tool for tool in build_tools(ctx)}

        # What the knowledge base already holds is part of the starting point, not a shortcut.
        known = quick_search(session, run.question, 8)
        kb_lines = []
        for item in known:
            number = registry.register(item, "kb" if item.analysis is not None else "snippet")
            summary = truncate(
                (item.analysis.data.get("summary") if item.analysis is not None else None) or item.snippet, 220
            )
            kb_lines.append(f"[{number}] {item.title} — {item.source_name}\n    {summary}")
        if known:
            emit("kb", f"知识库中已有 {len(known)} 条相关资料", {"items": [item.id for item in known]})

        if services.is_demo:
            report = _demo_research(services, session, run, tools, registry, emit, cancel)
            stats: dict[str, Any] = {"mode": "demo"}
        else:
            report, stats = _agent_research(services, session, run, tools, emit, cancel, kb_lines)
        if not squash_ws(report):
            raise LLMError("模型没有返回报告内容")

        final, validation = finalize_report(report, registry)
        if validation["unknown_citations"]:
            emit(
                "warn", f"报告中有 {len(validation['unknown_citations'])} 处引用编号对不上检索记录，已标注为「未核实」"
            )
        path = _write_report(services.settings.reports_dir, run, final)

        _apply_proposals(session, run, ctx.proposals)
        refs = registry.to_list()
        outcome = analyze_collected(
            services,
            session,
            [row["item_id"] for row in refs],
            emit=emit,
            prioritize=[row["item_id"] for row in refs if row["read_depth"] == "fulltext"],
            run_id=run_id,
        )
        run.report_md, run.report_path = final, str(path)
        run.result = {
            "sources": refs,
            "insights": ctx.insights,
            "proposals": ctx.proposals,
            "validation": validation,
            "mode": mode,
        }
        run.stats = {
            **ctx.stats(),
            **stats,
            "items": len({row["item_id"] for row in refs}),
            "analyzed": len(outcome.done),
            "analysis_failed": len(outcome.failed),
        }
        services.usage.settle(run)
        run.status, run.finished_at = "completed", utcnow()
        log_activity(
            session, "research", f"完成深度研究：{run.question[:80]}", {"run_id": run.id, "sources": len(registry.refs)}
        )
        emit("done", f"报告完成：引用 {validation['cited']} 条资料，正文 {len(final)} 字")
        session.commit()
        if run.topic_id:
            # a report on a 课题: its 研究现状 is rewritten from what the report found
            synthesis.after_run(services, session, run, "report")
    except Cancelled:
        _mark(services, session, run_id, "cancelled", "用户取消了研究")
    except Exception as exc:
        logger.exception("research %s failed", run_id)
        session.rollback()
        message = str(exc) if isinstance(exc, LLMError) else f"研究失败（{exc.__class__.__name__}）"
        _mark(services, session, run_id, "failed", message)
    finally:
        session.close()


def _mark(services: Any, session: Session, run_id: str, status: str, message: str) -> None:
    run = session.get(Run, run_id)
    if run is None:
        return
    services.usage.settle(run)
    run.status, run.error, run.finished_at = status, "" if status == "cancelled" else message, utcnow()
    last = (
        session.execute(select(RunEvent.seq).where(RunEvent.run_id == run_id).order_by(RunEvent.seq.desc()))
        .scalars()
        .first()
        or 0
    )
    session.add(
        RunEvent(run_id=run_id, seq=last + 1, kind="error" if status == "failed" else "status", message=message)
    )
    session.commit()


def _agent_research(
    services: Any, session: Session, run: Run, tools: dict[str, Any], emit: Any, cancel: Any, kb_lines: list[str]
) -> tuple[str, dict[str, Any]]:
    depth = DEPTH[run.depth]
    prefs = get_preferences(session)
    usable = services.search.usable_groups(prefs.get("enabled_providers") or None)
    labels = {name: provider.label for name, provider in services.search.providers.items()}
    hints = (run.params or {}).get("hints") or ""
    # a report on a 课题 starts from the 课题's current 研究现状 and the reader's notes (plan 5.4)
    context = "\n".join(synthesis.context_lines(session, run.topic_id))
    user = (
        f"研究目标：{run.question}\n" + (f"用户补充：{hints}\n" if hints else "") + f"今天是 {utcnow():%Y-%m-%d}。\n"
        f"用户关注点：{'、'.join(prefs['tracked_entities'][:15]) or '未指定'}\n\n"
        f"知识库中已有的相关资料（可以直接引用，编号已分配）：\n"
        + "\n".join(kb_lines)
        + ("\n\n" if kb_lines else "（暂无）\n\n")
        + (f"{context}\n\n" if context else "")
        + f"可用信息源：\n{describe_sources(usable, labels)}\n\n"
        f"预算：最多 {depth['max_steps']} 轮工具调用，每轮可以同时调用几个工具；"
        f"时间上限 {depth['time_budget'] // 60} 分钟。现在开始研究，完成后只输出最终报告。"
    )
    runner = AgentRunner(
        services.llm, emit=emit, max_steps=depth["max_steps"], cancel_event=cancel, time_budget_s=depth["time_budget"]
    )
    with services.usage.scope("research", run.id):
        outcome = runner.run(RESEARCH_SYSTEM, user, list(tools.values()))
    if outcome.forced_stop:
        emit("warn", "已达到步数或时间预算，模型基于已收集的资料完成了报告")
    return outcome.final, {"steps": outcome.steps, "tool_calls": outcome.tool_calls, "usage": outcome.usage}


def _demo_research(
    services: Any, session: Session, run: Run, tools: dict[str, Any], registry: SourceRegistry, emit: Any, cancel: Any
) -> str:
    scope = services.demo.scope_of(run.question)
    kinds = [kind for kind in _DEMO_KINDS if _TOOL_BY_KIND[kind] in tools]  # no usable source, no tool
    plan = {kind: services.demo.translate_query(run.question, None, kind, scope)[:2] for kind in kinds}
    emit("status", "演示模式：按固定策略多源检索并阅读全文（没有模型参与规划和综合）", {"queries": plan})
    for kind in kinds:
        for query in plan[kind]:
            if cancel is not None and cancel.is_set():
                raise Cancelled()
            try:
                tools[_TOOL_BY_KIND[kind]].handler(query=query, max_results=8)
            except Exception as exc:
                emit("warn", f"{KINDS[kind][0]}检索失败：{exc}")
    for source in services.demo.reading_order(registry.to_list(), scope):
        if cancel is not None and cancel.is_set():
            raise Cancelled()
        try:
            tools["read_page"].handler(url=source["url"], max_chars=200)
        except Exception as exc:
            emit("warn", f"阅读全文失败：{exc}")
    events = [
        {"message": event.message}
        for event in session.execute(select(RunEvent).where(RunEvent.run_id == run.id).order_by(RunEvent.seq)).scalars()
        if event.kind in ("search", "read", "kb", "warn")
    ]
    return services.demo.research_report(run.question, registry.describe(session), events)


_TOOL_BY_KIND = {
    "papers": "search_papers",
    "code": "search_github",
    "models": "search_models",
    "community": "search_hackernews",
}


def finalize_report(report: str, registry: SourceRegistry) -> tuple[str, dict[str, Any]]:
    """Check the report's citations and append the source list plus a credibility note."""
    cleaned, valid, unknown = validate_citations(report, registry)
    extra_urls = unregistered_urls(cleaned, registry)
    refs = [ref for ref in (registry.get(number) for number in valid) if ref is not None]
    fulltext = _count(refs, "fulltext")
    snippet = _count(refs, "snippet")
    notes = [
        f"本次共引用 {len(valid)} 条资料：{fulltext} 条已阅读全文，{snippet} 条仅基于搜索摘要，"
        f"{len(valid) - fulltext - snippet} 条来自知识库。"
    ]
    if unknown:
        notes.append(f"有 {len(unknown)} 处引用编号未能对应到本次检索到的资料，已标注为「未核实」。")
    if extra_urls:
        notes.append(
            "报告中出现了以下链接，但它们不在本次检索记录中，请打开核对：\n"
            + "\n".join(f"  - {url}" for url in extra_urls[:8])
        )
    if not valid:
        notes.append("报告没有可验证的引用。")
    validation = {
        "cited": len(valid),
        "fulltext": fulltext,
        "snippet_only": snippet,
        "unknown_citations": unknown,
        "unregistered_urls": extra_urls[:20],
    }
    final = (
        f"{cleaned.rstrip()}\n\n{sources_section(valid, registry)}\n\n### 可信度说明\n\n"
        + "\n".join(f"- {note}" for note in notes)
        + "\n"
    )
    return final, validation


def _count(refs: list[SourceRef], depth: str) -> int:
    return sum(1 for ref in refs if ref.read_depth == depth)


def _write_report(reports_dir: Path, run: Run, final: str) -> Path:
    reports_dir.mkdir(parents=True, exist_ok=True)
    path = reports_dir / f"{run.id}.md"
    header = f"<!-- 研究问题：{run.question} | 生成时间：{utcnow():%Y-%m-%d %H:%M} UTC | 运行 ID：{run.id} -->\n\n"
    path.write_text(header + final, encoding="utf-8")
    return path


def _apply_proposals(session: Session, run: Run, proposals: list[dict[str, str]]) -> None:
    for proposal in proposals:
        if proposal.get("type") != "extension":
            continue
        title = proposal.get("title", "")
        existing = session.execute(select(Lead).where(Lead.title == title, Lead.status == "new")).scalars().first()
        if existing is None and title:
            session.add(
                Lead(
                    title=title[:500],
                    reason=proposal.get("reason", "")[:1000],
                    origin="ai",
                    status="new",
                    source_run_id=run.id,
                )
            )
    session.flush()


def retry_research(services: Any, session: Session, old: Run) -> Run:
    """Start the research again as a new run with the same question, depth, hints and 课题 (``base.jobs.retry``)."""
    hints = (old.params or {}).get("hints") or ""
    if old.topic_id and session.get(ResearchTopic, old.topic_id) is None:
        raise LookupError("课题不存在")
    new = create_research(session, question=old.question, depth=old.depth, hints=hints, topic_id=old.topic_id)
    start_research(services, new)
    return new

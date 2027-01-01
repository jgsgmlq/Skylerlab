"""The first half of a scan: the tools, the sweep of the followed feeds, and the agent's search (or the demo's
fixed one). ``pipeline/scan`` runs the whole scan, from the run's status to the brief, and calls ``prepare`` and
``search`` here; what a scan collected is then judged, analysed and filed by ``pipeline/analysis``, and the brief
is written by ``pipeline/brief`` (ADR 0009, ADR 0014).

Two scopes share this engine. The daily scan of the industry, which only the scheduler starts, collects and
writes nothing itself: the tree takes what is first-hand, and the brief is written afterwards from what the tree
says changed. A scan of a tracked question goes on from the issue before it, and its agent writes the brief itself.

``create_scan``, ``previous_issue`` and ``last_completed_scan`` read and write runs only; the routes, the
scheduler and the registration for a retry call them.
"""

from __future__ import annotations

import logging
from typing import Any

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.base.agent import (
    AgentRunner,
    Cancelled,
    SourceRegistry,
    ToolContext,
    build_tools,
    citation_numbers,
)
from app.base.events import log_activity
from app.base.llm import LLMError, extract_json
from app.base.preferences import get_preferences
from app.base.search import KINDS
from app.base.utils import squash_ws, truncate, utcnow
from app.collect.prompts import COLLECT_SYSTEM, RADAR_SYSTEM, describe_sources
from app.models import AgentQuestion, Item, RadarPreset, Run

logger = logging.getLogger(__name__)

TIME_LABEL = {"day": "最近 24 小时", "week": "最近一周", "month": "最近一个月", "year": "最近一年", None: "不限时间"}
DEPTH: dict[str, dict[str, Any]] = {
    "quick": {"max_steps": 6, "time_budget": 600},
    "standard": {"max_steps": 12, "time_budget": 1500},
    "deep": {"max_steps": 22, "time_budget": 3000},
}
_TOOL_BY_KIND = {
    "papers": "search_papers",
    "code": "search_github",
    "models": "search_models",
    "community": "search_hackernews",
}


def create_scan(
    session: Session,
    *,
    scope: str | None = None,
    question: str = "",
    preset_id: str | None = None,
    question_id: str | None = None,
    time_range: str | None = None,
    depth: str = "standard",
    params: dict[str, Any] | None = None,
    topic_id: str | None = None,
) -> Run:
    prefs = get_preferences(session)
    if preset_id:
        preset = session.get(RadarPreset, preset_id)
        if preset is not None:
            question = question or preset.question
            scope = scope or preset.scope
    if question_id:
        tracked = session.get(AgentQuestion, question_id)
        if tracked is not None:
            question = question or tracked.question
            scope = scope or "agent"  # a tracked technical question is an Agent-scope scan
    question = squash_ws(question)
    if not question:
        raise ValueError("请填写情报问题")
    run = Run(
        type="radar",
        scope=scope if scope in ("industry", "agent") else "industry",
        question=question,
        preset_id=preset_id,
        question_id=question_id,
        topic_id=topic_id,
        status="queued",
        depth=depth if depth in DEPTH else "standard",
        time_range=time_range if time_range in TIME_LABEL else prefs["default_time_range"],
        params=dict(params or {}),
    )
    session.add(run)
    session.commit()
    log_activity(session, "radar", f"发起扫描：{question}", {"run_id": run.id, "scope": run.scope})
    session.commit()
    return run


def previous_issue(session: Session, run: Run) -> Run | None:
    """The last completed scan of the same question before this one: the issue this one follows. A preset,
    a tracked question, a 课题 and the same text typed by hand are each the same question as the run before it."""
    stmt = select(Run).where(
        Run.type == "radar", Run.status == "completed", Run.scope == run.scope, Run.created_at < run.created_at
    )
    same = []
    if run.preset_id:
        same.append(Run.preset_id == run.preset_id)
    if run.question_id:
        same.append(Run.question_id == run.question_id)
    if run.topic_id:
        same.append(Run.topic_id == run.topic_id)
    if run.question:
        same.append(Run.question == run.question)
    if not same:
        return None
    return session.execute(stmt.where(or_(*same)).order_by(Run.finished_at.desc())).scalars().first()


def cited_items(result: dict[str, Any]) -> list[str]:
    """The items a finished brief cited, in the order the brief cites them. A brief written before the list was
    kept has its numbers read off its text."""
    cited = result.get("cited")
    if isinstance(cited, list):
        return [str(item_id) for item_id in cited]
    by_number = {row.get("n"): row.get("item_id") for row in result.get("sources") or [] if isinstance(row, dict)}
    numbers = citation_numbers(result.get("digest") or "")
    return list(dict.fromkeys(by_number.get(n) for n in numbers if by_number.get(n)))


def previous_issue_block(session: Session, previous: Run | None, topic_lines: list[str]) -> tuple[str, set[str]]:
    """What the issue before this one said: its opening paragraph and the items it cited, for the model to
    carry on from. Returns that text and the set of cited items. A dig of a 课题 is also told the 课题's current
    研究现状 and the reader's notes: ``topic_lines``, which the caller reads from the research domain, because
    collect does not."""
    if previous is None:
        return "\n".join(topic_lines), set()
    result = previous.result or {}
    cited = cited_items(result)
    titles = dict(session.execute(select(Item.id, Item.title).where(Item.id.in_(cited))).all()) if cited else {}
    lead = (result.get("digest") or "").strip().split("\n\n", 1)[0]
    if result.get("mode") == "demo":
        # A brief written by rule opens with its own banner, not with points: it has none to carry over.
        lead = "（上一期是演示模式的简报，由程序按规则整理，没有结论。）"
    lines = [
        f"上一期简报（{previous.finished_at:%Y-%m-%d}）的要点：",
        truncate(lead, 600),
        "",
        "上一期写过的条目（工具结果里带 previous_issue 标记的就是它们）：",
        *(f"- {titles[item_id]}" for item_id in cited[:40] if item_id in titles),
    ]
    return "\n".join([*lines, *(["", *topic_lines] if topic_lines else [])]), set(cited)


def _queries_hint(session: Session, preset_id: str | None, question_id: str | None) -> Any:
    """The vetted queries of the preset or the tracked question behind a scan, if there is one."""
    if preset_id:
        preset = session.get(RadarPreset, preset_id)
        if preset is not None:
            return preset.queries_hint
    if question_id:
        question = session.get(AgentQuestion, question_id)
        if question is not None:
            return question.queries_hint
    return None


def prepare(services: Any, session: Session, run: Run, emit: Any) -> tuple[ToolContext, SourceRegistry, dict[str, Any]]:
    """Where the first half of a scan begins: the registry of sources, the context the tools write into, and the
    tools themselves. ``pipeline/scan`` runs the whole scan and calls this, then ``search``."""
    registry = SourceRegistry()
    ctx = ToolContext(services=services, session=session, run_id=run.id, emit=emit, registry=registry, scope=run.scope)
    tools = {tool.name: tool for tool in build_tools(ctx)}
    return ctx, registry, tools


def search(
    services: Any,
    session: Session,
    run: Run,
    cancel: Any,
    emit: Any,
    ctx: ToolContext,
    registry: SourceRegistry,
    tools: dict[str, Any],
    *,
    memory: str = "",
    reported: set[str] | None = None,
) -> dict[str, Any]:
    """The first half of a scan, after ``prepare``: the followed feeds are swept, then the agent searches as it
    decides, or the demo runs its fixed search. ``memory`` is what the issue before this one said, for the agent
    to carry on from; ``reported`` is the set of items that issue listed, which the rule-based brief marks.
    Returns the agent's raw answer, for the second half to work on (``pipeline/scan``)."""
    if reported is not None:
        ctx.reported = reported
    _sweep_feeds(tools, session, run)
    return (
        _demo_scan(services, session, run, tools, registry, ctx, emit, cancel)
        if services.is_demo
        else _agent_scan(services, session, run, tools, emit, cancel, memory, daily=run.scope == "industry")
    )


def _sweep_feeds(tools: dict[str, Any], session: Session, run: Run) -> None:
    """The sources the user chose to follow are always checked, regardless of strategy.

    The WeChat accounts are searched by topic rather than by date: search engines hold no date for
    these pages, so a date range would drop nearly all of them (see search/wechat.py)."""
    hints = _queries_hint(session, run.preset_id, run.question_id) or {}
    topic = " ".join(dict.fromkeys([run.question, *(term for terms in hints.values() for term in terms)]))
    sweeps = (
        ("scan_feeds", {"keywords": "", "time_range": run.time_range, "max_results": 8}),  # absent when switched off
        ("scan_official", {"keywords": topic, "time_range": run.time_range}),
    )
    for name, arguments in sweeps:
        tool = tools.get(name)
        if tool is None:
            continue
        try:
            tool.handler(**arguments)
        except Exception as exc:  # both are best-effort; failures are recorded per source
            logger.warning("%s failed: %s", name, exc)


def _agent_scan(
    services: Any,
    session: Session,
    run: Run,
    tools: dict[str, Any],
    emit: Any,
    cancel: Any,
    memory: str = "",
    daily: bool = False,
) -> dict[str, Any]:
    """The agent's part of a scan. ``daily``, the scan the scheduler starts, only collects (``COLLECT_SYSTEM``)
    and writes no digest; the tree and the brief come after."""
    depth = DEPTH[run.depth]
    prefs = get_preferences(session)
    usable = services.search.usable_groups(prefs.get("enabled_providers") or None)
    labels = {name: provider.label for name, provider in services.search.providers.items()}
    user = (
        f"情报问题：{run.question}\n"
        f"范围：{'AI 行业整体' if run.scope == 'industry' else 'Agent 技术深度'}"
        f"；时间范围：{TIME_LABEL.get(run.time_range, '不限时间')}"
        f"（今天是 {utcnow():%Y-%m-%d}）\n"
        f"用户关注点：{'、'.join(prefs['tracked_entities'][:15]) or '未指定'}\n\n"
        f"可用信息源：\n{describe_sources(usable, labels)}\n\n"
        + (f"{memory}\n\n" if memory else "")
        + f"最多可调用 {depth['max_steps']} 轮工具，每轮可以同时调用几个。现在开始，完成后只输出约定的 JSON 对象。"
    )
    runner = AgentRunner(
        services.llm, emit=emit, max_steps=depth["max_steps"], cancel_event=cancel, time_budget_s=depth["time_budget"]
    )
    with services.usage.scope("radar", run.id):
        outcome = runner.run(COLLECT_SYSTEM if daily else RADAR_SYSTEM, user, list(tools.values()))
    if outcome.forced_stop:
        emit("warn", "已达到步数或时间预算，模型基于已收集的资料给出了结果")
    data = extract_json(outcome.final)
    highlights: list[dict[str, Any]] = []
    proposals: list[dict[str, Any]] = []
    gaps = ""
    if isinstance(data, dict):
        digest = str(data.get("digest") or "")
        highlights = [row for row in (data.get("highlights") or []) if isinstance(row, dict)]
        proposals = [row for row in (data.get("proposals") or []) if isinstance(row, dict)]
        gaps = str(data.get("gaps") or "")
    elif daily:
        digest = ""
        emit("warn", "模型的最终输出不是约定的 JSON，这一期没有重点和建议")
    else:
        digest = outcome.final
        emit("warn", "模型的最终输出不是约定的 JSON，已按纯文本简报保存")
    if not daily and not squash_ws(digest):
        raise LLMError("模型没有返回简报内容")
    return {
        "digest": digest,
        "highlights": highlights,
        "proposals": proposals,
        "gaps": gaps,
        "stats": {"steps": outcome.steps, "tool_calls": outcome.tool_calls, "usage": outcome.usage},
    }


def _demo_scan(
    services: Any,
    session: Session,
    run: Run,
    tools: dict[str, Any],
    registry: SourceRegistry,
    ctx: ToolContext,
    emit: Any,
    cancel: Any,
) -> dict[str, Any]:
    """No model, no planning: a fixed multi-source search with the same tools the agent uses."""
    hints = _queries_hint(session, run.preset_id, run.question_id)
    kinds = (
        ["community", "papers", "code", "models"]
        if run.scope == "industry"
        else ["papers", "community", "code", "models"]
    )
    kinds = [kind for kind in kinds if _TOOL_BY_KIND[kind] in tools]  # a kind with no usable source has no tool
    plan = {kind: services.demo.translate_query(run.question, hints, kind, run.scope)[:2] for kind in kinds}
    emit(
        "status",
        "演示模式：按固定策略多源检索（没有模型参与规划）",
        {"queries": plan, "kinds": [KINDS[kind][0] for kind in kinds]},
    )
    for kind in kinds:
        for query in plan[kind]:
            if cancel is not None and cancel.is_set():
                raise Cancelled()
            try:
                tools[_TOOL_BY_KIND[kind]].handler(query=query, time_range=run.time_range, max_results=8)
            except Exception as exc:
                emit("warn", f"{KINDS[kind][0]}检索失败：{exc}")
    # News questions are answered by what was published; technical ones by papers first.
    technical = run.scope == "agent" or services.demo.scope_of(run.question) == "agent"
    for source in services.demo.reading_order(registry.to_list(), "agent" if technical else "industry"):
        if cancel is not None and cancel.is_set():
            raise Cancelled()
        try:
            tools["read_page"].handler(url=source["url"], max_chars=200)
        except Exception as exc:
            emit("warn", f"阅读全文失败：{exc}")
    missing = (
        []
        if services.search.groups().get("web")
        else ["网页搜索（未配置 Tavily 或智谱 Web Search API Key）：Reddit、X、知乎和媒体报道无法直接覆盖"]
    )
    described = registry.describe(session)
    for source in described:  # the rule-based brief says which entries the issue before it already listed
        if source["item_id"] in ctx.reported:
            source["previous_issue"] = True
    return {
        "digest": "" if run.scope == "industry" else services.demo.radar_digest(described, missing),
        "highlights": services.demo.radar_highlights(described),
        "proposals": [],
        "gaps": "演示模式没有模型分析，无法判断哪些方面未被覆盖。",
        "stats": {"mode": "demo"},
    }


def last_completed_scan(session: Session, scope: str | None = None) -> Run | None:
    stmt = select(Run).where(Run.type == "radar", Run.status == "completed")
    if scope:
        stmt = stmt.where(Run.scope == scope)
    return session.execute(stmt.order_by(Run.finished_at.desc())).scalars().first()

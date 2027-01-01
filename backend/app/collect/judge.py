"""The intake judgement (入库判断): whether an item is about 搭建, about 测评 or about neither, and whether
its author did the work. It is the first step from a collected item towards knowledge, so it lives in collect;
the signal and the extraction follow in the knowledge domain.

Without a model, or for one the model cannot reach, the keywords decide. With a model, twenty items go in one
request and each answer is written as it comes back. Articles from an official source are judged as they come in
and do not wait for a scan (ADR 0006). The half year the tree keeps is defined here too: the knowledge domain
reads it from here, not the other way round."""

from __future__ import annotations

import contextvars
import json
import logging
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.base.llm import LLMError, thinking_option
from app.base.utils import iso, squash_ws, truncate, utcnow
from app.collect.prompts import INTAKE_SYSTEM
from app.collect.publishers import publisher_name
from app.models import Item

logger = logging.getLogger(__name__)

# What an item can be about, and what counts as a first-hand source
FOCUS = ("build", "eval")
FOCUS_LABEL = {"build": "搭建", "eval": "测评", "background": "背景"}
FIRST_HAND_TYPES = ("paper", "repo", "model")
JUDGE_BATCH = 20
# The tree holds nothing older; the library keeps everything. Three readers: this module, the backlog,
# and the signal in the knowledge domain.
HALF_YEAR = timedelta(days=183)


_EVAL_WORDS = (
    "eval",
    "benchmark",
    "judge",
    "评测",
    "测评",
    "评估",
    "基准",
    "swe-bench",
    "pass@",
    "observability",
    "可观测",
    "leaderboard",
    "榜单",
)
_BUILD_WORDS = (
    "agent",
    "智能体",
    "架构",
    "搭建",
    "构建",
    "framework",
    "框架",
    "mcp",
    "tool",
    "工具调用",
    "memory",
    "记忆",
    "context",
    "上下文",
    "harness",
    "workflow",
    "多智能体",
    "rag",
    "coding",
)


@dataclass
class JudgeOutcome:
    judged: int = 0
    focus: dict[str, int] = field(default_factory=dict)


def rule_judge(item: Item) -> tuple[str, bool, str]:
    """The judgement by keywords, for demo mode and for a model that cannot be reached."""
    text = f"{item.title} {item.snippet}".lower()
    if any(word in text for word in _EVAL_WORDS):
        focus = "eval"
    elif any(word in text for word in _BUILD_WORDS):
        focus = "build"
    else:
        focus = "background"
    return focus, item.source_type in FIRST_HAND_TYPES or bool(item.publisher), "按关键词判断"


def _needs_judgement(item: Item, demo: bool) -> bool:
    """Not judged yet, or judged by the rules only and there is a model now."""
    if not item.focus:
        return True
    return not demo and ((item.extra or {}).get("intake") or {}).get("by") == "rule"


def judge_by_rules(session: Session, items: list[Item]) -> int:
    """Mark items that were never judged by the keywords, so that every item carries a judgement.

    The model judges one of them when it comes up for analysis: a judgement by the rules is asked again."""
    count = 0
    for item in items:
        if item.focus:
            continue
        focus, first_hand, reason = rule_judge(item)
        _write_judgement(item, focus, first_hand, "rule", reason)
        count += 1
    session.flush()
    return count


def _write_judgement(item: Item, focus: str, first_hand: bool, by: str, reason: str) -> None:
    item.focus, item.first_hand, item.judged_at = focus, first_hand, utcnow()
    extra = dict(item.extra or {})
    extra["intake"] = {"by": by, "reason": truncate(squash_ws(reason), 80)}
    item.extra = extra


def _judge_prompt(batch: list[Item]) -> str:
    payload = [
        {
            "id": item.id,
            "title": item.title,
            "source": f"{item.source_name}（{item.source_type}）",
            "author": (item.author or "").split(",")[0].strip() or publisher_name(item.publisher),
            "published_at": iso(item.published_at),
            "snippet": truncate(item.snippet, 180),
        }
        for item in batch
    ]
    return "判断以下材料：\n" + json.dumps(payload, ensure_ascii=False)


def judge_items(
    services: Any,
    session: Session,
    items: list[Item],
    *,
    emit: Callable[..., None] | None = None,
    run_id: str | None = None,
) -> JudgeOutcome:
    """Say of each item whether it is about 搭建, about 测评 or about neither, and whether its author did the work.

    One request covers twenty items, which keeps it cheap enough to judge everything that comes in. The
    requests go out at the same time and each answer is written as it comes back. An item the model left out
    or could not be asked about stays unjudged, and the next run asks again.
    """
    outcome = JudgeOutcome()
    todo = [item for item in items if _needs_judgement(item, services.is_demo)]
    if not todo:
        return outcome
    batches = [todo[start : start + JUDGE_BATCH] for start in range(0, len(todo), JUDGE_BATCH)]
    if emit:
        emit("status", f"判断 {len(todo)} 条属于搭建、测评还是背景")

    def ask(prompt: str | None, batch: list[Item]) -> Any:
        if prompt is None:
            return [
                {"id": item.id, **dict(zip(("focus", "first_hand", "reason"), rule_judge(item), strict=True))}
                for item in batch
            ]
        # A judgement needs no long reasoning: with it a batch costs twice as much and is no steadier.
        # A low temperature keeps the answer the same from one run to the next.
        return services.analysis_llm.complete_json(
            INTAKE_SYSTEM, prompt, temperature=0.2, extra_body=thinking_option(services.settings.provider_key, False)
        )

    # Nothing is written while the model thinks: one connection holding its write keeps every other out.
    prompts = [None if services.is_demo else _judge_prompt(batch) for batch in batches]
    session.commit()
    workers = 1 if services.is_demo else min(services.settings.analysis_workers, len(batches))
    with (
        services.usage.scope("analysis", run_id),
        ThreadPoolExecutor(max_workers=workers, thread_name_prefix="hub-judge") as pool,
    ):
        # A pool thread starts with an empty context, so the scope is copied in for these calls to be booked.
        queued = [
            (batch, prompt, pool.submit(contextvars.copy_context().run, ask, prompt, batch))
            for batch, prompt in zip(batches, prompts, strict=True)
        ]
        for batch, prompt, future in queued:
            try:
                data = future.result()
            except LLMError as exc:
                logger.warning("intake judgement failed: %s", exc)
                if emit:
                    emit("warn", f"入库判断失败：{exc}")
                continue
            rows = data.get("items") if isinstance(data, dict) else data
            answers = {str(row.get("id")): row for row in (rows or []) if isinstance(row, dict)}
            for item in batch:
                row = answers.get(item.id)
                if row is None:
                    continue
                focus = squash_ws(str(row.get("focus") or "")).lower()
                focus = focus if focus in (*FOCUS, "background") else "background"
                # A paper, a repository and a model card describe their authors' own work whatever a summary says.
                first_hand = item.source_type in FIRST_HAND_TYPES or row.get("first_hand") is True
                by = "rule" if prompt is None else "model"
                _write_judgement(item, focus, first_hand, by, str(row.get("reason") or ""))
                outcome.judged += 1
                outcome.focus[focus] = outcome.focus.get(focus, 0) + 1
            session.commit()
    return outcome


UNJUDGED_CHUNK = JUDGE_BATCH * 2  # what one look of the scheduler takes


def unjudged_official(session: Session, *, limit: int = UNJUDGED_CHUNK) -> list[Item]:
    """Articles from an official source, of the half year the tree keeps, that the model has not judged yet,
    newest first. They are judged as they come in and do not wait for a scan (ADR 0006): one brought in by the
    poll on opening, by a backfill or by a scan that failed before its judgement would otherwise keep its
    judgement by the keywords for good."""
    since = utcnow() - HALF_YEAR
    return list(
        session.execute(
            select(Item)
            .where(
                func.coalesce(Item.publisher, "") != "",
                func.coalesce(func.json_extract(Item.extra, "$.intake.by"), "") != "model",
                func.coalesce(Item.published_at, Item.created_at) >= since,
            )
            .order_by(func.coalesce(Item.published_at, Item.created_at).desc())
            .limit(limit)
        ).scalars()
    )

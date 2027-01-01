"""Which cases are practice: the model confirms that a case reports what a team did in its own product
(``CASE_JUDGE_SYSTEM``, ``judge_cases``). Filing a case under the tree is ``filing``."""

from __future__ import annotations

import contextvars
import json
import logging
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.base.llm import LLMError, thinking_option
from app.base.utils import squash_ws, truncate, utcnow
from app.knowledge.prompts import CASE_JUDGE_SYSTEM
from app.models import (
    Item,
    KbCase,
    KbPoint,
)

logger = logging.getLogger(__name__)


CASE_JUDGE_BATCH = 8


def _case_material(session: Session, case: KbCase) -> dict[str, Any]:
    item = session.get(Item, case.item_id) if case.item_id else None
    analysis = (item.analysis.data if item is not None and item.analysis else None) or {}
    points = list(session.execute(select(KbPoint).where(KbPoint.case_id == case.id)).scalars())
    fields: dict[str, list[str]] = {}
    for point in points:
        fields.setdefault(point.facet, []).append(truncate(point.text, 80))
    return {
        "id": case.id,
        "title": item.title if item is not None else case.title,
        "authors": truncate((item.author or "") if item is not None else "", 80),
        "summary": truncate(squash_ws(str(analysis.get("summary") or (item.snippet if item is not None else ""))), 240),
        "key_points": [truncate(point, 60) for point in (analysis.get("key_points") or [])[:3]],
        "case": {"title": case.title, **{key: value[:2] for key, value in fields.items()}},
    }


def judge_cases(
    services: Any, session: Session, cases: list[KbCase], *, emit: Callable[..., None] | None = None
) -> dict[str, int]:
    """Have the model say of each case whether its article reports practice or only proposes something.

    The extraction makes a case of many a paper whose experiments look like practice. The reader can say so one
    case at a time; this says it of many at once. A case the reader already marked is left alone. What the
    model decides is written on the case with its reason, and the reader can still undo it."""
    counts = {"kept": 0, "rejected": 0, "failed": 0}
    if services.is_demo:
        return counts
    todo = [case for case in cases if case.status == "active" and case.reviewed_at is None]
    if not todo:
        return counts
    if emit:
        emit("status", f"判断 {len(todo)} 个实践案例的出处")
    batches = [todo[start : start + CASE_JUDGE_BATCH] for start in range(0, len(todo), CASE_JUDGE_BATCH)]
    prompts = [
        "论文与案例：\n" + json.dumps([_case_material(session, case) for case in batch], ensure_ascii=False)
        for batch in batches
    ]
    session.commit()
    workers = max(1, min(services.settings.analysis_workers, len(batches)))

    def ask(prompt: str) -> Any:
        return services.analysis_llm.complete_json(
            CASE_JUDGE_SYSTEM,
            prompt,
            temperature=0.2,
            extra_body=thinking_option(services.settings.provider_key, False),
        )

    with (
        services.usage.scope("analysis"),
        ThreadPoolExecutor(max_workers=workers, thread_name_prefix="hub-case") as pool,
    ):
        queued = [
            (batch, pool.submit(contextvars.copy_context().run, ask, prompt))
            for batch, prompt in zip(batches, prompts, strict=True)
        ]
        for batch, future in queued:
            try:
                data = future.result()
            except LLMError as exc:
                logger.warning("case judgement failed: %s", exc)
                counts["failed"] += len(batch)
                continue
            rows = data.get("cases") if isinstance(data, dict) else data
            answers = {str(row.get("id")): row for row in (rows or []) if isinstance(row, dict)}
            for case in batch:
                row = answers.get(case.id)
                if row is None:
                    counts["failed"] += 1
                    continue
                practice = row.get("is_practice") is True
                case.status = "active" if practice else "rejected"
                case.reviewed_at = utcnow()
                case.review = truncate(squash_ws(str(row.get("reason") or "")), 80)
                counts["kept" if practice else "rejected"] += 1
            session.commit()
    if emit:
        emit(
            "status",
            f"留下 {counts['kept']} 个实践案例，{counts['rejected']} 个标为不是案例"
            + (f"，{counts['failed']} 个没有判断成" if counts["failed"] else ""),
        )
    return counts

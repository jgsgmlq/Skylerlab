"""Deep Research: a question in, a cited report out.

The run itself, from its status to the analysis chain on what it collected, is ``pipeline/research``: it crosses
domains (ADR 0014). This module is the research domain's own part: creating the run, the final report with every
citation checked against what was really retrieved and written to disk, the proposals and the leads.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.base.agent import (
    SourceRef,
    SourceRegistry,
    sources_section,
    unregistered_urls,
    validate_citations,
)
from app.base.events import log_activity
from app.base.utils import squash_ws, utcnow
from app.models import Lead, Run

logger = logging.getLogger(__name__)

DEPTH: dict[str, dict[str, Any]] = {
    "quick": {"max_steps": 6, "time_budget": 900},
    "standard": {"max_steps": 14, "time_budget": 2400},
    "deep": {"max_steps": 26, "time_budget": 4800},
}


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


def write_report(reports_dir: Path, run: Run, final: str) -> Path:
    reports_dir.mkdir(parents=True, exist_ok=True)
    path = reports_dir / f"{run.id}.md"
    header = f"<!-- 研究问题：{run.question} | 生成时间：{utcnow():%Y-%m-%d %H:%M} UTC | 运行 ID：{run.id} -->\n\n"
    path.write_text(header + final, encoding="utf-8")
    return path


def apply_proposals(session: Session, run: Run, proposals: list[dict[str, str]]) -> None:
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


def add_lead(session: Session, title: str, reason: str, source_run_id: str) -> tuple[Lead, bool]:
    """A lead the machine proposes during a run: a new row, unless a lead with the same title (capitalisation
    aside) is still new. Returns the row and whether it was written now. Leads are the research domain's to write
    (ADR 0014): the pipeline that runs a scan asks here instead of adding the row itself."""
    existing = (
        session.execute(select(Lead).where(func.lower(Lead.title) == title.lower(), Lead.status == "new"))
        .scalars()
        .first()
    )
    if existing is not None:
        return existing, False
    row = Lead(title=title, reason=reason, origin="ai", status="new", source_run_id=source_run_id)
    session.add(row)
    session.flush()
    return row, True

"""Importing a 成稿 as a run: its text is read section by section with the model (``docs.read``), which takes
minutes, so the page hands the text over and follows the run in the tasks panel like any other."""

from __future__ import annotations

import logging
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.base.events import Emitter, log_activity
from app.base.utils import truncate, utcnow
from app.knowledge import docs
from app.models import Run, RunEvent

logger = logging.getLogger(__name__)

MIN_CHARS = 200  # shorter than this is not a document


def enqueue(services: Any, session: Session, *, markdown: str, url: str = "", edition: str = "") -> Run:
    """Start reading a 成稿 now. The text travels to the job in memory; an import cut short by a restart is
    marked failed like any run, and the reader imports again."""
    markdown = markdown.strip()
    if len(markdown) < MIN_CHARS:
        raise ValueError(f"成稿的文本太短，不到 {MIN_CHARS} 字")
    title = truncate(docs.parse(markdown).get("title") or "导入的成稿", 200)
    run = Run(
        type="import",
        scope="",
        question=title,
        status="queued",
        params={"chars": len(markdown), "url": url, "edition": edition},
    )
    session.add(run)
    session.commit()
    log_activity(session, "docs", f"导入成稿：{title}", {"run_id": run.id, "chars": len(markdown)})
    session.commit()
    services.jobs.submit(run.id, lambda cancel: execute(services, run.id, markdown, url=url, edition=edition))
    return run


def execute(services: Any, run_id: str, markdown: str, *, url: str = "", edition: str = "") -> None:
    session = services.db.session()
    try:
        run = session.get(Run, run_id)
        if run is None:
            return
        run.status, run.started_at = "running", utcnow()
        session.commit()
        emit = Emitter(session, run_id)
        emit(
            "status",
            f"开始读《{run.question}》：{len(markdown)} 字",
            {"mode": "demo" if services.is_demo else "live", "chars": len(markdown)},
        )
        with services.usage.scope("import", run_id):
            doc, total = docs.import_text(services, session, markdown, url=url, edition=edition, emit=emit)
        run = session.get(Run, run_id)
        services.usage.settle(run)
        run.status, run.error, run.finished_at = "completed", "", utcnow()
        run.result = {
            "doc_id": doc.id,
            "requests": total.get("requests", 0),
            "failed": total.get("failed", 0),
            "points": total.get("points", 0),
            "merged": total.get("merged", 0),
            "cases": total.get("cases", 0),
            "cards": sorted(set(total.get("cards") or [])),
        }
        last = session.execute(
            select(func.coalesce(func.max(RunEvent.seq), 0)).where(RunEvent.run_id == run_id)
        ).scalar_one()
        session.add(RunEvent(run_id=run_id, seq=last + 1, kind="done", message=docs.describe(total) or "读完了"))
        session.commit()
    except Exception as exc:  # the run says what went wrong; the page shows it
        logger.exception("document import %s failed", run_id)
        run = session.get(Run, run_id)
        if run is not None:
            services.usage.settle(run)
            run.status, run.error, run.finished_at = "failed", str(exc)[:500], utcnow()
            last = session.execute(
                select(func.coalesce(func.max(RunEvent.seq), 0)).where(RunEvent.run_id == run_id)
            ).scalar_one()
            session.add(RunEvent(run_id=run_id, seq=last + 1, kind="error", message=f"没读完：{str(exc)[:200]}"))
            session.commit()
    finally:
        session.close()

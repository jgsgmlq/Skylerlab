"""Background jobs. A small thread pool is enough for a single-user workspace and keeps the
system free of a broker; runs record their state in the database, the pool only schedules."""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Deck, Run, RunEvent, Slide
from app.utils import utcnow

logger = logging.getLogger(__name__)

INTERRUPTED = "服务重启时任务被中断；已收录的资料保留在知识库中"


def close_interrupted_runs(session: Session) -> int:
    """Close runs that were still open when the process stopped.

    No thread will finish them, and an open run holds one of the ``max_concurrent_jobs`` slots.
    """
    stale = list(session.execute(select(Run).where(Run.status.in_(("queued", "running")))).scalars())
    for run in stale:
        last = (
            session.execute(select(RunEvent.seq).where(RunEvent.run_id == run.id).order_by(RunEvent.seq.desc()))
            .scalars()
            .first()
            or 0
        )
        run.status, run.error, run.finished_at = "failed", INTERRUPTED, utcnow()
        session.add(RunEvent(run_id=run.id, seq=last + 1, kind="error", message=INTERRUPTED))
    session.flush()
    return len(stale)


class JobManager:
    def __init__(self, max_workers: int = 2):
        self._pool = ThreadPoolExecutor(max_workers=max_workers, thread_name_prefix="hub-job")
        self._cancel: dict[str, threading.Event] = {}

    def submit(self, run_id: str, job: Callable[[threading.Event], None]) -> None:
        cancel = threading.Event()
        self._cancel[run_id] = cancel

        def wrapper() -> None:
            try:
                job(cancel)
            except Exception:  # the job marks its own run as failed; this is the last resort
                logger.exception("job %s crashed", run_id)
            finally:
                self._cancel.pop(run_id, None)

        self._pool.submit(wrapper)

    def cancel(self, run_id: str) -> bool:
        event = self._cancel.get(run_id)
        if event is None:
            return False
        event.set()
        return True

    def shutdown(self) -> None:
        self._pool.shutdown(wait=False, cancel_futures=True)


def retry(services: Any, session: Session, old: Run) -> Run:
    """Start the work of a run that failed again, as a new run with the same question, depth and links.

    The daily scan is not retried by hand (ADR 0009): the scheduler runs it again itself. A dig goes on from
    the question it went on from; a report keeps its depth and its 课题; a 研究现状 is written again by hand; a
    page of a deck is made again in its place; a review is written again for its days. The new run's ``params``
    name the one it repeats."""
    from app.models_topics import ResearchTopic
    from app.services import radar, research, synthesis
    from app.services.research_topics import load_topic
    from app.services.slides import pipeline as slide_pipeline

    if old.status != "failed":
        raise ValueError("只有失败的运行能重试")
    if old.type == "radar" and old.scope == "industry":
        raise ValueError("每日扫描由日程自己重跑，这里不手动重试")
    if old.type == "radar":
        question, question_id = old.question, old.question_id
        if old.topic_id:
            topic = load_topic(session, old.topic_id)
            question, question_id = topic.question, topic.legacy_question_id
        new = radar.create_scan(
            session,
            scope="agent",
            question=question,
            question_id=question_id,
            topic_id=old.topic_id,
            time_range=old.time_range,
            depth=old.depth,
            params={"retry_of": old.id, "trigger": "manual"},
        )
        radar.start_scan(services, new)
        return new
    if old.type == "research":
        hints = (old.params or {}).get("hints") or ""
        if old.topic_id and session.get(ResearchTopic, old.topic_id) is None:
            raise LookupError("课题不存在")
        new = research.create_research(
            session, question=old.question, depth=old.depth, hints=hints, topic_id=old.topic_id
        )
        research.start_research(services, new)
        return new
    if old.type == "synthesis":
        if not old.topic_id:
            raise ValueError("这段研究现状没有挂着的课题，重试不了")
        if session.get(ResearchTopic, old.topic_id) is None:
            raise LookupError("课题不存在")
        new = synthesis.enqueue(services, session, load_topic(session, old.topic_id), "manual")
        if new is None:
            raise ValueError("研究现状现在排不上")
        return new
    if old.type == "review":
        from app.services import reviews

        return reviews.enqueue(services, session, days=int((old.params or {}).get("days") or 30), trigger="retry")
    if old.type == "slide":
        params = old.params or {}
        deck = session.get(Deck, params.get("deck_id") or "")
        slide = session.get(Slide, params.get("slide_id") or "") if deck is not None else None
        if deck is None or slide is None:
            raise LookupError("这一页所在的演示不在了")
        new, _ = slide_pipeline.request_slide(
            session, deck, question=old.question, slide=slide, instruction=params.get("instruction", "")
        )
        slide_pipeline.start(services, new)
        return new
    raise ValueError("这种运行不能重试")

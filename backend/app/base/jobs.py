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

from app.base.registry import RUN_KINDS
from app.base.utils import utcnow
from app.models import Run, RunEvent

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

    How is each kind's own business, put under its run type by the module that starts it (``RUN_KINDS``); the
    base only finds it. A dig goes on from the question it went on from; a report keeps its depth and its 课题;
    a 研究现状 is written again by hand; a page of a deck is made again in its place; a review is written again
    for its days. The new run's ``params`` name the one it repeats. The daily scan is not retried by hand
    (ADR 0009): the scheduler runs it again itself, so its kind offers no way."""
    if old.status != "failed":
        raise ValueError("只有失败的运行能重试")
    kind = RUN_KINDS.get(old.type)
    if kind is None or kind.retry is None:
        raise ValueError("这种运行不能重试")
    return kind.retry(services, session, old)

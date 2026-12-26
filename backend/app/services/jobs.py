"""Background jobs. A small thread pool is enough for a single-user workspace and keeps the
system free of a broker; runs record their state in the database, the pool only schedules."""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Run, RunEvent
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

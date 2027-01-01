"""The daily scan. A single background thread looks every minute at whether today's scan is due: it
starts LEAD_MINUTES before the local time by which the user wants it finished, and a Mac that was
asleep then runs it on the first tick after it wakes. A scheduled scan that fails is tried once
more. When it has ended the user is told once, and only when there is something to tell.

The same look hands the model the articles from official sources it has not judged yet, so one that
came in outside a scan does not wait for the next one (ADR 0006). And once a week it rewrites the 研究现状
of a tracking 课题 whose linked cards gained something since (plan 5.4), under the same guards.

Nothing is started or asked on a tick that does not follow the one before by about a minute: with the lid
closed a Mac only stirs for some seconds, and what begins there runs into the next sleep (ADR 0007)."""

from __future__ import annotations

import logging
import threading
from datetime import UTC, datetime, time, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.base.desktop import keep_awake, notify, release
from app.base.preferences import get_preferences, parse_clock
from app.base.utils import iso
from app.collect import judge
from app.collect.radar import create_scan
from app.models import RadarPreset, Run
from app.pipeline import brief
from app.pipeline.brief import preview as brief_preview
from app.pipeline.scan import start_scan
from app.services import synthesis

logger = logging.getLogger(__name__)

LEAD_MINUTES = 30  # a scan takes 10 to 17 minutes; it starts this long before the time it has to be done by
RETRY_AFTER = timedelta(minutes=15)  # after a failure; doubled after each further one, so the retries reach noon
RETRY_UNTIL = timedelta(hours=6)  # a retry is worth its tokens until this long after the start, not later
JUDGE_AGAIN_AFTER = timedelta(minutes=15)  # doubled each time the model answers nothing, up to four hours
SYNTHESIZE_AGAIN_AFTER = timedelta(minutes=15)  # the same for a weekly synthesis that failed to start or to write
MAX_ATTEMPTS = 4
AWAKE_WITHIN = 2.5  # a tick is "a minute after the last one" when it came within this many ticks
OPEN = ("queued", "running")
SETTLED = ("completed", "cancelled")
DEFAULT_CLOCK = time(7, 0)
FALLBACK_QUESTION = "最近一周有哪些值得关注的 AI 新闻？"


def slot(now: datetime, done_by: time) -> tuple[datetime, datetime]:
    """When today's scan starts and when it has to be finished, local and aware like ``now``."""
    done = datetime.combine(now.date(), done_by, tzinfo=now.tzinfo)
    return done - timedelta(minutes=LEAD_MINUTES), done


def as_utc(value: datetime) -> datetime:
    """A naive UTC timestamp, as the database keeps them, from an aware time."""
    return value.astimezone(UTC).replace(tzinfo=None)


class Scheduler:
    def __init__(self, services: Any, tick_seconds: float = 60.0, clock: Any = None):
        self.services = services
        self.tick_seconds = tick_seconds
        self.clock = clock or (lambda: datetime.now().astimezone())  # local and aware: 7:00 means 7:00 here
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._watching: str | None = None  # the scheduled run this process started and has not reported
        self._awake: Any = None
        self._judge_again_at: datetime | None = None  # before this moment the official sources are not asked again
        self._judge_misses = 0  # asks in a row at which the model judged nothing
        self._synthesis_watching: str | None = None  # the weekly synthesis this process started and has not seen end
        self._synthesis_again_at: datetime | None = None  # before this moment no 课题 is asked for its 研究现状
        self._synthesis_misses = 0  # weekly syntheses in a row that failed
        self._last_tick: datetime | None = None  # when the look before this one came; None until the first has

    def start(self) -> None:
        if self._thread is not None:
            return
        self._thread = threading.Thread(target=self._loop, name="hub-scheduler", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        release(self._awake)
        self._awake = None
        if self._thread is not None:
            self._thread.join(timeout=3)
            self._thread = None

    def _loop(self) -> None:
        while not self._stop.wait(self.tick_seconds):
            try:
                self.tick()
            except Exception:
                logger.exception("scheduler tick failed")

    def tick(self) -> Any:
        """Start today's scan if it is due, after telling the user how the one before ended. Returns the run or None."""
        session = self.services.db.session()
        try:
            self._report(session)
            now = self.clock()
            awake = self._properly_awake(now)
            if awake:
                self._judge_official(session, now)
                self._synthesize_weekly(session, now)
            prefs = get_preferences(session)
            if not prefs["auto_scan"]:
                return None
            start, _ = slot(now, parse_clock(prefs["daily_scan_by"]) or DEFAULT_CLOCK)
            if now < start:
                return None
            day = now.date().isoformat()
            tried = _attempts(session, day, as_utc(start))
            if any(run.status in OPEN or run.status in SETTLED for run in tried):
                return None
            failed = [run for run in tried if run.status == "failed"]
            if failed:
                now_utc = as_utc(now)
                last = failed[-1].finished_at or now_utc
                wait = RETRY_AFTER * 2 ** (len(failed) - 1)
                if len(failed) >= MAX_ATTEMPTS or now > start + RETRY_UNTIL or last > now_utc - wait:
                    return None  # four failures end the day; so does noon, and each wait has to have gone by
            if not awake:
                return None  # the Mac is only stirring: a scan begun now would run into the next sleep
            busy = session.execute(select(Run.id).where(Run.status.in_(OPEN))).scalars().first()
            if busy is not None:
                return None
            preset = (
                session.execute(
                    select(RadarPreset).where(RadarPreset.scope == "industry").order_by(RadarPreset.sort_order)
                )
                .scalars()
                .first()
            )
            late = int((now - start).total_seconds() // 60)
            params = {
                "trigger": "scheduled",
                "day": day,
                "scheduled_for": iso(as_utc(start)),
                "late_minutes": late,
                "attempt": len(tried) + 1,
            }
            run = create_scan(
                session,
                scope="industry",
                question=preset.question if preset else FALLBACK_QUESTION,
                preset_id=preset.id if preset else None,
                time_range="week",
                params=params,
            )
            start_scan(self.services, run)
            self._awake = keep_awake()
            self._watching = run.id
            logger.info("scheduled scan %s started: due %s, %d minutes late", run.id, params["scheduled_for"], late)
            return run
        finally:
            session.close()

    def _properly_awake(self, now: datetime) -> bool:
        """Whether the look before this one came about a minute ago. Remembers this one either way.

        With the lid closed a Mac only stirs for some seconds every quarter of an hour, and a model call made
        then fails on a connection that died with the sleep or on a network that is not up. Two looks a minute
        apart cannot both fall into such a stir, so a scan starts on the second: a minute after the Mac is
        properly awake, and never into a sleep (ADR 0007).
        """
        previous, self._last_tick = self._last_tick, now
        return previous is not None and (now - previous).total_seconds() <= AWAKE_WITHIN * self.tick_seconds

    def _judge_official(self, session: Session, now: datetime) -> int:
        """Have the model judge what ``judge.unjudged_official`` holds. Returns how many it judged.

        Nothing is asked while a run is open: a scan judges what it collected itself. When the model cannot be
        reached, or leaves everything out, the next ask waits, and waits twice as long each time it happens
        again, so a model that stays silent costs a handful of calls and not one a minute.
        """
        if self.services.is_demo:
            return 0
        if self._judge_again_at is not None and now < self._judge_again_at:
            return 0
        rows: list[Any] = []
        try:
            busy = session.execute(select(Run.id).where(Run.status.in_(OPEN))).scalars().first()
            if busy is None:
                rows = judge.unjudged_official(session)
        except Exception:
            logger.exception("looking for articles from official sources failed")
            session.rollback()
        if not rows:
            self._judge_misses, self._judge_again_at = 0, None
            return 0
        judged = 0
        try:
            judged = judge.judge_items(self.services, session, rows).judged
        except Exception:
            logger.exception("judging the articles from official sources failed")
            session.rollback()
        if judged:
            self._judge_misses, self._judge_again_at = 0, None
            logger.info("the model judged %d article(s) from official sources", judged)
        else:
            wait = min(JUDGE_AGAIN_AFTER * 2**self._judge_misses, timedelta(hours=4))
            self._judge_misses += 1
            self._judge_again_at = now + wait
            logger.warning("the model judged no article from official sources; asking again in %s", wait)
        return judged

    def _synthesize_weekly(self, session: Session, now: datetime) -> Run | None:
        """Rewrite the 研究现状 of the tracking 课题 that is due (``synthesis.due_weekly``): a week after its
        last one, when its linked cards gained statements or a 过时 mark since. Returns the run or None.

        Under the same guards as the judge step: only when the Mac is properly awake, which ``tick`` has seen to;
        never while a run is open; not in demo mode. A synthesis that failed, or a look that could not find the
        due 课题, makes the next wait twice as long each time. And a 课题 whose synthesis failed within a day is
        passed over (``due_weekly``), so two failed starts in a row do not become a loop."""
        if self.services.is_demo:
            return None
        if self._synthesis_watching is not None:
            run = session.get(Run, self._synthesis_watching)
            if run is not None and run.status in OPEN:
                return None
            self._synthesis_watching = None
            if run is not None and run.status == "failed":
                self._wait_synthesis(now, "the weekly synthesis %s failed", run.id)
                return None
        if self._synthesis_again_at is not None and now < self._synthesis_again_at:
            return None
        try:
            busy = session.execute(select(Run.id).where(Run.status.in_(OPEN))).scalars().first()
            topic = None if busy is not None else synthesis.due_weekly(session, as_utc(now))
        except Exception:
            logger.exception("looking for a 课题 whose 研究现状 is due failed")
            session.rollback()
            self._wait_synthesis(now, "the look for a due 课题 failed")
            return None
        if topic is None:
            self._synthesis_misses, self._synthesis_again_at = 0, None
            return None
        try:
            run = synthesis.create_synthesis(session, topic, trigger="weekly")
            synthesis.start_synthesis(self.services, run)
        except Exception:
            logger.exception("starting the weekly synthesis of 课题 %s failed", topic.id)
            session.rollback()
            self._wait_synthesis(now, "starting the weekly synthesis of 课题 %s failed", topic.id)
            return None
        self._synthesis_watching = run.id
        self._synthesis_misses, self._synthesis_again_at = 0, None
        logger.info("weekly synthesis %s started for 课题 %s", run.id, topic.id)
        return run

    def _wait_synthesis(self, now: datetime, message: str, *args: Any) -> None:
        wait = min(SYNTHESIZE_AGAIN_AFTER * 2**self._synthesis_misses, timedelta(hours=4))
        self._synthesis_misses += 1
        self._synthesis_again_at = now + wait
        logger.warning(message + "; asking again in %s", *args, wait)

    def _report(self, session: Session) -> None:
        """Of the scheduled run this process started: end the keep-awake once it is over, and tell the user once."""
        if self._watching is None:
            return
        run = session.get(Run, self._watching)
        if run is not None and run.status in OPEN:
            return
        self._watching = None
        release(self._awake)
        self._awake = None
        if run is None:
            return
        if run.status == "completed":
            written = (run.result or {}).get("brief") or {}
            counts = written.get("counts") or {}
            # Told by what the tree gained: a day of nothing but background is a quiet day.
            if any(counts.get(kind) for kind in brief.NEWS):
                notify("每日扫描完成", brief_preview(written))
        elif run.status == "failed":
            notify("每日扫描没有完成", run.error or "原因见这次运行的记录")


def _attempts(session: Session, day: str, since: datetime) -> list[Run]:
    """The scheduled scans of one local day, oldest first. The day itself is kept on the run, so the
    window only has to be wide enough to hold it."""
    rows = session.execute(
        select(Run).where(Run.type == "radar", Run.created_at >= since - timedelta(days=3)).order_by(Run.created_at)
    ).scalars()
    return [
        run
        for run in rows
        if (run.params or {}).get("trigger") == "scheduled" and (run.params or {}).get("day") == day
    ]

"""The daily scan: when it starts, what happens after a sleep or a failure, and when the user hears of it."""

from __future__ import annotations

from datetime import datetime, time, timedelta, timezone
from types import SimpleNamespace
from typing import Any

import pytest
from sqlalchemy import select

from app.base.preferences import get_preferences, parse_clock, save_preferences
from app.base.utils import iso
from app.models import Preference, Run
from app.pipeline.scheduler import LEAD_MINUTES, Scheduler, as_utc, slot
from app.serializers import active_run, run_brief


def local(hour: int, minute: int = 0, days: int = 0, *, back: int = 0) -> datetime:
    """A local, aware time today (or ``days`` later), as the scheduler's clock returns them.

    ``back`` moves the whole thing into the past. A run is stamped with the real clock, and the scheduler looks
    back three days from the day it is on for the runs it tried, so a test that walks further ahead than that has
    to start in the past: anchored to the real date, its runs fell outside the window whenever the real time was
    before the slot, and a second scan was started on one day."""
    day = datetime.now().astimezone() - timedelta(days=back) + timedelta(days=days)
    return day.replace(hour=hour, minute=minute, second=0, microsecond=0)


class FakeJobs:
    def __init__(self) -> None:
        self.started: list[str] = []

    def submit(self, run_id: str, _job: Any) -> None:
        self.started.append(run_id)

    def shutdown(self) -> None:
        pass


@pytest.fixture
def rig(services, monkeypatch):
    notes: list[tuple[str, str]] = []
    monkeypatch.setattr("app.pipeline.scheduler.notify", lambda title, body: notes.append((title, body)) or True)
    monkeypatch.setattr("app.pipeline.scheduler.keep_awake", lambda: SimpleNamespace(terminate=lambda: None))
    services.jobs = FakeJobs()
    with services.db.session() as session:
        save_preferences(session, {"auto_scan": True, "daily_scan_by": "07:00"})
        session.commit()
    at = {"now": local(9, 12)}
    scheduler = Scheduler(services, clock=lambda: at["now"])
    scheduler._last_tick = at["now"]  # the look before each test's first came a moment ago: the Mac is awake
    return SimpleNamespace(services=services, jobs=services.jobs, notes=notes, at=at, scheduler=scheduler)


def settle(rig, run_id: str, status: str, *, minutes_ago: int = 0, result: dict | None = None) -> None:
    """End a run as if it finished ``minutes_ago`` on the scheduler's clock."""
    with rig.services.db.session() as session:
        run = session.get(Run, run_id)
        run.status, run.finished_at = status, as_utc(rig.at["now"]) - timedelta(minutes=minutes_ago)
        run.error = "模型限流" if status == "failed" else ""
        run.result = result or {}
        session.commit()


def wake(rig, when: datetime) -> None:
    """Move the clock as on a Mac that stayed awake: the look before the next one came a minute earlier."""
    rig.at["now"] = when
    rig.scheduler._last_tick = when - timedelta(minutes=1)


def test_the_scan_starts_half_an_hour_before_the_time_it_has_to_be_done_by(rig):
    rig.at["now"] = local(6, 29)
    assert rig.scheduler.tick() is None and rig.jobs.started == []

    rig.at["now"] = local(6, 30)
    run = rig.scheduler.tick()
    assert rig.jobs.started == [run.id] and run.status == "queued"
    assert run.params == {
        "trigger": "scheduled",
        "day": rig.at["now"].date().isoformat(),
        "scheduled_for": iso(as_utc(local(6, 30))),
        "late_minutes": 0,
        "attempt": 1,
    }
    assert run_brief(run)["trigger"] == "scheduled" and run_brief(run)["scheduled_for"] == run.params["scheduled_for"]
    with rig.services.db.session() as session:
        assert active_run(session.get(Run, run.id), None)["trigger"] == "scheduled"


def test_a_mac_that_was_asleep_gets_the_scan_a_minute_after_waking_and_never_in_a_stir(rig):
    rig.scheduler._last_tick = local(9, 12) - timedelta(minutes=16)  # the last look fell in a stir with the lid closed
    rig.at["now"] = local(9, 12)
    assert rig.scheduler.tick() is None and rig.jobs.started == []  # this one may be a stir too: 06:30 came and went

    rig.scheduler._last_tick = None  # the same for the first look of a process
    assert rig.scheduler.tick() is None and rig.jobs.started == []

    rig.at["now"] = local(9, 13)  # a second look a minute later: the Mac is properly awake
    run = rig.scheduler.tick()
    assert run is not None
    assert run.params["late_minutes"] == 2 * 60 + 43
    assert run.params["scheduled_for"] == iso(as_utc(local(6, 30)))


def test_a_day_has_one_scan_and_the_next_day_has_another(rig):
    rig.at["now"] = local(6, 30)
    first = rig.scheduler.tick()
    assert rig.scheduler.tick() is None  # still running: nothing else starts
    settle(rig, first.id, "completed", result={"delta": {"new": 0, "again": 3}})

    wake(rig, local(18, 0))
    assert rig.scheduler.tick() is None  # today's scan is done, however late it is
    wake(rig, local(6, 30, days=1))
    second = rig.scheduler.tick()
    assert second is not None and second.id != first.id
    assert rig.jobs.started == [first.id, second.id]


def test_a_scan_the_user_cancelled_is_not_started_again(rig):
    rig.at["now"] = local(6, 30)
    run = rig.scheduler.tick()
    settle(rig, run.id, "cancelled")
    rig.at["now"] = local(8, 0)
    assert rig.scheduler.tick() is None


def test_nothing_starts_while_another_run_is_open(rig):
    with rig.services.db.session() as session:
        session.add(Run(type="research", question="一个问题", status="running"))
        session.commit()
    rig.at["now"] = local(6, 30)
    assert rig.scheduler.tick() is None


def test_a_failed_scan_is_tried_again_after_fifteen_thirty_then_sixty_minutes(rig):
    rig.at["now"] = local(6, 30)
    first = rig.scheduler.tick()
    settle(rig, first.id, "failed")  # for example the network was not up yet after waking

    rig.at["now"] = local(6, 44)
    assert rig.scheduler.tick() is None  # too soon
    rig.at["now"] = local(6, 46)
    second = rig.scheduler.tick()
    assert second is not None and second.params["attempt"] == 2

    settle(rig, second.id, "failed")
    rig.at["now"] = local(7, 15)
    assert rig.scheduler.tick() is None  # the second wait is twice as long
    rig.at["now"] = local(7, 17)
    third = rig.scheduler.tick()
    assert third is not None and third.params["attempt"] == 3

    settle(rig, third.id, "failed")
    rig.at["now"] = local(8, 16)
    assert rig.scheduler.tick() is None  # and the third waits an hour
    rig.at["now"] = local(8, 18)
    fourth = rig.scheduler.tick()
    assert fourth is not None and fourth.params["attempt"] == 4

    settle(rig, fourth.id, "failed")
    rig.at["now"] = local(11, 0)
    assert rig.scheduler.tick() is None  # four failures end the day
    assert rig.jobs.started == [first.id, second.id, third.id, fourth.id]


def test_a_failed_scan_is_not_retried_once_the_morning_has_gone(rig):
    wake(rig, local(11, 0))  # the scan could not start before: the Mac was closed all morning
    first = rig.scheduler.tick()
    settle(rig, first.id, "failed")

    wake(rig, local(11, 20))  # its wait has gone by, and it is still before noon: tried again
    second = rig.scheduler.tick()
    assert second is not None and second.params["attempt"] == 2
    settle(rig, second.id, "failed")

    wake(rig, local(12, 10))
    third = rig.scheduler.tick()
    assert third is not None and third.params["attempt"] == 3
    settle(rig, third.id, "failed")

    wake(rig, local(13, 30))  # an hour has gone by since 12:10, but the morning has too: the reader's call now
    assert rig.scheduler.tick() is None and rig.jobs.started == [first.id, second.id, third.id]


def test_auto_scan_off_starts_nothing(rig):
    with rig.services.db.session() as session:
        save_preferences(session, {"auto_scan": False})
        session.commit()
    rig.at["now"] = local(9, 12)
    assert rig.scheduler.tick() is None


def test_the_time_it_has_to_be_done_by_can_be_changed(rig):
    with rig.services.db.session() as session:
        save_preferences(session, {"daily_scan_by": "7:30"})
        session.commit()

    rig.at["now"] = local(6, 59)  # half an hour before 07:30 is still ahead
    assert rig.scheduler.tick() is None
    rig.at["now"] = local(7, 0)
    run = rig.scheduler.tick()
    assert run is not None and run.params["scheduled_for"] == iso(as_utc(local(7, 0)))


def test_the_user_hears_of_the_scan_once_and_only_when_there_is_something_to_say(rig):
    rig.at["now"] = local(6, 30, back=4)  # four days back: the test walks five days, see `local`
    rig.scheduler._last_tick = rig.at["now"]
    quiet = rig.scheduler.tick()
    settle(rig, quiet.id, "completed", result={"brief": {"counts": {"background": 4}}})
    wake(rig, local(6, 31, back=4))
    assert rig.scheduler.tick() is None and rig.notes == []  # a day without news is a quiet day

    wake(rig, local(6, 30, days=1, back=4))
    news = rig.scheduler.tick()
    settle(rig, news.id, "completed", result={"brief": {"counts": {"card_new": 5, "background": 4}}})
    wake(rig, local(7, 5, days=1, back=4))
    assert rig.scheduler.tick() is None
    rig.at["now"] = local(7, 6, days=1, back=4)
    assert rig.scheduler.tick() is None  # told once, not on every tick
    assert rig.notes == [("每日扫描完成", "新增 5 张卡片。背景消息 4 条。")]

    # The daily brief is told by what the tree gained; a day of background alone is not told
    wake(rig, local(6, 30, days=2, back=4))
    grown = rig.scheduler.tick()
    counts = {"card_new": 2, "card_updated": 0, "case": 1, "stale": 3, "background": 7}
    settle(rig, grown.id, "completed", result={"brief": {"counts": counts}})
    rig.scheduler.tick()
    assert rig.notes[-1] == ("每日扫描完成", "新增 2 张卡片、记下 1 个实践案例、3 条知识点标为过时。背景消息 7 条。")

    wake(rig, local(6, 30, days=3, back=4))
    background = rig.scheduler.tick()
    settle(
        rig,
        background.id,
        "completed",
        result={"brief": {"counts": {"background": 9}}},
    )
    rig.scheduler.tick()
    assert len(rig.notes) == 2  # a day of background alone is not told

    wake(rig, local(6, 30, days=4, back=4))
    broken = rig.scheduler.tick()
    settle(rig, broken.id, "failed", minutes_ago=20)
    rig.scheduler.tick()
    assert rig.notes[-1] == ("每日扫描没有完成", "模型限流")


def test_a_clock_is_read_and_anything_else_is_none():
    assert parse_clock("07:30") == time(7, 30) and parse_clock(" 7:05 ") == time(7, 5)
    assert parse_clock("24:00") is None and parse_clock("07:60") is None
    assert parse_clock("") is None and parse_clock(None) is None and parse_clock("早上") is None


def test_a_time_that_is_not_a_clock_is_refused(services):
    with services.db.session() as session:
        with pytest.raises(ValueError, match="HH:MM"):
            save_preferences(session, {"daily_scan_by": "早上"})
        save_preferences(session, {"daily_scan_by": "7:05"})
        session.commit()
    with services.db.session() as session:
        assert session.execute(select(Preference).where(Preference.id == 1)).scalar_one() is not None
        assert get_preferences(session)["daily_scan_by"] == "07:05"


def test_the_slot_is_half_an_hour_before_the_local_time_and_kept_in_utc():
    shanghai = timezone(timedelta(hours=8))
    start, done = slot(datetime(2026, 12, 22, 9, 12, tzinfo=shanghai), time(7, 0))
    assert done - start == timedelta(minutes=LEAD_MINUTES)
    assert (start.hour, start.minute) == (6, 30)
    assert as_utc(start) == datetime(2026, 12, 21, 22, 30) and as_utc(start).tzinfo is None

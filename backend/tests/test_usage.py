"""Token accounting: every model call is one row booked to the task that made it, a run carries its
totals however it ended, and the status names what is running."""

from __future__ import annotations

import json
import threading
import time
from typing import Any

from sqlalchemy import select

from app.base.llm.base import LLMError, LLMResponse
from app.base.usage import token_counts
from app.models import ModelCall, Run
from tests.conftest import start_scan, wait_run
from tests.fixtures import ScriptedLLM, tool_step

QUESTION = "Agent Memory 有哪些新方法？"


def _calls(client) -> list[dict[str, Any]]:
    """The rows written so far. The ledger writes on a thread of its own, so wait for it first."""
    services = client.app.state.services
    assert services.usage.flush()
    with services.db.session() as session:
        rows = session.execute(select(ModelCall).order_by(ModelCall.created_at, ModelCall.id)).scalars()
        return [
            {
                "kind": row.kind,
                "run_id": row.run_id,
                "model": row.model,
                "tokens": (row.prompt_tokens, row.completion_tokens, row.total_tokens),
            }
            for row in rows
        ]


def _booked(client) -> list[tuple[str, str | None]]:
    return [(row["kind"], row["run_id"]) for row in _calls(client)]


def _tokens(detail: dict[str, Any]) -> tuple[int, int, int]:
    return detail["prompt_tokens"], detail["completion_tokens"], detail["total_tokens"]


def _final(messages) -> LLMResponse:
    brief = {"digest": "情景记忆成为主流路线 [1]", "highlights": [], "proposals": [], "gaps": ""}
    return LLMResponse(
        content=json.dumps(brief, ensure_ascii=False),
        usage={"prompt_tokens": 50, "completion_tokens": 30, "total_tokens": 80},
        model="scripted-model",
    )


def _analysis_step(messages):
    from tests.test_analysis import _analysis_step as step

    return step(messages)


def _intake_step(messages):
    from tests.test_analysis import _intake_step as step

    return step(messages)


def test_token_counts_reads_either_naming_and_sums_what_has_no_total():
    assert token_counts({"prompt_tokens": 3, "completion_tokens": 4, "total_tokens": 7}) == (3, 4, 7)
    assert token_counts({"input_tokens": 3, "output_tokens": 4}) == (3, 4, 7)
    assert token_counts({"total_tokens": 9}) == (0, 0, 9)
    assert token_counts(None) == (0, 0, 0)


def test_every_model_call_is_one_row_booked_to_its_task(make_client):
    model = ScriptedLLM([tool_step("search_papers", "c1", query="agent memory"), _final, _intake_step, _analysis_step])
    with make_client(model) as (client, _):
        run_id = start_scan(client, **{"question": QUESTION, "time_range": "week"})["id"]
        assert wait_run(client, run_id)["status"] == "completed"
        detail = client.get(f"/api/runs/{run_id}").json()
        # two calls to plan the scan and write the brief, one to judge what was collected, one batch of
        # per-item analysis and one extraction per first-hand article, then the round of tidying that follows
        # the extraction: all on the run
        assert _tokens(detail) == (150, 50, 700)
        extracted = detail["stats"]["items"]  # every collected item was judged a first-hand article above
        booked = _booked(client)
        assert booked[: 4 + extracted] == [("radar", run_id), ("radar", run_id)] + [("analysis", run_id)] * (
            2 + extracted
        )
        assert booked[4 + extracted :] and set(booked[4 + extracted :]) == {("analysis", run_id)}
        rows = _calls(client)
        assert [row["tokens"] for row in rows[:2]] == [(100, 20, 120), (50, 30, 80)]
        assert rows[2]["tokens"] == (0, 0, 0) and rows[3]["tokens"] == (0, 0, 500)  # the judgement, the analysis
        assert all(row["tokens"] == (0, 0, 0) for row in rows[4:])  # the extractions and the tidying
        assert rows[1]["model"] == "scripted-model"
        assert client.get("/api/radar/runs").json()["runs"][0]["total_tokens"] == 700

        # work asked for from a page is booked to its kind, with no run to belong to: judging the item,
        # analysing it and taking its points are three calls
        tidying = len(_booked(client)) - 4 - extracted  # what the round after the extraction asked
        model.steps.extend(
            [_intake_step, _analysis_step, LLMResponse(content="## 讲解 [1]"), LLMResponse(content="回答 [1]")]
        )
        item_id = client.post(
            "/api/items/from-url", json={"url": "https://blog.example.com/agent-memory", "analyze": False}
        ).json()["id"]
        assert client.post(f"/api/items/{item_id}/analyze").json()["analysis_status"] == "done"
        client.post(f"/api/items/{item_id}/explainer", json={})
        client.post(f"/api/items/{item_id}/tutor/messages", json={"content": "它的记忆机制是什么？"})
        assert _booked(client)[4 + extracted + tidying :] == [
            ("analysis", None),
            ("analysis", None),
            ("analysis", None),
            ("explainer", None),
            ("tutor", None),
        ]


def test_a_run_that_fails_is_still_charged_for_what_it_spent(make_client):
    class FailingAfterOneCall(ScriptedLLM):
        def chat(self, messages, **kwargs):
            if self.calls:
                raise LLMError("模型服务响应超时")
            return super().chat(messages, **kwargs)

    with make_client(FailingAfterOneCall([tool_step("search_papers", "c1", query="agent memory")])) as (client, _):
        run_id = start_scan(client, **{"question": QUESTION})["id"]
        assert wait_run(client, run_id)["status"] == "failed"
        assert _tokens(client.get(f"/api/runs/{run_id}").json()) == (100, 20, 120)
        assert _booked(client) == [("radar", run_id)]


def test_the_status_names_what_is_running(make_client):
    release = threading.Event()

    def slow_step(messages):
        release.wait(10)
        return tool_step("read_page", "c2", url="https://arxiv.org/abs/2401.00001")

    model = ScriptedLLM([tool_step("search_papers", "c1", query="agent memory"), slow_step])
    with make_client(model) as (client, scripted):
        assert client.get("/api/system/status").json()["active_runs"] == []
        run_id = start_scan(client, **{"question": QUESTION})["id"]
        try:
            deadline = time.time() + 10
            while len(scripted.calls) < 2 and time.time() < deadline:  # held on its 2nd call, after the first search
                time.sleep(0.02)
            active = client.get("/api/system/status").json()["active_runs"]
            assert len(scripted.calls) == 2
            assert [(run["id"], run["type"], run["question"], run["status"]) for run in active] == [
                (run_id, "radar", QUESTION, "running")
            ]
            assert active[0]["started_at"] and "检索" in active[0]["last_event"]["message"]
            client.post(f"/api/runs/{run_id}/cancel")
        finally:
            release.set()  # let the scan end, also when an assertion above failed
        assert wait_run(client, run_id)["status"] == "cancelled"
        assert client.get("/api/system/status").json()["active_runs"] == []
        # cancelled between two calls: both are on the run
        assert _tokens(client.get(f"/api/runs/{run_id}").json()) == (200, 40, 240)


def test_a_row_waits_for_the_write_lock_instead_of_blocking_the_caller(services):
    ledger = services.usage
    holder = services.db.session()  # what a run's session looks like while it waits on its analysis batches
    try:
        holder.add(Run(type="radar", question="takes the write lock"))
        holder.flush()
        started = time.monotonic()
        ledger.record(
            LLMResponse(content="x", usage={"prompt_tokens": 7, "completion_tokens": 3}), latency_ms=1, scope=None
        )
        assert time.monotonic() - started < 1  # queued, not written: the lock is taken
        assert ledger.flush(0.5) is False
        holder.commit()
        assert ledger.flush(10) is True
    finally:
        holder.close()
    with services.db.session() as session:
        rows = session.execute(select(ModelCall)).scalars().all()
    assert [(row.kind, row.prompt_tokens, row.completion_tokens, row.total_tokens) for row in rows] == [
        ("other", 7, 3, 10)  # no scope: still a call the account has to show
    ]


def test_closing_the_ledger_writes_what_was_queued_and_drops_what_comes_after(services):
    ledger = services.usage
    ledger.record(LLMResponse(content="a", usage={"total_tokens": 1}), latency_ms=0, scope=None)
    ledger.close()
    ledger.record(LLMResponse(content="b", usage={"total_tokens": 2}), latency_ms=0, scope=None)
    with services.db.session() as session:
        assert session.execute(select(ModelCall.total_tokens)).scalars().all() == [1]

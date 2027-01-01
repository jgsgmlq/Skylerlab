"""「重试」 of a failed run as a new run, and 「导入成稿」 as a run the task panel follows."""

from __future__ import annotations

from app.models import Deck, Run
from app.pipeline.seed import seed
from tests.conftest import wait_run
from tests.fixtures import ScriptedLLM
from tests.test_docs import ANSWER, TEXT, URL, _answer


def _failed(session, **fields) -> Run:
    run = Run(status="failed", error="模型调用失败", **fields)
    session.add(run)
    session.commit()
    return run


def test_a_failed_report_is_run_again_with_the_same_question_and_depth(client):
    session = client.app.state.services.db.session()
    seed(session)
    old = _failed(session, type="research", question="Agent Memory 有哪些新方法？", depth="quick", params={"hints": ""})
    new = client.post(f"/api/runs/{old.id}/retry")
    assert new.status_code == 202, new.text
    again = new.json()["run"]
    assert again["id"] != old.id and again["status"] == "queued"
    assert again["type"] == "research" and again["question"] == old.question and again["depth"] == "quick"
    done = wait_run(client, again["id"])
    assert done["status"] == "completed"


def test_a_failed_dig_goes_on_from_its_topic_and_a_daily_scan_is_not_retried_by_hand(client):
    session = client.app.state.services.db.session()
    seed(session)
    topic = client.post("/api/research-topics", json={"question": "怎么评 Agent 的记忆？"}).json()["topic"]
    dig = _failed(
        session,
        type="radar",
        scope="agent",
        question=topic["question"],
        topic_id=topic["id"],
        depth="standard",
        time_range="week",
    )
    again = client.post(f"/api/runs/{dig.id}/retry").json()["run"]
    assert again["type"] == "radar" and again["scope"] == "agent" and again["topic_id"] == topic["id"]
    assert wait_run(client, again["id"])["status"] == "completed"
    # the daily scan is the scheduler's to run again (ADR 0009); a run that did not fail is not retried either
    daily = _failed(session, type="radar", scope="industry", question="AI 行业技术雷达", time_range="week")
    refused = client.post(f"/api/runs/{daily.id}/retry")
    assert refused.status_code == 400 and "日程" in refused.json()["detail"]
    fine = _failed(session, type="research", question="好的那次？", depth="quick")
    fine.status = "completed"
    session.commit()
    assert client.post(f"/api/runs/{fine.id}/retry").status_code == 400
    assert client.post("/api/runs/nope/retry").status_code == 404
    orphan = _failed(session, type="synthesis", question="研究现状", topic_id=None)
    assert client.post(f"/api/runs/{orphan.id}/retry").status_code == 400  # a 研究现状 with no 课题


def test_a_document_is_imported_as_a_run_the_panel_follows(make_client):
    model = ScriptedLLM([_answer(ANSWER) for _ in range(12)])
    model.script_extraction = True  # the readings take the scripted steps
    with make_client(model) as (client, _):
        assert client.post("/api/kb/docs", json={"markdown": "# 太短\n\n只有一句。"}).status_code == 422
        body = {"markdown": TEXT, "url": URL, "edition": "第二版"}
        started = client.post("/api/kb/docs", json=body)
        assert started.status_code == 202, started.text
        run = started.json()["run"]
        assert run["type"] == "import" and run["status"] == "queued" and run["question"] == "怎么做好评测-示例"
        wait_run(client, run["id"], timeout=60)
        done = client.get(f"/api/runs/{run['id']}").json()
        assert done["status"] == "completed", done
        doc_id = done["result"]["doc_id"]
        assert done["result"]["points"] >= 1 and done["result"]["failed"] == 0
        docs = client.get("/api/kb/docs").json()["docs"]
        assert [d["id"] for d in docs] == [doc_id] and docs[0]["title"] == "怎么做好评测-示例"
        assert docs[0]["edition"] == "第二版" and docs[0]["url"] == URL
        assert "知识点" in client.get(f"/api/runs/{run['id']}/events").json()["events"][-1]["message"]
        # the panel lists it with the other runs, and by its own type
        assert [r["id"] for r in client.get("/api/runs", params={"type": "import"}).json()["runs"]] == [run["id"]]
        # the same address again is read again in place, not made a second 成稿
        again = client.post("/api/kb/docs", json={**body, "edition": "第三版"}).json()["run"]
        wait_run(client, again["id"], timeout=60)
        second = client.get(f"/api/runs/{again['id']}").json()
        assert second["status"] == "completed" and second["result"]["doc_id"] == doc_id
        assert len(client.get("/api/kb/docs").json()["docs"]) == 1


def test_a_failed_page_of_a_deck_is_made_again_in_its_place(make_client, tmp_path):
    from app.services.slides import pipeline
    from tests.test_slides import sample_template, upload

    with make_client(None) as (client, _services):  # the demo model makes the page again
        deck = upload(client, sample_template(tmp_path / "t.pptx"), "培训模板.pptx")
        session = client.app.state.services.db.session()
        try:
            run, slide = pipeline.request_slide(session, session.get(Deck, deck["id"]), question="记忆怎么分层？")
            run.status, run.error = "failed", "模型没答应"
            slide.status = "failed"
            session.commit()
            failed, slide_id, deck_id = run.id, slide.id, deck["id"]
        finally:
            session.commit()
            session.close()

        again = client.post(f"/api/runs/{failed}/retry")

        assert again.status_code == 202, again.text
        new = again.json()["run"]
        assert new["type"] == "slide" and new["question"] == "记忆怎么分层？" and new["id"] != failed
        assert wait_run(client, new["id"], timeout=90)["status"] == "completed"
        pages = client.get(f"/api/slides/decks/{deck_id}").json()["slides"]
        assert len(pages) == 1 and pages[0]["id"] == slide_id and pages[0]["run_id"] == new["id"]  # the same place

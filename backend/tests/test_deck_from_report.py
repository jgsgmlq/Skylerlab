"""「做成演示」: the page plan cut from a report, and a deck made from it on a template, one run a page."""

from __future__ import annotations

import json
from pathlib import Path

from app.models import Run
from tests.conftest import wait_run
from tests.test_slides import sample_template, upload

REPORT = """# Agent Memory 的做法

研究的问题是哪几种记忆做法已经落地。

## 1 先把记忆分层

短期记忆放上下文，长期记忆放库，检索时再取回。
分层之后每层有自己的淘汰规则。

## 2 记忆写成可寻址的分页

MemGPT 把记忆当作分页存储，按需换入换出。
这一点在两篇一手文章里都见到。

### 2.1 换页的代价

换页多时延迟上升，实测高 18%。

## 参考来源

- [1] MemGPT paper
- [2] Letta blog

## 3 局限

实测多在短任务上，长任务证据少。
"""


def _report(session, **over) -> Run:
    fields = {
        "type": "research",
        "question": "Agent Memory 有哪些新方法？",
        "depth": "standard",
        "status": "completed",
        "report_md": REPORT,
    }
    fields.update(over)
    run = Run(**fields)
    session.add(run)
    session.commit()
    return run


def test_the_plan_is_cut_from_the_sections_of_a_report(client, tmp_path: Path):
    session = client.app.state.services.db.session()
    run = _report(session)
    template = upload(client, sample_template(tmp_path / "t.pptx"), "培训模板.pptx")
    plan = client.get(f"/api/slides/decks/plan/{run.id}").json()
    assert plan["title"] == "Agent Memory 的做法"
    assert [p["question"] for p in plan["pages"]] == [
        "1 先把记忆分层",
        "2 记忆写成可寻址的分页",
        "2.1 换页的代价",
        "3 局限",
    ]  # the reference list is not a page
    assert plan["pages"][0]["instruction"].startswith("按报告《Agent Memory 的做法》这一节写的内容讲：短期记忆放上下文")
    assert plan["pages"][0]["chars"] == len(
        "短期记忆放上下文，长期记忆放库，检索时再取回。\n分层之后每层有自己的淘汰规则。"
    )
    assert plan["templates"] == [{"deck_id": template["id"], "name": "培训模板.pptx", "ratio": "4:3"}]
    # a report not written yet has no plan; nothing that is not a report either
    assert client.get(f"/api/slides/decks/plan/{_report(session, status='running').id}").status_code == 400
    assert client.get("/api/slides/decks/plan/nope").status_code == 404
    flat = _report(session, report_md="只有一段话，没有节。\n\n也没有标题。")
    one = client.get(f"/api/slides/decks/plan/{flat.id}").json()
    assert [p["question"] for p in one["pages"]] == ["Agent Memory 有哪些新方法？"]


def test_a_deck_is_made_from_the_report_on_a_kept_template(client, tmp_path: Path):
    session = client.app.state.services.db.session()
    run = _report(session)
    template = upload(client, sample_template(tmp_path / "t.pptx"), "培训模板.pptx")
    plan = client.get(f"/api/slides/decks/plan/{run.id}").json()
    pages = [plan["pages"][0], plan["pages"][3]]

    started = client.post(
        "/api/slides/decks/from-report",
        data={"report_id": run.id, "pages": json.dumps(pages, ensure_ascii=False), "template_deck_id": template["id"]},
    )
    assert started.status_code == 202, started.text
    body = started.json()
    deck, made = body["deck"], body["runs"]
    assert deck["title"] == "Agent Memory 的做法 · 演示" and deck["template_name"] == "培训模板.pptx"
    assert len(deck["slides"]) == 2 and len(made) == 2  # both started at once (in demo mode one may already be done)
    assert all(r["type"] == "slide" for r in made)
    assert made[0]["question"] == "1 先把记忆分层" and made[1]["question"] == "3 局限"
    for new in made:
        assert wait_run(client, new["id"], timeout=90)["status"] == "completed"
    pages_now = client.get(f"/api/slides/decks/{deck['id']}").json()["slides"]
    assert [s["status"] for s in pages_now] == ["completed", "completed"]
    assert all(s["spec"].get("title") for s in pages_now)
    assert client.get("/api/slides/decks").json()["decks"][0]["id"] == deck["id"]  # the newest deck first
    # what the route refuses: no template, no page, no report, a broken plan
    form = {"report_id": run.id, "pages": json.dumps(pages, ensure_ascii=False)}
    assert client.post("/api/slides/decks/from-report", data=form).status_code == 400
    assert (
        client.post(
            "/api/slides/decks/from-report",
            data={**form, "template_deck_id": template["id"], "pages": json.dumps([{"question": "x"}])},
        ).status_code
        == 400
    )
    assert (
        client.post(
            "/api/slides/decks/from-report",
            data={**form, "pages": "not json", "template_deck_id": template["id"]},
        ).status_code
        == 400
    )
    assert (
        client.post(
            "/api/slides/decks/from-report",
            data={**form, "template_deck_id": "nope"},
        ).status_code
        == 404
    )
    missing = client.post(
        "/api/slides/decks/from-report",
        data={"report_id": "nope", "pages": json.dumps(pages, ensure_ascii=False), "template_deck_id": template["id"]},
    )
    assert missing.status_code == 404


def test_an_uploaded_file_can_be_the_template_too(client, tmp_path: Path):
    session = client.app.state.services.db.session()
    run = _report(session)
    data = sample_template(tmp_path / "u.pptx")
    started = client.post(
        "/api/slides/decks/from-report",
        data={"report_id": run.id, "pages": '[{"question": "1 先把记忆分层", "instruction": ""}]', "title": "给演讲的"},
        files={
            "file": ("新模板.pptx", data, "application/vnd.openxmlformats-officedocument.presentationml.presentation")
        },
    )
    assert started.status_code == 202, started.text
    deck = started.json()["deck"]
    assert deck["title"] == "给演讲的" and deck["template_name"] == "新模板.pptx" and len(deck["slides"]) == 1

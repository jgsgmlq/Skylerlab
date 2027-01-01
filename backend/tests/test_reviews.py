"""「回顾」: the records of a period read into numbers and entries, the article written from them with every
citation a link to a real entry, and a failed one written again."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

import pytest

from app.llm.base import LLMResponse
from app.models import Item, KbDoc, KbNode, KbPoint, Lead, Run
from app.models_topics import ResearchTopic
from app.services import reviews
from app.utils import utcnow
from tests.conftest import wait_run
from tests.fixtures import ScriptedLLM

ISSUE_TITLE = "两个新工具：语音建模与远程控 agent"


def _records(session: Any, now: Any) -> dict[str, Any]:
    """What a month of using the Hub leaves behind: an issue, a starred article, cards, a lead, a 课题, a report
    and a 成稿 in the last days; one issue from before the period; one review that failed."""
    branch = KbNode(kind="branch", name="记忆", focus="搭建")
    session.add(branch)
    session.flush()
    card = KbNode(kind="card", name="Agent 记忆分层", parent_id=branch.id, focus="搭建", card_kind="concept")
    bare = KbNode(kind="card", name="记忆的淘汰策略", parent_id=branch.id, focus="搭建", card_kind="concept")
    session.add_all([card, bare])
    session.flush()  # the cards' ids are handed out here
    session.add(KbPoint(node_id=card.id, facet="principle", text="短期记忆放上下文，长期记忆放库。", origin="reader"))
    session.add(
        KbPoint(
            node_id=card.id,
            facet="practice",
            text="早期把整段对话都塞进提示词。",
            stale_by="run-old",
            stale_why="新版本改成了分页存储",
        )
    )
    issue = Run(
        type="radar",
        scope="agent",
        question="这一期",
        status="completed",
        created_at=now - timedelta(days=1),
        started_at=now - timedelta(days=1),
        finished_at=now - timedelta(days=1),
        result={
            "brief": {
                "article": {"title": ISSUE_TITLE, "lead": "语音建模成了产品的一部分。"},
                "lines": [{"kind": "new", "text": "两个工具都把语音当作第一入口。"}],
            }
        },
    )
    old_issue = Run(
        type="radar",
        scope="industry",
        question="很久的一期",
        status="completed",
        created_at=now - timedelta(days=40),
        started_at=now - timedelta(days=40),
        finished_at=now - timedelta(days=40),
        result={"brief": {"article": {"title": "四十天前的一期"}, "lines": []}},
    )
    report = Run(
        type="research",
        question="Agent Memory 有哪些新方法？",
        status="completed",
        created_at=now - timedelta(days=3),
        started_at=now - timedelta(days=3),
        finished_at=now - timedelta(days=3),
        report_md="# Agent Memory 的做法\n\n分层，分页。",
    )
    failed = Run(type="review", status="failed", question="近 7 天的学习回顾", params={"days": 7}, error="模型没答应")
    session.add_all([issue, old_issue, report, failed])
    session.add(
        Item(
            url="https://example.com/memgpt",
            url_key="https://example.com/memgpt",
            title="MemGPT 把记忆分层",
            source_name="Example",
            publisher="Example",
            fetched_at=now - timedelta(days=2),
            published_at=now - timedelta(days=2),
            starred=True,
            user_note="关键一篇",
        )
    )
    session.add(
        Item(
            url="https://example.com/plain",
            url_key="https://example.com/plain",
            title="一篇普通的",
            fetched_at=now - timedelta(days=2),
        )
    )
    session.add(Lead(title="记忆的分页存储", status="new", created_at=now - timedelta(days=1)))
    session.add(
        ResearchTopic(
            question="Agent 记忆有哪些做法",
            why="为了评审",
            status="tracking",
            created_at=now - timedelta(days=5),
            updated_at=now - timedelta(days=1),
        )
    )
    session.add(KbDoc(title="怎么做好评测", url="", edition="", chars=5000, imported_at=now - timedelta(days=2)))
    session.commit()
    return {"issue": issue, "card": card, "bare": bare, "report": report, "failed": failed}


def test_the_records_of_a_period_become_numbers_and_numbered_entries(client):
    session = client.app.state.services.db.session()
    try:
        rows = _records(session, utcnow())
        material = reviews.collect(session, days=30, now=utcnow())
    finally:
        session.close()

    entries = material["entries"]
    titles = [e["title"] for e in entries]
    assert {"期", "资料", "卡", "报告", "成稿", "课题"} <= {e["kind"] for e in entries}
    assert titles[0] == ISSUE_TITLE and entries[0]["href"] == f"#/exp/issue/{rows['issue'].id}"
    assert "四十天前的一期" not in titles  # outside the period
    starred = next(e for e in entries if e["title"] == "MemGPT 把记忆分层")
    assert starred["href"].startswith("#/lib/item/") and "★ 星标" in starred["note"]
    assert "笔记：关键一篇" in starred["note"]
    assert any(e["title"] == rows["card"].name and "我沉淀的句子：短期记忆放上下文" in e["note"] for e in entries)
    assert any(e["title"] == rows["card"].name and "依据已过时：新版本改成了分页存储" in e["note"] for e in entries)
    assert any(e["title"] == rows["bare"].name and e["note"] == "没有知识点" for e in entries)
    report = next(e for e in entries if e["kind"] == "报告")
    assert report["title"] == "Agent Memory 有哪些新方法？" and report["href"] == f"#/studio/report/{rows['report'].id}"
    topic = next(e for e in entries if e["kind"] == "课题")
    assert topic["title"] == "Agent 记忆有哪些做法" and topic["note"] == "在跟着"
    lines = dict(material["lines"])
    assert lines["扫描与简报"] == "扫了 1 次，完成 1 次，写成文章 1 篇。"
    assert "这段时间进了 2 条" in lines["资料库"]
    assert "没有知识点的卡 1 张，依据已过时的知识点 1 条" in lines["知识树"]
    assert lines["线索"] == "提出 1 条，其中 1 条还没处理。"
    assert "报告 1 份" in lines["研究与成果"] and "导入成稿 1 篇" in lines["研究与成果"]
    assert "星标 1 条" in lines["我的"] and "沉淀的句子 1 句" in lines["我的"]
    assert "线索：记忆的分页存储" in material["notes"]
    prompt = reviews.user_prompt(material)
    assert "时间范围：近 30 天" in prompt and "[1] 期 · 简报 · " in prompt and "三、没有编号" in prompt
    with pytest.raises(ValueError):
        reviews.collect(session, days=15)


def test_a_review_is_written_from_them_and_kept_per_range(client):
    session = client.app.state.services.db.session()
    try:
        rows = _records(session, utcnow())
    finally:
        session.close()

    started = client.post("/api/reviews", json={"days": 7})

    assert started.status_code == 202, started.text
    run = started.json()["run"]
    assert run["type"] == "review" and run["question"] == "近 7 天的学习回顾" and run["status"] == "queued"
    assert wait_run(client, run["id"], timeout=60)["status"] == "completed"
    listed = client.get("/api/reviews", params={"days": 7}).json()
    latest = listed["latest"]
    assert latest["id"] == run["id"] and latest["days"] == 7 and latest["mode"] == "demo"
    assert "## 这段时间发生了什么" in latest["md"]
    assert f"[1](#/exp/issue/{rows['issue'].id})" in latest["md"] and latest["cited"] >= 1
    assert "## 引用" in latest["md"] and ISSUE_TITLE in latest["md"].split("## 引用")[1]
    assert [r["id"] for r in listed["reviews"]] == [run["id"]]
    assert client.get("/api/reviews", params={"days": 30}).json()["latest"] is None  # each range keeps its own
    assert client.get("/api/runs", params={"type": "review"}).json()["runs"][0]["id"] == run["id"]
    material = client.get("/api/reviews/material", params={"days": 7}).json()
    assert material["days"] == 7 and material["entries"] >= 6 and material["lines"][0]["label"] == "扫描与简报"
    assert client.get("/api/reviews/material", params={"days": 12}).status_code == 400
    assert client.post("/api/reviews", json={"days": 15}).status_code == 400


def test_the_article_cites_entries_as_links_and_a_number_never_handed_out_is_dropped(make_client):
    text = (
        "## 这段时间发生了什么\n\n语音建模成了产品的一部分 [1]。\n\n"
        "## 你做了什么\n\n读了 MemGPT 那篇 [2, 3]。\n\n"
        "## 树上长出了什么，哪里还空\n\n淘汰策略那张卡还空着 [7]。\n\n"
        "## 接下来值得做的三件事\n\n1. 给空卡补一条 [99]，再读一期 [1]。\n"
    )
    model = ScriptedLLM([LLMResponse(content=text, usage={"prompt_tokens": 1500, "completion_tokens": 900})])
    seen: dict[str, Any] = {}
    original = model.chat

    def chat(messages: Any, **kwargs: Any) -> Any:
        seen.update(kwargs)
        return original(messages, **kwargs)

    model.chat = chat  # type: ignore[method-assign]
    with make_client(model) as (client, _services):
        session = client.app.state.services.db.session()
        try:
            _records(session, utcnow())
            href = {e["n"]: e["href"] for e in reviews.collect(session, days=7)["entries"]}
        finally:
            session.close()
        run = client.post("/api/reviews", json={"days": 7}).json()["run"]
        assert wait_run(client, run["id"], timeout=60)["status"] == "completed"

        latest = client.get("/api/reviews", params={"days": 7}).json()["latest"]

        assert seen["extra_body"] == {"thinking": {"type": "disabled"}}
        assert seen["max_tokens"] == reviews.MAX_TOKENS
        prompt = model.calls[0]["messages"][-1]["content"]
        assert "二、可引用的记录" in prompt and "[3] 资料" in prompt and "[7] 卡" in prompt
        md = latest["md"]
        assert f"一部分 [1]({href[1]})。" in md
        assert f"那篇 [2]({href[2]})[3]({href[3]})。" in md  # [2, 3] became two links
        assert "[99]" not in md and f"再读一期 [1]({href[1]})" in md  # 99 was never handed out
        assert latest["cited"] == 4 and latest["dropped"] == 1
        assert md.count("## 引用") == 1
        assert f"- [1]({href[1]}) {ISSUE_TITLE}" in md and f"- [7]({href[7]}) Agent 记忆分层" in md
        assert latest["total_tokens"] == 2400 and latest["mode"] == "live"
        # what the model wrote beyond the bound is cut at a paragraph; nothing written is a failure with a reason
        one = {"entries": [{"n": 1, "kind": "期", "title": "t", "href": "h", "when": "", "note": ""}]}
        long = reviews.finalise("## 这段时间发生了什么\n\n" + ("很长的段落。\n\n" * 3000) + "[1]", one)
        assert len(long[0]) <= reviews.REVIEW_CHARS + 400 and long[1] == 1
        with pytest.raises(ValueError):
            reviews.finalise("", one)


def test_a_failed_review_is_written_again_for_its_days(client):
    session = client.app.state.services.db.session()
    try:
        rows = _records(session, utcnow())
        failed = rows["failed"].id
    finally:
        session.close()

    again = client.post(f"/api/runs/{failed}/retry")

    assert again.status_code == 202, again.text
    run = again.json()["run"]
    assert run["type"] == "review" and run["question"] == "近 7 天的学习回顾" and run["id"] != failed
    assert wait_run(client, run["id"], timeout=60)["status"] == "completed"
    assert client.get("/api/reviews", params={"days": 7}).json()["latest"]["id"] == run["id"]
    # one at a time: a second review is refused while one is queued or running
    queued = Run(type="review", status="queued", question="近 7 天的学习回顾", params={"days": 7})
    session = client.app.state.services.db.session()
    try:
        session.add(queued)
        session.commit()
        refused = client.post("/api/reviews", json={"days": 7})
        assert refused.status_code == 400 and "等它写完" in refused.json()["detail"]
    finally:
        session.delete(queued)
        session.commit()
        session.close()

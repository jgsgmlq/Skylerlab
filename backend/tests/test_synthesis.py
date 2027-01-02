"""研究现状 (ADR 0013, plan 5.4): built from the 课题's evidence, checked, written as a version, and carried on
by the next one under the reader's word. The model is a scripted double; nothing touches the network."""

from __future__ import annotations

import json
from datetime import timedelta
from types import SimpleNamespace
from typing import Any

from sqlalchemy import select, update

from app.base.llm.base import LLMError, LLMResponse
from app.base.preferences import save_preferences
from app.base.utils import utcnow
from app.collect.prompts import RADAR_SYSTEM
from app.models import (
    Item,
    ItemAnalysis,
    ItemContent,
    KbCase,
    KbDoc,
    KbDocPlace,
    KbDocSection,
    KbNode,
    KbPoint,
    ModelCall,
    ResearchTopic,
    Run,
    TopicClaim,
    TopicClaimEvidence,
    TopicNote,
    TopicVersion,
    kb_case_cards,
    topic_cards,
)
from app.pipeline.scheduler import Scheduler, as_utc
from app.research import synthesis
from app.research.prompts import RESEARCH_SYSTEM, TOPIC_SYNTHESIS_SYSTEM
from tests.conftest import wait_run
from tests.fixtures import ScriptedLLM, analysis_data, tool_step
from tests.test_analysis import _analysis_step, _intake_step
from tests.test_kb import _live
from tests.test_scheduler import FakeJobs, local

QUESTION = "Agent 记忆该怎么评测？"
A, B, C, D = (
    "让评审比较两份输出更稳。",
    "多数投票不再更准。",
    "旧模型在长程任务上不到一半成功率。",
    "星标越多质量越好。",
)
A2 = "情景记忆按场景存取经验。"


# -- what a 课题 and its evidence look like ----------------------------------------------------
def _topic(session, question: str = QUESTION, **fields: Any) -> ResearchTopic:
    topic = ResearchTopic(question=question, **fields)
    session.add(topic)
    session.flush()
    return topic


def _item(
    session,
    title: str,
    *,
    days: int = 1,
    fulltext: bool = False,
    snippet: str = "",
    summary: str = "",
    text: str = "",
) -> Item:
    """An item as it stands after a run read it: judged first-hand, with its snippet, its analysis and, when the
    page was read, its full text."""
    address = f"https://acme.example.com/{title}"
    item = Item(
        url=address,
        url_key=address,
        title=title,
        source_name="Acme Engineering",
        source_type="blog",
        snippet=snippet,
        published_at=utcnow() - timedelta(days=days),
        content_status="fulltext" if fulltext else "snippet",
        first_hand=True,
    )
    session.add(item)
    session.flush()
    if summary:
        item.analysis = ItemAnalysis(item_id=item.id, analyzer="llm", data=analysis_data(summary=summary))
    if text:
        session.add(ItemContent(item_id=item.id, text=text, char_count=len(text), status="ok"))
    session.flush()
    return item


def _card(session, name: str = "LLM-as-judge") -> KbNode:
    card = KbNode(name=name, kind="card", card_kind="method", focus="eval", status="active")
    session.add(card)
    session.flush()
    return card


def _link(session, topic: ResearchTopic, card: KbNode) -> None:
    session.execute(topic_cards.insert().values(topic_id=topic.id, node_id=card.id, added_by="reader"))


def _point(session, card: KbNode, text: str, *, item: Item | None = None, quote: str = "") -> KbPoint:
    point = KbPoint(
        node_id=card.id,
        facet="principle",
        text=text,
        quote=quote or f"{text} 的原话",
        item_id=item.id if item else None,
    )
    session.add(point)
    session.flush()
    return point


def _doc_point(session, card: KbNode, text: str, *, title: str = "怎么做好评测", number: str = "1.1") -> KbPoint:
    """A statement a 成稿 makes: no article of its own, read from one of its sections."""
    doc = KbDoc(title=title, dated_at=utcnow() - timedelta(days=10))
    session.add(doc)
    session.flush()
    section = KbDocSection(doc_id=doc.id, number=number, title="用评审模型", level=3, sort_order=1)
    session.add(section)
    session.flush()
    point = KbPoint(node_id=card.id, facet="principle", text=text, quote="让评审比较两份输出", state="single")
    session.add(point)
    session.flush()
    session.add(KbDocPlace(point_id=point.id, doc_id=doc.id, section_id=section.id, quote="让评审比较两份输出"))
    session.flush()
    return point


def _case(
    session, team: str, title: str, item: Item | None = None, lines: tuple[str, ...] = ("一致率 0.81",)
) -> KbCase:
    case = KbCase(team=team, title=title, item_id=item.id if item else None, published_at=utcnow() - timedelta(days=2))
    session.add(case)
    session.flush()
    for text in lines:
        session.add(
            KbPoint(case_id=case.id, facet="results", text=text, item_id=item.id if item else None, state="single")
        )
    session.flush()
    return case


def _use_case(session, case: KbCase, card: KbNode) -> None:
    """A case recorded from what a card is about (kb_case_cards)."""
    session.execute(kb_case_cards.insert().values(case_id=case.id, node_id=card.id))


def _dig(
    session, topic: ResearchTopic, cited: list[Item], *, days: int = 1, tokens: int = 1200, minutes: float = 9.0
) -> Run:
    """A finished dig of the 课题 that cited ``cited``."""
    when = utcnow() - timedelta(days=days)
    run = Run(
        type="radar",
        scope="agent",
        question=topic.question,
        topic_id=topic.id,
        status="completed",
        created_at=when - timedelta(minutes=minutes),
        started_at=when - timedelta(minutes=minutes),
        finished_at=when,
        prompt_tokens=tokens - 200,
        completion_tokens=200,
        total_tokens=tokens,
        result={
            "digest": "本期要点：新的记忆做法 [1]",
            "sources": [{"item_id": item.id, "title": item.title, "read_depth": "snippet"} for item in cited],
            "cited": [item.id for item in cited],
            "mode": "live",
        },
    )
    session.add(run)
    session.commit()
    return run


# -- what the model answers -----------------------------------------------------------------------
def _claim(text: str, numbers: list[int], *, nature: str = "fact", state: str = "single", **extra: Any) -> dict:
    return {
        "text": text,
        "nature": nature,
        "evidence_state": state,
        "why": "有出处",
        "evidence": numbers,
        "of_previous": None,
        **extra,
    }


def _answer(**data: Any) -> LLMResponse:
    body = {
        "summary": "这一版没有变。",
        "claims": [],
        "disputes": [],
        "open": [],
        "support": [],
        **data,
    }
    return LLMResponse(
        content=json.dumps(body, ensure_ascii=False),
        usage={"prompt_tokens": 900, "completion_tokens": 300, "total_tokens": 1200},
        model="scripted-model",
    )


def _kept(text: str, label: str, numbers: list[int], reason: str = "证据仍然支持", state: str = "single") -> dict:
    return _claim(text, numbers, state=state, of_previous={"disposition": "kept", "claim_id": label, "reason": reason})


def _reactive(answer: LLMResponse | None = None):
    """A step that answers any call a dig, a research run or the synthesis after it makes, by the system prompt it
    was given: one search and then the brief or the report, the judging and the analysis, and the synthesis."""

    def step(messages):
        system, prompt = messages[0]["content"], messages[-1]["content"]
        if system == TOPIC_SYNTHESIS_SYSTEM:
            assert answer is not None, "no synthesis was expected here"
            return answer
        if "判断以下材料：\n" in prompt:
            return _intake_step(messages)
        if "待分析信息：\n" in prompt:
            return _analysis_step(messages)
        searched = any(message.get("role") == "tool" for message in messages)
        if system == RESEARCH_SYSTEM:
            return LLMResponse(content="# 多评审的收益\n\n## 结论\n\n结论一 [1]。") if searched else _search()
        if system == RADAR_SYSTEM:
            return _digest(messages) if searched else _search()
        raise AssertionError(f"a call the test did not expect: {prompt[:40]}")

    return step


def _search() -> LLMResponse:
    return tool_step("search_papers", "c1", query="agent memory")


def _digest(messages):
    return LLMResponse(
        content=json.dumps({"digest": "本期要点：新的记忆做法 [1]", "highlights": [], "proposals": [], "gaps": "无"})
    )


def _versions(session, topic_id: str) -> list[TopicVersion]:
    return list(
        session.execute(
            select(TopicVersion).where(TopicVersion.topic_id == topic_id).order_by(TopicVersion.number)
        ).scalars()
    )


def _rows(session, version: TopicVersion) -> list[TopicClaim]:
    return list(
        session.execute(
            select(TopicClaim).where(TopicClaim.version_id == version.id).order_by(TopicClaim.sort_order)
        ).scalars()
    )


def _evidence(session, claim: TopicClaim) -> list[TopicClaimEvidence]:
    return list(
        session.execute(
            select(TopicClaimEvidence).where(TopicClaimEvidence.claim_id == claim.id).order_by(TopicClaimEvidence.n)
        ).scalars()
    )


# -- the tests ----------------------------------------------------------------------------------------


def wait_syntheses(client, n: int, timeout: float = 5.0) -> list[dict[str, Any]]:
    """The synthesis runs so far, once at least ``n`` exist: a finished dig or report queues its synthesis right
    after its last commit, which can be a moment after the run already reads finished."""
    import time

    deadline = time.time() + timeout
    while True:
        runs = client.get("/api/runs", params={"type": "synthesis"}).json()["runs"]
        if len(runs) >= n or time.time() > deadline:
            return runs
        time.sleep(0.05)


def synthesis_ids(client) -> list[str]:
    """The ids of the synthesis runs so far. A list read by ``wait_syntheses`` may hold a run still running, so
    it is compared by id once the run has finished."""
    return [row["id"] for row in client.get("/api/runs", params={"type": "synthesis"}).json()["runs"]]


def test_the_evidence_is_the_runs_sources_the_cards_statements_and_their_cases_numbered_once(services, monkeypatch):
    text = "We graded 400 conversations with a model judge. " * 40  # longer than the opening that goes in
    with services.db.session() as session:
        topic = _topic(session)
        a = _item(
            session,
            "How we evaluate our support agent",
            snippet="We graded 400 conversations.",
            summary="一轮评测的记录。",
        )
        b = _item(
            session,
            "A Benchmark",
            days=3,
            fulltext=True,
            snippet="A benchmark for long tasks.",
            summary="长程任务基准。",
            text=text,
        )
        c = _item(session, "Old Paper on Memory", days=400)
        _dig(session, topic, [a, b])
        _dig(session, topic, [b, c], days=5)  # b is cited by both issues: it is listed once
        card = _card(session)
        _link(session, topic, card)
        _point(session, card, "让评审比较两份输出。", item=a)
        _doc_point(session, card, "多数投票不再更准。")
        case = _case(session, "Acme Team", "Acme 用评审模型给客服 agent 打分", item=c)
        _use_case(session, case, card)
        session.commit()

        evidence = synthesis.gather_evidence(session, topic)
        again = synthesis.gather_evidence(session, topic)
        shape = [(row["n"], row["kind"], row["item_id"], row["point_id"], row["case_id"]) for row in evidence.rows]
        assert shape == [
            (1, "item", b.id, None, None),  # most read first
            (2, "item", a.id, None, None),  # then most recent
            (3, "item", c.id, None, None),
            (4, "point", a.id, evidence.rows[3]["point_id"], None),
            (5, "point", None, evidence.rows[4]["point_id"], None),  # the 成稿's statement has no article
            (6, "case", c.id, None, case.id),
        ]
        assert [
            (row["n"], row["kind"], row["item_id"], row["point_id"], row["case_id"]) for row in again.rows
        ] == shape  # the same data gives the same numbers
        assert evidence.left_out == {} and evidence.trimmed == {}
        rows = {row["n"]: row for row in evidence.rows}
        # what a 资料 carries for the model's check: its snippet, its analysis summary and the opening of its full text
        assert (
            rows[1]["read_depth"] == "fulltext"
            and rows[1]["original"] is True
            and rows[1]["source"] == "Acme Engineering"
        )
        assert rows[1]["snippet"] == "A benchmark for long tasks." and rows[1]["summary"] == "长程任务基准。"
        assert rows[1]["text"] == text[:1500] + "…"  # cut to the opening
        assert rows[2]["read_depth"] == "snippet" and rows[2]["snippet"] == "We graded 400 conversations."
        assert (
            rows[2]["summary"] == "一轮评测的记录。" and rows[2]["text"] == ""
        )  # read from its snippet only: no full text
        assert rows[3]["snippet"] == "" and rows[3]["summary"] == "" and rows[3]["text"] == ""
        assert rows[5]["doc_id"] and rows[5]["item_id"] is None and rows[5]["read_depth"] == "fulltext"
        assert rows[5]["original"] is False and rows[5]["section"] == "1.1" and rows[5]["title"] == "怎么做好评测"
        assert rows[6]["fields"][2] == {"label": "结果与数字", "lines": ["一致率 0.81"]}
        prompt = synthesis.build_prompt(session, topic, evidence, synthesis.load_previous(session, topic))
        assert (
            "[1] 资料：A Benchmark｜Acme Engineering｜" in prompt
            and "｜读了全文｜一手\n    摘要：A benchmark for long tasks.\n    分析：长程任务基准。\n    正文开头："
            "We graded 400 conversations with a model judge."
            in prompt
        )
        assert (
            "[2] 资料：How we evaluate our support agent｜" in prompt
            and "\n    摘要：We graded 400 conversations.\n    分析：一轮评测的记录。\n" in prompt
        )
        # a 资料 with nothing more to say is one line: the next row follows at once
        plain = (
            f"[3] 资料：Old Paper on Memory｜Acme Engineering｜{c.published_at:%Y-%m-%d}｜只有摘要｜一手\n[4] 知识点："
        )
        assert plain in prompt
        assert (
            "[5] 知识点：多数投票不再更准。\n    原话：让评审比较两份输出\n    在：卡片「LLM-as-judge」 › 原理"
            in prompt
        )
        assert "    出处：成稿《怎么做好评测》 § 1.1｜" in prompt

        # past the budget for the sources' text, the opening of every full text is cut shorter; no source is left out
        monkeypatch.setattr(synthesis, "SOURCE_TEXT_CHARS", 1000)
        tight = synthesis.gather_evidence(session, topic)
        fixed = len(rows[1]["snippet"]) + len(rows[1]["summary"]) + len(rows[2]["snippet"]) + len(rows[2]["summary"])
        share = synthesis.ITEM_TEXT_CHARS * (1000 - fixed) // 1500
        assert tight.trimmed == {"items": 1, "chars": share}
        assert [row["item_id"] for row in tight.rows if row["kind"] == "item"] == [b.id, a.id, c.id]
        (opening,) = [row["text"] for row in tight.rows if row["kind"] == "item" and row["text"]]
        assert opening == text[:share] + "…" and share < 1500

        monkeypatch.setattr(synthesis, "MAX_SOURCES", 2)
        monkeypatch.setattr(synthesis, "SOURCE_TEXT_CHARS", 60_000)
        monkeypatch.setattr(synthesis, "MAX_STATEMENTS", 2)
        capped = synthesis.gather_evidence(session, topic)
    assert [row["kind"] for row in capped.rows] == ["item", "item", "point", "case"]
    assert capped.left_out == {"sources": 1, "statements": 1}  # the oldest source and one statement were left out
    assert capped.rows[0]["text"] == text[:1500] + "…" and capped.trimmed == {}


def test_a_scripted_answer_writes_the_first_version_with_checked_statements(make_client):
    support = [{"n": 1, "quote": "原文", "supported": True}, {"n": 2, "quote": "原文", "supported": True}]
    answer = _answer(
        summary="记忆的做法有了新的一手报道。",
        claims=[
            _claim("评审比较两份输出更稳。", [1, 2], state="cross"),
            _claim("情景记忆成为主流路线。", [99]),  # cites a number that was never handed out
            _claim(B, [3], support=[{"n": 3, "quote": "多数投票不再更准", "supported": False}]),
        ],
        disputes=[{"text": "评审比较两份输出更稳 [2]；另一篇说没有差别 [3]", "claims": [0]}],
        open=["多评审的成本", "谁复现过"],
        support=[*support, {"n": 3, "quote": "多数投票不再更准", "supported": False}],
    )
    with make_client(ScriptedLLM([answer])) as (client, model):
        with client.app.state.services.db.session() as session:
            topic = _topic(session)
            a = _item(
                session,
                "How we evaluate our support agent",
                fulltext=True,
                snippet="We graded 400 conversations with a model judge.",
                summary="一轮评测的记录。",
                text="We graded 400 conversations with a model judge. Pairwise comparison agreed 0.81 of the time.",
            )
            b = _item(session, "Another take on judging")
            _dig(session, topic, [a, b])
            card = _card(session)
            _link(session, topic, card)
            point = _point(session, card, "让评审比较两份输出。", item=a)
            session.add(TopicNote(topic_id=topic.id, text="我更关心成本。"))
            session.commit()
            topic_id, point_id = topic.id, point.id

        queued = client.post(f"/api/research-topics/{topic_id}/synthesize")
        assert queued.status_code == 202
        run = queued.json()["run"]
        assert (run["type"], run["scope"], run["topic_id"], run["status"], run["trigger"]) == (
            "synthesis",
            "agent",
            topic_id,
            "queued",
            "manual",
        )
        assert run["question"] == QUESTION
        assert wait_run(client, run["id"])["status"] == "completed"

        services = client.app.state.services
        assert services.usage.flush()
        with services.db.session() as session:
            (version,) = _versions(session, topic_id)
            assert version.number == 1 and version.trigger == "manual" and version.run_id == run["id"]
            assert version.summary == "记忆的做法有了新的一手报道。"
            first, second, third = _rows(session, version)
            assert (first.disposition, first.nature, first.evidence_state, first.stale) == (
                "new",
                "fact",
                "cross",
                False,
            )
            assert [
                (r.n, r.kind, r.item_id, r.read_depth, r.original, r.supported, r.quote)
                for r in _evidence(session, first)
            ] == [
                (1, "item", a.id, "fulltext", True, True, "原文"),
                (2, "item", b.id, "snippet", True, True, "原文"),
            ]
            assert second.text == "情景记忆成为主流路线。" and second.evidence_state == "unverified"
            assert _evidence(session, second) == []  # the number it cited does not exist
            (row,) = _evidence(session, third)
            assert third.evidence_state == "unverified"  # its source was checked and does not support it
            assert (row.n, row.kind, row.point_id, row.item_id, row.supported, row.quote) == (
                3,
                "point",
                point_id,
                a.id,
                False,
                "多数投票不再更准",
            )
            assert version.disputes == [
                {"text": "评审比较两份输出更稳 [2]；另一篇说没有差别 [3]", "claims": [first.id]}
            ]
            assert [(q["text"], q["done"], q["added_by"]) for q in version.open] == [
                ("多评审的成本", False, "model"),
                ("谁复现过", False, "model"),
            ]
            assert (version.prompt_tokens, version.completion_tokens, version.total_tokens, version.model) == (
                900,
                300,
                1200,
                "scripted-model",
            )
            topic = session.get(ResearchTopic, topic_id)
            assert topic.synthesized_at is not None and topic.last_run_at is None
            version_id = version.id
        detail = client.get(f"/api/runs/{run['id']}").json()
        assert detail["result"] == {"version_id": version_id, "number": 1}
        assert (detail["prompt_tokens"], detail["total_tokens"], detail["topic_id"]) == (900, 1200, topic_id)
        assert detail["stats"]["claims"] == 3 and detail["stats"]["sources"] == 2 and detail["stats"]["statements"] == 1
        told = [event["message"] for event in detail["events"]]
        assert any("资料 2 条、知识点 1 条、实践案例 0 条" in message for message in told)
        assert any("对不上的编号" in message and "不支持" in message for message in told)
        with services.db.session() as session:
            booked = [(row.kind, row.run_id) for row in session.execute(select(ModelCall)).scalars()]
        assert booked == [("synthesis", run["id"])]

        (call,) = model.calls
        system, user = call["messages"][0]["content"], call["messages"][1]["content"]
        assert system == TOPIC_SYNTHESIS_SYSTEM and call["json_mode"] is True
        assert user.startswith(f"问题：{QUESTION}\n今天：") and "证据（共 3 条，编号只能用这里的）：" in user
        assert "[1] 资料：How we evaluate our support agent｜Acme Engineering｜" in user and "读了全文｜一手" in user
        # the model reads the source's own words before it is asked whether they support a statement
        assert (
            "｜读了全文｜一手\n    摘要：We graded 400 conversations with a model judge.\n    分析：一轮评测的记录。\n"
            "    正文开头：We graded 400 conversations with a model judge. "
            "Pairwise comparison agreed 0.81 of the time.\n"
            "[2] 资料：Another take on judging｜" in user
        )
        assert (
            "[3] 知识点：让评审比较两份输出。\n    原话：让评审比较两份输出。 的原话\n"
            "    在：卡片「LLM-as-judge」 › 原理" in user
        )
        assert "上一版：这是第一版。" in user
        assert "你的思考（只作背景，不作证据）：\n- 我更关心成本。" in user
        assert "最近一次深挖简报的结果" in user and "本期要点：新的记忆做法 [1]" in user


def test_when_the_sources_text_would_push_the_input_past_what_is_safe_the_openings_are_cut_and_it_is_told(
    make_client, monkeypatch
):
    monkeypatch.setattr(synthesis, "SOURCE_TEXT_CHARS", 1000)
    text = "The store is episodic and compressed before retrieval. " * 60  # 3,000 characters
    with make_client(ScriptedLLM([_answer()])) as (client, model):
        with client.app.state.services.db.session() as session:
            topic = _topic(session)
            _dig(
                session,
                topic,
                [_item(session, "One", fulltext=True, text=text), _item(session, "Two", fulltext=True, text=text)],
            )
            session.commit()
            topic_id = topic.id
        run = client.post(f"/api/research-topics/{topic_id}/synthesize").json()["run"]
        assert wait_run(client, run["id"])["status"] == "completed"
        told = [event for event in client.get(f"/api/runs/{run['id']}").json()["events"] if "缩到" in event["message"]]
        assert told and told[0]["kind"] == "warn" and told[0]["data"] == {"trimmed": {"items": 2, "chars": 500}}
        assert "2 条资料的正文开头从 1500 字缩到 500 字，资料条数没有减少" in told[0]["message"]
        user = model.calls[0]["messages"][1]["content"]
        assert (
            user.count("正文开头：") == 2 and user.count("正文开头：" + text[:500] + "…") == 2
        )  # both sources, shorter


def test_the_second_version_carries_the_readers_word_and_disposes_of_every_statement(make_client):
    first = _answer(
        summary="第一版。",
        claims=[
            _claim(A, [1, 2], state="cross"),
            _claim(A2, [3]),
            _claim(B, [3], nature="mechanism"),
            _claim(C, [2], state="single"),
            _claim(D, [1], nature="practice"),
        ],
        open=["多评审的成本"],
    )
    second = _answer(
        summary="多数投票的说法改了。",
        claims=[
            _kept(f"{A}（机器改了几个字）", "P1", [1, 2], reason="两篇仍然都支持", state="cross"),
            _kept("机器的新写法。", "P2", [3], reason="仍有一条依据"),
            _claim(
                "多数投票在评审不一致时反而更准。",
                [4],
                nature="mechanism",
                of_previous={
                    "disposition": "revised",
                    "claim_id": "P3",
                    "reason": "新文章量出了相反的数字",
                    "change": {"from": "机器记错的旧说法", "what": "结论反了", "evidence": [4]},
                },
            ),
            _claim(
                C,
                [2],
                of_previous={"disposition": "retired", "claim_id": "P4", "reason": "新版本已超过一半"},
            ),
            _claim("评审前先对齐标准。", [5], nature="practice"),
            _kept(D, "P5", [1], reason="又被提出来了"),  # a rejected statement does not come back like this
        ],
        open=["多评审的成本", "评审成本谁付"],
    )
    with make_client(ScriptedLLM([first, second])) as (client, model):
        with client.app.state.services.db.session() as session:
            topic = _topic(session)
            a, b = _item(session, "How we evaluate our support agent"), _item(session, "Another take on judging")
            _dig(session, topic, [a, b])
            card = _card(session)
            _link(session, topic, card)
            for text in (A, A2, B):
                _point(session, card, text, item=a)
            session.commit()
            topic_id = topic.id
        assert (
            wait_run(client, client.post(f"/api/research-topics/{topic_id}/synthesize").json()["run"]["id"])["status"]
            == "completed"
        )

        # the reader has his say on the first version
        with client.app.state.services.db.session() as session:
            (version,) = _versions(session, topic_id)
            old_a, old_a2, old_b, old_c, old_d = _rows(session, version)
            old_a.reader_state, old_a.reader_at = "confirmed", utcnow()
            old_a2.reader_state, old_a2.reader_at = "corrected", utcnow()
            old_a2.reader_text = "情景记忆按场景压缩后存取。"
            old_d.reader_state, old_d.reader_at = "rejected", utcnow()
            session.commit()
            ids = [claim.id for claim in (old_a, old_a2, old_b, old_c, old_d)]

        assert (
            wait_run(client, client.post(f"/api/research-topics/{topic_id}/synthesize").json()["run"]["id"])["status"]
            == "completed"
        )
        prompt = model.calls[1]["messages"][1]["content"]
        assert (
            "P1. 让评审比较两份输出更稳。\n    性质：事实｜证据状态：独立印证｜你的话：你确认过"
            "｜上一版的依据在这次证据里：[1]、[2]" in prompt
        )
        assert (
            "你修正为「情景记忆按场景压缩后存取。」" in prompt
            and f"P5. {D}\n    性质：做法｜证据状态：单一来源｜你的话：你驳回了" in prompt
        )

        with client.app.state.services.db.session() as session:
            version_one, version_two = _versions(session, topic_id)
            assert version_two.number == 2
            kept_a, kept_a2, revised, retired_c, new_e, retired_d = _rows(session, version_two)
            assert kept_a.disposition == "kept" and kept_a.text == A and kept_a.reader_state == "confirmed"
            assert kept_a.replaces_id == ids[0] and kept_a.evidence_state == "cross"
            assert kept_a2.disposition == "kept" and kept_a2.text == A2 and kept_a2.reader_state == "corrected"
            assert (
                kept_a2.reader_text == "情景记忆按场景压缩后存取。"
                and "模型这一版的写法：机器的新写法。" in kept_a2.reason
            )
            assert (
                revised.disposition == "revised"
                and revised.replaces_id == ids[2]
                and revised.text == "多数投票在评审不一致时反而更准。"
            )
            assert revised.change == {"from": B, "what": "结论反了", "evidence": [4]}
            assert retired_c.disposition == "retired" and retired_c.text == C and retired_c.replaces_id == ids[3]
            assert new_e.disposition == "new" and new_e.replaces_id is None and new_e.reader_state == ""
            assert (
                retired_d.disposition == "retired"
                and retired_d.text == D
                and retired_d.reason == "模型这一版没有给出处置，按退役处理"
            )
            # the diff between the two versions reads back through replaces_id; a new row names none
            fate = {claim.replaces_id: claim.disposition for claim in _rows(session, version_two) if claim.replaces_id}
            assert fate == dict(zip(ids, ["kept", "kept", "revised", "retired", "retired"], strict=True))
            # the first version is as it was, the rejected wording included
            unchanged = session.execute(
                select(TopicClaim).where(TopicClaim.version_id == version_one.id).order_by(TopicClaim.sort_order)
            ).scalars()
            assert [(c.text, c.reader_state, c.version_id == version_one.id) for c in unchanged] == [
                (A, "confirmed", True),
                (A2, "corrected", True),
                (B, "", True),
                (C, "", True),
                (D, "rejected", True),
            ]
            # the open question of the first version is carried, its id kept; the model's is added
            assert [(q["text"], q["added_by"]) for q in version_two.open] == [
                ("多评审的成本", "model"),
                ("评审成本谁付", "model"),
            ]
            assert version_two.open[0] == version_one.open[0]


def test_the_readers_word_stands_however_the_model_disposes_of_a_confirmed_or_corrected_statement(services):
    with services.db.session() as session:
        topic = _topic(session)
        item = _item(session, "How we evaluate our support agent")
        _dig(session, topic, [item])
        card = _card(session)
        _link(session, topic, card)
        _point(session, card, A, item=item)
        session.commit()
        evidence = synthesis.gather_evidence(session, topic)
    corrected = TopicClaim(
        id="c1",
        topic_id="t",
        version_id="v",
        nature="fact",
        evidence_state="single",
        text="机器的说法。",
        why="有出处",
        reader_state="corrected",
        reader_text="读者的说法。",
    )
    confirmed = TopicClaim(
        id="c2",
        topic_id="t",
        version_id="v",
        nature="fact",
        evidence_state="single",
        text=A,
        why="有出处",
        reader_state="confirmed",
    )
    previous = synthesis.Previous(claims=[corrected, confirmed], evidence={})
    # the model carries the reader's own wording (no rewording), and proposes to revise the confirmed one
    data = {
        "claims": [
            _claim("读者的说法。", [1], of_previous={"disposition": "kept", "claim_id": "P1", "reason": "仍然有依据"}),
            _claim(
                "一个新的说法。",
                [2],
                of_previous={
                    "disposition": "revised",
                    "claim_id": "P2",
                    "reason": "有了新证据",
                    "change": {"from": A, "what": "换了数字", "evidence": [2]},
                },
            ),
        ]
    }
    first, second = synthesis.prepare(data, evidence, previous).statements
    assert first.disposition == "kept" and first.text == "机器的说法。" and first.reason == "仍然有依据"
    assert second.disposition == "kept" and second.text == A and second.change == {}
    assert "模型提出改成「换了数字」，你确认过的原文没有改" in second.reason


def test_a_dig_of_a_课题_is_told_the_current_statements_and_then_starts_one_synthesis(make_client):
    first = _answer(claims=[_claim(A, [2])], open=["谁复现过"])
    with make_client(ScriptedLLM([first, *[_reactive(_answer())] * 60])) as (client, model):
        with client.app.state.services.db.session() as session:
            topic = _topic(session)
            item = _item(session, "How we evaluate our support agent")
            _dig(session, topic, [item])
            card = _card(session)
            _link(session, topic, card)
            _point(session, card, A, item=item)
            session.commit()
            topic_id = topic.id
        assert (
            wait_run(client, client.post(f"/api/research-topics/{topic_id}/synthesize").json()["run"]["id"])["status"]
            == "completed"
        )
        with client.app.state.services.db.session() as session:
            session.add(TopicNote(topic_id=topic_id, text="我关心评审成本"))
            session.commit()

        # the dig: the same scan a tracked question gets, with the 课题's question
        calls_before = len(model.calls)
        queued = client.post(f"/api/research-topics/{topic_id}/dig", json={"time_range": "week", "depth": "deep"})
        assert queued.status_code == 202
        run = queued.json()["run"]
        assert (run["type"], run["scope"], run["topic_id"], run["question_id"], run["depth"], run["time_range"]) == (
            "radar",
            "agent",
            topic_id,
            None,
            "deep",
            "week",
        )
        assert wait_run(client, run["id"])["status"] == "completed"
        task = model.calls[calls_before]["messages"][1]["content"]
        assert "当前的研究现状（接着它写）" in task and f"- {A}（事实；单一来源）" in task
        assert "你的思考（只作背景，不作证据）：\n- 我关心评审成本" in task
        # the issue before (the finished dig of the same question) comes first, the current 研究现状 after it
        assert task.index("上一期简报") < task.index("当前的研究现状（接着它写）") < task.index("你的思考（只作背景")

        # the finished dig started one synthesis, which wrote the next version; the one by hand is the only other.
        # The synthesis is queued right after the dig's last commit, which may be a moment after the dig reads finished
        runs = wait_syntheses(client, 2)
        assert [(row["topic_id"], row["trigger"], row["question"]) for row in runs] == [
            (topic_id, "dig", QUESTION),
            (topic_id, "manual", QUESTION),
        ]
        assert wait_run(client, runs[0]["id"])["status"] == "completed"
        with client.app.state.services.db.session() as session:
            topic = session.get(ResearchTopic, topic_id)
            versions = _versions(session, topic_id)
            assert [version.trigger for version in versions] == ["manual", "dig"]
            assert topic.last_run_at is not None
        assert synthesis_ids(client) == [row["id"] for row in runs]  # and not two


def test_a_report_on_a_课题_starts_one_synthesis_and_a_research_can_carry_a_课题(make_client):
    with make_client(ScriptedLLM([*[_reactive(_answer())] * 60])) as (client, model):
        with client.app.state.services.db.session() as session:
            topic = _topic(session)
            session.commit()
            topic_id = topic.id
        queued = client.post(f"/api/research-topics/{topic_id}/report", json={"depth": "quick"})
        assert queued.status_code == 202
        run = queued.json()["run"]
        assert (run["type"], run["topic_id"], run["question"], run["depth"]) == (
            "research",
            topic_id,
            QUESTION,
            "quick",
        )
        assert wait_run(client, run["id"])["status"] == "completed"
        runs = wait_syntheses(client, 1)
        assert [(row["topic_id"], row["trigger"]) for row in runs] == [(topic_id, "report")]
        assert wait_run(client, runs[0]["id"])["status"] == "completed"
        assert synthesis_ids(client) == [row["id"] for row in runs]  # and not two
        with client.app.state.services.db.session() as session:
            (version,) = _versions(session, topic_id)
            assert version.trigger == "report" and version.run_id == runs[0]["id"]

        # a research tagged with the 课题 is told the reader's notes before it starts (plan 5.4)
        with client.app.state.services.db.session() as session:
            session.add(TopicNote(topic_id=topic_id, text="我关心评审成本"))
            session.commit()
        calls_before = len(model.calls)
        tagged = client.post("/api/research", json={"question": QUESTION, "topic_id": topic_id}).json()
        assert tagged["topic_id"] == topic_id
        assert wait_run(client, tagged["id"])["status"] == "completed"
        asked = [call["messages"][1]["content"] for call in model.calls[calls_before:]]
        task = next(prompt for prompt in asked if prompt.startswith(f"研究目标：{QUESTION}\n今天是"))
        assert "你的思考（只作背景，不作证据）：\n- 我关心评审成本\n\n可用信息源：" in task


def test_the_routes_answer_their_shapes_and_demo_mode_writes_no_research_status(client):
    with client.app.state.services.db.session() as session:
        topic = _topic(session)
        session.commit()
        topic_id = topic.id
    assert client.post("/api/research-topics/nope/synthesize").status_code == 404

    refused = client.post(f"/api/research-topics/{topic_id}/synthesize")
    assert refused.status_code == 400 and refused.json() == {"detail": "演示模式不写研究现状"}
    assert client.post(f"/api/research-topics/{topic_id}/synthesize").json() == {"detail": "演示模式不写研究现状"}

    dig = client.post(f"/api/research-topics/{topic_id}/dig", json={"time_range": "week", "depth": "deep"})
    assert (
        dig.status_code == 202 and dig.json()["run"]["scope"] == "agent" and dig.json()["run"]["topic_id"] == topic_id
    )
    assert (
        wait_run(client, dig.json()["run"]["id"])["status"] == "completed"
    )  # one at a time: both collect the same pages
    report = client.post(f"/api/research-topics/{topic_id}/report", json={"depth": "quick"})
    assert report.status_code == 202 and report.json()["run"]["type"] == "research"
    assert report.json()["run"]["topic_id"] == topic_id and report.json()["run"]["question"] == QUESTION
    assert wait_run(client, report.json()["run"]["id"])["status"] == "completed"
    # the dig and the report marked the 课题 as run, and in demo mode started no synthesis
    with client.app.state.services.db.session() as session:
        topic = session.get(ResearchTopic, topic_id)
        assert topic.last_run_at is not None and topic.synthesized_at is None
    assert client.get("/api/runs", params={"type": "synthesis"}).json()["runs"] == []
    listed = {row["id"]: row["topic_id"] for row in client.get("/api/runs").json()["runs"]}
    assert listed == {dig.json()["run"]["id"]: topic_id, report.json()["run"]["id"]: topic_id}

    estimate = client.get(f"/api/research-topics/{topic_id}/estimate").json()
    assert set(estimate) == {"dig", "report", "synthesis", "evidence"} and estimate["synthesis"] is None
    assert estimate["dig"]["runs"] == 1 and estimate["report"]["runs"] == 1
    assert set(estimate["evidence"]) == {"sources", "statements", "cases"}


def test_the_capacity_guard_applies_and_a_second_synthesis_of_one_课题_is_refused(make_client):
    with make_client(ScriptedLLM([])) as (client, _model):
        with client.app.state.services.db.session() as session:
            topic = _topic(session)
            session.add_all(
                [
                    Run(type="research", question="一个问题", status="running"),
                    Run(type="radar", question="另一个问题", status="queued"),
                ]
            )
            session.commit()
            topic_id = topic.id
        for path in ("dig", "report", "synthesize"):
            response = client.post(f"/api/research-topics/{topic_id}/{path}", json={})
            assert response.status_code == 400 and response.json() == {"detail": "已有任务在运行，请等待它完成或先取消"}


def test_the_estimate_falls_back_to_every_课题_until_the_课题_has_its_own_runs(client):
    with client.app.state.services.db.session() as session:
        mine, other = _topic(session), _topic(session, "别的课题")
        _dig(session, other, [], tokens=3000, minutes=12.0)
        when = utcnow() - timedelta(days=1)
        session.add_all(
            [
                Run(
                    type="research",
                    question="别的课题",
                    topic_id=other.id,
                    status="completed",
                    started_at=when - timedelta(minutes=20),
                    finished_at=when,
                    total_tokens=5000,
                ),
                Run(
                    type="synthesis",
                    question="别的课题",
                    topic_id=other.id,
                    status="failed",
                    started_at=when,
                    finished_at=when,
                    total_tokens=9000,
                ),  # not finished: not counted
                Run(
                    type="radar", scope="industry", question="每日扫描", status="completed", total_tokens=99999
                ),  # the daily scan is not a dig
            ]
        )
        session.commit()
        mine_id = mine.id
    estimate = client.get(f"/api/research-topics/{mine_id}/estimate").json()
    assert estimate == {
        "dig": {"runs": 1, "tokens": 3000, "minutes": 12.0},
        "report": {"runs": 1, "tokens": 5000, "minutes": 20.0},
        "synthesis": None,
        "evidence": {"sources": 0, "statements": 0, "cases": 0},  # nothing ran for it and no card is linked
    }
    with client.app.state.services.db.session() as session:
        _dig(session, session.get(ResearchTopic, mine_id), [], tokens=1000, minutes=4.0)
    estimate = client.get(f"/api/research-topics/{mine_id}/estimate").json()
    assert estimate["dig"] == {"runs": 1, "tokens": 1000, "minutes": 4.0}  # its own dig, not the other 课题's
    assert estimate["report"] == {"runs": 1, "tokens": 5000, "minutes": 20.0}  # still every 课题's


def test_a_课题_with_nothing_to_write_from_is_refused_before_the_model_is_called(make_client):
    support = [{"n": 1, "quote": "原文", "supported": True}, {"n": 2, "quote": "原文", "supported": True}]
    answer = _answer(
        summary="先立一条。", claims=[_claim("评审比较两份输出更稳。", [1, 2], state="cross")], support=support
    )
    with make_client(ScriptedLLM([answer])) as (client, model):
        services = client.app.state.services
        with services.db.session() as session:
            topic = _topic(session)
            session.add(Run(type="radar", scope="agent", question=QUESTION, topic_id=topic.id, status="failed"))
            session.commit()  # a failed dig ran for it and cites nothing
            topic_id = topic.id

        estimate = client.get(f"/api/research-topics/{topic_id}/estimate").json()
        assert estimate["evidence"] == {"sources": 0, "statements": 0, "cases": 0}

        # by hand: refused, and no run is made
        refused = client.post(f"/api/research-topics/{topic_id}/synthesize")
        assert refused.status_code == 400 and refused.json() == {"detail": synthesis.NO_EVIDENCE}
        assert client.get("/api/runs", params={"type": "synthesis"}).json()["runs"] == []

        # by another way (a dig that cited nothing, the weekly step): the run fails at once and the model is not asked
        with services.db.session() as session:
            run = synthesis.enqueue(services, session, session.get(ResearchTopic, topic_id), "dig")
            assert run is not None
            run_id = run.id
        assert wait_run(client, run_id)["status"] == "failed"
        with services.db.session() as session:
            assert session.get(Run, run_id).error == synthesis.NO_EVIDENCE
            assert session.get(ResearchTopic, topic_id).synthesized_at is None and _versions(session, topic_id) == []
        assert model.calls == []

        # with something to write from: accepted, and the model is asked once
        with services.db.session() as session:
            a, b = _item(session, "How we evaluate our support agent"), _item(session, "Another take on judging")
            _dig(session, session.get(ResearchTopic, topic_id), [a, b])
            session.commit()
        assert client.get(f"/api/research-topics/{topic_id}/estimate").json()["evidence"]["sources"] == 2
        queued = client.post(f"/api/research-topics/{topic_id}/synthesize")
        assert queued.status_code == 202
        assert wait_run(client, queued.json()["run"]["id"])["status"] == "completed"
        assert len(model.calls) == 1


def test_跟一跟_makes_a_课题_and_may_start_a_dig_at_once(client):
    lead = client.post("/api/leads", json={"title": "Agent 记忆的遗忘机制", "reason": "评测缺失"}).json()
    tracked = client.post(f"/api/leads/{lead['id']}/track").json()
    assert (
        tracked["run"] is None and tracked["lead"]["status"] == "accepted" and tracked["lead"]["target_type"] == "topic"
    )
    with client.app.state.services.db.session() as session:
        topic = session.get(ResearchTopic, tracked["topic_id"])
        assert (topic.question, topic.why, topic.origin, topic.lead_id, topic.status) == (
            "Agent 记忆的遗忘机制",
            "评测缺失",
            "lead",
            lead["id"],
            "tracking",
        )
        # the old tables get nothing: no tracked question is made for it
        assert all(
            row["question"] != "Agent 记忆的遗忘机制" for row in client.get("/api/agent-questions").json()["active"]
        )

    again = client.post(
        f"/api/leads/{lead['id']}/track", json={"dig": True}
    ).json()  # the same direction, the same 课题
    assert again["topic_id"] == tracked["topic_id"] and again["lead"]["target_id"] == tracked["topic_id"]
    assert again["run"]["scope"] == "agent" and again["run"]["topic_id"] == tracked["topic_id"]
    assert wait_run(client, again["run"]["id"])["status"] == "completed"

    # the dig of a tracked question a 课题 was made from is the 课题's dig
    question = client.post("/api/agent-questions", json={"question": "Agent 记忆的遗忘机制"}).json()
    with client.app.state.services.db.session() as session:
        session.execute(
            update(ResearchTopic)
            .where(ResearchTopic.id == tracked["topic_id"])
            .values(legacy_question_id=question["id"])
        )
        session.commit()
    legacy = client.post(f"/api/agent-questions/{question['id']}/dig", json={}).json()
    assert legacy["topic_id"] == tracked["topic_id"] and legacy["question_id"] == question["id"]
    assert wait_run(client, legacy["id"])["status"] == "completed"

    # a research can carry a 课题 too, and an unknown one is not found
    research = client.post(
        "/api/research", json={"question": "Agent 记忆的遗忘机制怎么测", "topic_id": tracked["topic_id"]}
    )
    assert research.json()["topic_id"] == tracked["topic_id"]
    assert wait_run(client, research.json()["id"])["status"] == "completed"
    assert client.post("/api/research", json={"question": "一个问题", "topic_id": "nope"}).status_code == 404


def _fails_and_writes_nothing(make_client, model, reason: str, *, times: int = 1) -> None:
    """A synthesis whose model cannot be reached, or answers off the shape, fails with the reason and writes nothing."""
    with make_client(model) as (client, _):
        with client.app.state.services.db.session() as session:
            topic = _topic(session)
            _dig(session, topic, [_item(session, "How we evaluate our support agent")])  # something to write from
            session.commit()
            topic_id = topic.id
        for _ in range(times):
            run = client.post(f"/api/research-topics/{topic_id}/synthesize").json()["run"]
            outcome = wait_run(client, run["id"])
            assert outcome["status"] == "failed" and reason in outcome["error"]
        with client.app.state.services.db.session() as session:
            assert _versions(session, topic_id) == []
            assert session.get(ResearchTopic, topic_id).synthesized_at is None
            assert session.execute(select(TopicClaim)).scalars().first() is None


def test_a_model_that_cannot_be_reached_fails_the_run_and_writes_nothing(make_client):
    class Unreachable(ScriptedLLM):
        def chat(self, messages, **kwargs):
            raise LLMError("模型服务响应超时")

    _fails_and_writes_nothing(make_client, Unreachable([]), "模型服务响应超时")


def test_an_answer_off_the_agreed_shape_fails_the_run_and_writes_nothing(make_client):
    off = ScriptedLLM([LLMResponse(content="[]"), LLMResponse(content='{"summary": "没有结论列表"}')])
    _fails_and_writes_nothing(make_client, off, "不是约定的 JSON 对象", times=2)


def test_a_finished_run_sets_last_run_at_and_starts_one_synthesis_unless_one_is_open_or_it_is_demo(
    services, settings, web
):
    with services.db.session() as session:  # demo: the 课题 is marked as run, and nothing is written
        topic = _topic(session)
        run = _dig(session, topic, [])
        assert synthesis.after_run(services, session, run, "dig") is None
        session.refresh(topic)
        assert topic.last_run_at == run.finished_at and topic.synthesized_at is None
        assert synthesis.enqueue(services, session, topic, "weekly") is None

    model = ScriptedLLM([])
    live = _live(settings, web, model)
    live.jobs = FakeJobs()
    with live.db.session() as session:
        topic = _topic(session)
        run = _dig(session, topic, [])
        assert (run.topic_id, topic.last_run_at) == (topic.id, None)
        queued = synthesis.after_run(live, session, run, "dig")
        assert queued is not None and queued.type == "synthesis" and queued.params == {"trigger": "dig"}
        session.refresh(topic)
        assert topic.last_run_at == run.finished_at
        # already queued: not a second one, whoever asks
        assert synthesis.after_run(live, session, run, "dig") is None
        assert synthesis.enqueue(live, session, topic, "manual") is None
        assert live.jobs.started == [queued.id]


def _weekly(settings, web):
    """A scheduler around a scripted model, awake, with the daily scan off."""
    services = _live(settings, web, ScriptedLLM([]))
    services.jobs = FakeJobs()
    at = {"now": local(9, 12)}
    scheduler = Scheduler(services, clock=lambda: at["now"])
    with services.db.session() as session:
        save_preferences(session, {"auto_scan": False})
        session.commit()
    return SimpleNamespace(services=services, jobs=services.jobs, at=at, scheduler=scheduler)


def test_the_weekly_step_rewrites_a_tracking_课题_a_week_after_its_last_one_when_the_tree_gained(settings, web):
    rig = _weekly(settings, web)
    scheduler, started = rig.scheduler, rig.jobs.started

    def wake(minutes: int) -> None:
        """The clock moves on a Mac that stayed awake: the look before the next came a minute earlier."""
        rig.at["now"] += timedelta(minutes=minutes)
        scheduler._last_tick = rig.at["now"] - timedelta(minutes=1)

    def written(days_ago: float) -> None:
        with rig.services.db.session() as session:
            session.get(ResearchTopic, topic_id).synthesized_at = utcnow() - timedelta(days=days_ago)
            session.commit()

    with rig.services.db.session() as session:
        topic = _topic(session)
        card = _card(session)
        _link(session, topic, card)
        session.commit()
        topic_id, card_id = topic.id, card.id

    written(8)
    assert scheduler.tick() is None and started == []  # the first look of a process: the Mac may be stirring
    wake(1)
    assert scheduler.tick() is None and started == []  # awake and due, but the tree gained nothing

    with rig.services.db.session() as session:
        for text in ("评审要先对齐标准。", "多评审取多数更稳。", "评审要读全文。"):
            _point(session, session.get(KbNode, card_id), text)  # three statements since
        session.add(Run(type="research", question="一个问题", status="running"))
        session.commit()
    wake(1)
    assert scheduler.tick() is None and started == []  # a run is open

    with rig.services.db.session() as session:
        session.execute(update(Run).where(Run.status == "running").values(status="completed"))
        session.commit()
    written(1)  # synthesized yesterday, by hand or by a run: the clock was reset
    wake(1)
    assert scheduler.tick() is None and started == []

    written(8)
    wake(1)
    assert scheduler.tick() is None  # the tick returns the daily scan's run; the synthesis shows in what was started
    with rig.services.db.session() as session:
        run = session.get(Run, started[0])
        assert (run.type, run.topic_id, run.status, run.params, run.question) == (
            "synthesis",
            topic_id,
            "queued",
            {"trigger": "weekly"},
            QUESTION,
        )
        run_id = run.id
    wake(1)
    assert scheduler.tick() is None and started == [run_id]  # still open

    with rig.services.db.session() as session:
        session.execute(update(Run).where(Run.id == run_id).values(status="failed", finished_at=as_utc(rig.at["now"])))
        session.commit()
    wake(1)
    assert scheduler.tick() is None  # it failed: the step waits before asking again
    wake(20)
    assert scheduler.tick() is None and started == [run_id]  # and the 课题 rests for a day: two failures do not loop


def test_a_marked_statement_makes_the_weekly_step_due_and_a_课题_never_written_has_no_clock(settings, web):
    rig = _weekly(settings, web)
    rig.scheduler._last_tick = rig.at["now"] - timedelta(minutes=1)  # the Mac is awake
    with rig.services.db.session() as session:
        quiet, marked, never = (
            _topic(session, "一直安静的课题"),
            _topic(session, "有过时的课题"),
            _topic(session, "还没写过一版的课题"),
        )
        for topic in (quiet, marked, never):
            card = _card(session, topic.question)
            _link(session, topic, card)
            if topic is not never:
                topic.synthesized_at = utcnow() - timedelta(days=9)
        old = _point(session, session.get(KbNode, _card_id(session, "有过时的课题")), "一条旧说法。")
        session.commit()

    assert rig.scheduler.tick() is None and rig.jobs.started == []  # nothing gained; and no version, no clock
    with rig.services.db.session() as session:
        point = session.get(KbPoint, old.id)
        point.stale_by, point.stale_quote, point.stale_why, point.stale_at = (
            "an-item",
            "新文章的原话",
            "被取代",
            utcnow(),
        )
        session.commit()
    assert rig.scheduler.tick() is None and len(rig.jobs.started) == 1  # any statement marked 过时 makes it due
    with rig.services.db.session() as session:
        run = session.get(Run, rig.jobs.started[0])
        assert run.topic_id == marked.id and run.params == {"trigger": "weekly"}


def _card_id(session, name: str) -> str:
    return session.execute(select(KbNode.id).where(KbNode.name == name)).scalar_one()


def test_the_weekly_step_starts_nothing_in_demo_mode(services):
    scheduler = Scheduler(services, clock=lambda: local(9, 12))
    scheduler._last_tick = local(9, 12) - timedelta(minutes=1)  # awake
    with services.db.session() as session:
        topic = _topic(session)
        card = _card(session)
        _link(session, topic, card)
        _point(session, card, "一条新说法。")
        topic.synthesized_at = utcnow() - timedelta(days=30)
        session.commit()
    assert scheduler.tick() is None
    with services.db.session() as session:
        assert _versions(session, topic.id) == []
        assert session.execute(select(Run).where(Run.type == "synthesis")).scalars().first() is None

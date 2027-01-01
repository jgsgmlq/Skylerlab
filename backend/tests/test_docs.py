"""A 成稿 read into the knowledge layer (ADR 0010): how its text is parsed, what one answer writes and where,
what a new edition takes out, how old its statements count as, what the brief says of it, and what the pages read."""

from __future__ import annotations

import json
from datetime import datetime, timedelta

from sqlalchemy import select

from app.base.agent import SourceRegistry
from app.base.llm.base import LLMResponse
from app.base.utils import utcnow
from app.knowledge import extract, nodes, stale, tree
from app.knowledge.docs import groups, import_text, parse
from app.models import KbCase, KbDoc, KbDocPlace, KbDocRef, KbDocSection, KbPoint, Run
from app.pipeline import brief
from app.pipeline.seed import seed
from app.services import docs
from tests.fixtures import ScriptedLLM
from tests.test_kb import _article, _concept, _live, _statements

URL = "https://zhipu-ai.feishu.cn/wiki/Example"
DATED = datetime(2026, 1, 10)
SINCE = utcnow() - timedelta(hours=1)

TEXT = """<title>怎么做好评测-示例</title>

- 作者：读者
- 日期：2026-12-21

# 第一部分：理解

## 第 1 章：判分

### 1.1 用评审模型
让评审比较两份输出。多数投票不再更准 [[2]](https://example.org/vote)。

![图 1](https://img.example.org/a.png)

```python
print(1)
```

### 1.2 Acme 的做法
Acme 用评审模型给客服 agent 打分，一致率 0.81 [1]。

## 第 2 章：别的
顺带一句。

# 附录 D：术语表

## D.1 术语
LLM：大语言模型。

# H 完整参考文献

[1] Judging papers. Acme, 2026. [Paper](https://acme.example.com/paper)
[2] Voting. Bo et al. [链接](https://example.org/vote)
[3] No title link [链接](https://example.org/none)
"""

ANSWER = {
    "concepts": [
        {
            "name": "LLM-as-judge",
            "name_en": "",
            "kind": "method",
            "subject": True,
            "parent": "eval.method.offline.grading",
            "new_branch": None,
            "points": [
                {
                    "facet": "原理",
                    "text": "让评审比较两份输出。",
                    "quote": "让评审比较两份输出",
                    "section": "1.1",
                    "ref": 2,
                },
                # a reference the list does not have, a sentence far longer than allowed, the same statement again
                {
                    "facet": "局限",
                    "text": "多数投票不再更准。",
                    "quote": "多数投票不再更准 这一句被模型抄得很长很长很长很长很长很长很长很长",
                    "section": "1.1",
                    "ref": 99,
                },
                {
                    "facet": "原理",
                    "text": "让评审比较两份输出。",
                    "quote": "让评审比较两份输出",
                    "section": "1.2",
                    "ref": 1,
                },
            ],
            "dimensions": ["可靠性"],
        }
    ],
    "cases": [
        {
            "team": "Acme Team",
            "title": "Acme 用评审模型给客服 agent 打分",
            "time": "2026-03",
            "section": "1.2",
            "ref": 1,
            "category": "eval.case.chat",
            "new_category": None,
            "scenario": ["客服对话"],
            "approach": ["评审模型打分"],
            "results": ["一致率 0.81"],
            "limits": ["厂商自评"],
            "used": ["LLM-as-judge"],
        }
    ],
}


NOTHING = {"concepts": [], "cases": []}


def _answer(answer):
    return lambda messages: LLMResponse(content=json.dumps(answer, ensure_ascii=False))


def _read(model, services, session, text=TEXT, *, url=URL, answers=None, only=""):
    """Have the 成稿 read, one answer a request (``ANSWER`` by default). The model must be the one the services
    were built around, not the wrapper that counts its tokens."""
    model.steps = [_answer(answer) for answer in (answers or [ANSWER])]
    return import_text(services, session, text, url=url, edition="rev 7", dated_at=DATED, only=only)


def test_a_text_is_read_by_its_sections_and_its_reference_list():
    parsed = parse(TEXT)
    assert parsed["title"] == "怎么做好评测-示例"
    numbered = {section["number"]: section for section in parsed["sections"]}
    assert [part["title"] for part in parsed["sections"] if part["level"] == 1] == [
        "开篇",
        "第一部分：理解",
        "术语表",
        "完整参考文献",
    ]
    assert (numbered["1"]["title"], numbered["1"]["level"]) == ("判分", 2)
    # pictures and code are gone, a citation is a plain number
    assert numbered["1.1"]["text"] == "让评审比较两份输出。多数投票不再更准 [2]。"
    assert numbered["2"]["text"] == "顺带一句。"
    # a glossary and a reference list are left out, each with what stands under it
    assert numbered["D"]["skipped"] == "part" and numbered["D.1"]["skipped"] == "under"
    assert numbered["H"]["skipped"] == "list"
    assert parsed["refs"] == {
        1: {"title": "Paper", "url": "https://acme.example.com/paper", "note": "Judging papers. Acme, 2026."},
        2: {"title": "Voting", "url": "https://example.org/vote", "note": "Bo et al."},
        3: {"title": "No title link", "url": "https://example.org/none", "note": ""},
    }

    # what is read, a few whole sections to a request; one chapter alone when asked for
    class Part:
        def __init__(self, number, text):
            self.number, self.text, self.skipped = number, text, ""

    whole = [Part("1", "a" * 5000), Part("1.1", "b" * 5000), Part("1.2", "c" * 3000), Part("2", "d" * 7000)]
    assert [[part.number for part in chunk] for chunk in groups(whole)] == [["1", "1.1"], ["1.2", "2"]]
    assert [[part.number for part in chunk] for chunk in groups(whole, only="1")] == [["1", "1.1"], ["1.2"]]


def test_one_answer_becomes_statements_with_their_places_and_a_case(settings, web):
    model = ScriptedLLM([])
    services = _live(settings, web, model)
    with services.db.session() as session:
        seed(session)
        session.commit()
        page = _article(session, "The paper the 成稿 cites", url="https://acme.example.com/paper")
        doc, total = _read(model, services, session)
        session.commit()

        assert (doc.title, doc.edition, doc.dated_at, doc.url) == ("怎么做好评测-示例", "rev 7", DATED, URL)
        assert (total["requests"], total["points"], total["merged"], total["cases"], total["cards"]) == (
            1,
            2,
            1,
            1,
            ["LLM-as-judge"],
        )
        card, points = _statements(session, "LLM-as-judge")
        assert card.focus == "eval" and [point.text for point in points] == [
            "让评审比较两份输出。",
            "多数投票不再更准。",
        ]
        # a statement of a 成稿 has no article, and says where in the 成稿 it is written
        assert all(point.item_id is None for point in points)
        places = tree.point_places(session, [point.id for point in points])
        first, second = (places[point.id] for point in points)
        assert [(spot["section"]["number"], spot["ref"]["n"]) for spot in first] == [("1.1", 2), ("1.2", 1)]
        assert first[0]["doc"] == {"id": doc.id, "title": "怎么做好评测-示例", "url": URL}
        # a reference the list does not have is not kept; a long sentence is cut to what a statement shows
        assert second[0]["section"]["number"] == "1.1" and second[0]["ref"] is None
        assert len(second[0]["quote"]) <= 30 and second[0]["quote"].startswith("多数投票不再更准")
        # the reference whose page the library holds points at it
        ref = session.execute(select(KbDocRef).where(KbDocRef.doc_id == doc.id, KbDocRef.n == 1)).scalars().one()
        assert ref.item_id == page.id
        # the case: the reader's own selection, so never asked about, recorded under the 成稿 and placed in it
        case = session.execute(select(KbCase).where(KbCase.doc_id == doc.id)).scalars().one()
        assert case.reviewed_at is not None and case.title == "Acme 用评审模型给客服 agent 打分"
        assert case.published_at == datetime(2026, 3, 1)
        assert {
            spot["section"]["number"]
            for point in session.execute(select(KbPoint).where(KbPoint.case_id == case.id)).scalars()
            for spot in tree.point_places(session, [point.id])[point.id]
        } == {"1.2"}

        # the pages: what stands on the tree from the 成稿, by section
        listed = docs.listing(session)["docs"]
        assert [(row["id"], row["counts"]) for row in listed] == [
            (doc.id, {"points": 2, "cards": 1, "stale": 0, "cases": 1, "sections": 6})
        ]
        detail = docs.detail(session, doc)
        by_number = {section["number"]: section for section in detail["sections"]}
        assert [line["text"] for line in by_number["1.1"]["points"]] == ["让评审比较两份输出。", "多数投票不再更准。"]
        assert by_number["1.1"]["points"][0]["card"]["name"] == "LLM-as-judge"
        assert by_number["1.1"]["points"][0]["ref"]["n"] == 2 and by_number["1.2"]["points"][0]["stale"] is None
        assert [case_["team"] for case_ in by_number["1.2"]["cases"]] == ["Acme Team"]
        assert by_number["D"]["points"] == [] and by_number["H"]["skipped"] == "list"
        # the card counts the 成稿 among what it rests on
        card_data = tree.card_detail(session, card)
        assert (
            card_data["docs"] == [{"id": doc.id, "title": "怎么做好评测-示例", "url": URL}]
            and card_data["articles"] == []
        )
        assert tree.case_detail(session, case)["doc"]["section"] == "1.2"


def test_a_new_edition_takes_out_what_the_old_one_left(settings, web):
    model = ScriptedLLM([])
    services = _live(settings, web, model)
    with services.db.session() as session:
        seed(session)
        session.commit()
        doc, _ = _read(model, services, session)
        session.commit()
        # read again under the same address, with nothing to keep this time
        _read(model, services, session, answers=[NOTHING])
        session.commit()
        assert session.execute(select(KbDoc).where(KbDoc.url == URL)).scalars().all() == [doc]
        assert (
            session.execute(select(KbPoint).join(KbDocPlace, KbDocPlace.point_id == KbPoint.id)).scalars().all() == []
        )
        assert session.execute(select(KbCase).where(KbCase.doc_id == doc.id)).scalars().all() == []
        # a card left with nothing goes off the tree, as one the machine emptied
        card = nodes.find_card(session, "LLM-as-judge")
        assert card.status == "archived" and card.retired_by == nodes.EMPTY
        assert docs.listing(session)["docs"][0]["counts"]["points"] == 0


def test_a_new_edition_leaves_what_articles_wrote_on_a_card(settings, web):
    model = ScriptedLLM([])
    services = _live(settings, web, model)
    with services.db.session() as session:
        seed(session)
        session.commit()
        article = _article(session)
        extract.apply_extraction(
            session,
            article,
            {"concepts": [_concept("LLM-as-judge", points=(("原理", "先试单个强评审。"),))], "practice": None},
        )
        session.commit()
        _read(model, services, session)
        session.commit()
        card, points = _statements(session, "LLM-as-judge")
        assert len(points) == 3
        _read(model, services, session, answers=[NOTHING])
        session.commit()
        card, points = _statements(session, "LLM-as-judge")
        # the card stays, with the article's statement alone
        assert card.status == "active" and [point.item_id for point in points] == [article.id]


def test_a_chapter_read_again_replaces_only_what_it_wrote(settings, web):
    model = ScriptedLLM([])
    services = _live(settings, web, model)
    with services.db.session() as session:
        seed(session)
        session.commit()
        doc, _ = _read(model, services, session)
        session.commit()
        rows = select(KbDocSection).where(KbDocSection.doc_id == doc.id).order_by(KbDocSection.sort_order)
        section_ids = [row.id for row in session.execute(rows).scalars()]
        # the first chapter again, with one other statement in place of the old ones and no case
        again = {
            **ANSWER,
            "cases": [],
            "concepts": [
                {
                    **ANSWER["concepts"][0],
                    "points": [
                        {"facet": "步骤", "text": "先校准评审再上线。", "quote": "先校准", "section": "1.1", "ref": 2}
                    ],
                }
            ],
        }
        _, total = _read(model, services, session, answers=[again], only="1")
        session.commit()
        card, points = _statements(session, "LLM-as-judge")
        assert [point.text for point in points] == ["先校准评审再上线。"]
        assert session.execute(select(KbCase).where(KbCase.doc_id == doc.id)).scalars().all() == []
        # the text itself stays as it was loaded: same sections, same references
        assert [row.id for row in session.execute(rows).scalars()] == section_ids
        assert session.execute(select(KbDocRef).where(KbDocRef.doc_id == doc.id)).scalars().all()
        assert (total["points"], total["cases"], total["requests"]) == (1, 0, 1)
        # what the 成稿 says of itself adds the chapter to the whole reading
        assert (doc.stats["points"], doc.stats["cases"], doc.stats["requests"]) == (3, 1, 2)


def test_a_statement_an_article_made_stays_when_a_成稿_repeats_it(settings, web):
    model = ScriptedLLM([])
    services = _live(settings, web, model)
    with services.db.session() as session:
        seed(session)
        session.commit()
        article = _article(session)  # its statement: 让评审比较两份输出。, the 成稿's first statement word for word
        extract.apply_extraction(session, article, {"concepts": [_concept("LLM-as-judge")], "practice": None})
        session.commit()
        _read(model, services, session)
        session.commit()
        card, points = _statements(session, "LLM-as-judge")
        held = next(point for point in points if point.item_id == article.id)
        # the 成稿 only says where it is written: in 1.1 and in 1.2
        assert len(points) == 2 and [
            spot["section"]["number"] for spot in tree.point_places(session, [held.id])[held.id]
        ] == ["1.1", "1.2"]
        # read again with nothing to keep: the article's statement stays, the places go
        _read(model, services, session, answers=[NOTHING])
        session.commit()
        card, points = _statements(session, "LLM-as-judge")
        assert card.status == "active" and [point.id for point in points] == [held.id]
        assert tree.point_places(session, [held.id]).get(held.id, []) == []


def test_a_statement_of_a_成稿_is_as_old_as_the_earliest_text_that_says_it(settings, web):
    model = ScriptedLLM([])
    services = _live(settings, web, model)
    with services.db.session() as session:
        seed(session)
        session.commit()
        doc, _ = _read(model, services, session)
        session.commit()
        card, (statement, *_) = _statements(session, "LLM-as-judge")
        newer = _article(session, "A newer article", url="https://acme.example.com/newer")
        newer.published_at = datetime(2026, 3, 1)
        extract.apply_extraction(
            session,
            newer,
            {"concepts": [_concept("LLM-as-judge", points=(("原理", "先试单个强评审。"),))], "practice": None},
        )
        older = _article(session, "An older article", url="https://acme.example.com/older")
        older.published_at = datetime(2025, 12, 1)
        extract.apply_extraction(
            session,
            older,
            {"concepts": [_concept("LLM-as-judge", points=(("原理", "多个评审取多数更稳。"),))], "practice": None},
        )
        session.commit()
        assert statement.id in {point.id for point in stale.stale_candidates(session, newer)}
        assert statement.id not in {point.id for point in stale.stale_candidates(session, older)}


def test_the_brief_tells_a_成稿_in_one_line_and_not_as_changes(settings, web):
    model = ScriptedLLM([])
    services = _live(settings, web, model)
    with services.db.session() as session:
        seed(session)
        session.commit()
        doc, _ = _read(model, services, session)
        session.commit()
        card, (statement, *_) = _statements(session, "LLM-as-judge")
        # nothing of it is a change of the day
        assert brief.changes(session, SINCE) == {}
        asked = len(model.calls)
        written = brief.write(
            services, session, Run(type="radar", scope="industry", question="q"), SourceRegistry(), SINCE, []
        )
        assert [(line["kind"], line["text"]) for line in written["lines"]] == [
            (
                "doc",
                "成稿《怎么做好评测-示例》（rev 7）读进了知识层：2 条知识点，落在 1 张卡上，其中 1 张是新卡；"
                "1 个实践案例。",
            )
        ]
        assert written["lines"][0]["doc"] == {
            "id": doc.id,
            "title": "怎么做好评测-示例",
            "url": URL,
            "edition": "rev 7",
        }
        assert written["counts"] == {"card_new": 0, "case": 0, "card_updated": 0, "stale": 0, "doc": 1, "background": 0}
        assert brief.preview(written) == "读入 1 篇成稿。背景消息 0 条。"
        assert len(model.calls) == asked
        # the line is by rule: the model is not asked for it

        # an article showing one of its statements to be out of date is news
        newer = _article(session, "A newer article", url="https://acme.example.com/newer")
        extract.apply_extraction(
            session,
            newer,
            {"concepts": [_concept("LLM-as-judge", points=(("原理", "先试单个强评审。"),))], "practice": None},
        )
        statement.stale_by, statement.stale_why, statement.stale_at = newer.id, "成对比较更稳", utcnow()
        session.commit()
        targets = brief.changes(session, SINCE)
        assert set(targets) == {f"card:{card.id}", f"stale:{statement.id}"}
        # the card is new since the issue before, and its line is written from the article's statement
        assert targets[f"card:{card.id}"]["kind"] == "card_new"
        assert targets[f"card:{card.id}"]["points"][0][1] == newer
        assert targets[f"stale:{statement.id}"]["place"]["section"]["number"] == "1.1"

        shown: list[dict] = []

        def line(messages):
            blocks = json.loads(messages[-1]["content"].split("\n", 1)[1])
            shown.extend(blocks)
            return LLMResponse(content=json.dumps({"lines": []}, ensure_ascii=False))

        model.steps = [line]
        written = brief.write(
            services, session, Run(type="radar", scope="industry", question="q"), SourceRegistry(), SINCE, []
        )
        by_kind = {line_["kind"]: line_ for line_ in written["lines"]}
        assert set(by_kind) == {"card_new", "stale", "doc"}
        assert by_kind["stale"]["text"] == "LLM-as-judge里「让评审比较两份输出。」已被取代 [1]"
        assert by_kind["stale"]["doc"] is None and by_kind["doc"]["doc"]["id"] == doc.id
        marked = next(block for block in shown if block["kind"] == "过时")
        assert marked["written_in"] == "读者的成稿《怎么做好评测-示例》§1.1"
        assert written["counts"] == {"card_new": 1, "case": 0, "card_updated": 0, "stale": 1, "doc": 1, "background": 0}


def test_a_statement_of_a_成稿_is_found_by_what_it_cites(settings, web):
    model = ScriptedLLM([])
    services = _live(settings, web, model)
    with services.db.session() as session:
        seed(session)
        session.commit()
        _read(model, services, session)
        session.commit()
        # the reference it cites is not in the library: an answer cannot cite the statement
        assert tree.search_points(session, "比较两份输出") == []
        _article(session, "Voting, the paper", url="https://example.org/vote/")
        session.commit()
        # read again once the library holds that page: the reference now points at it
        _read(model, services, session)
        session.commit()
        (found, *_) = tree.search_points(session, "比较两份输出")
        assert found["text"] == "让评审比较两份输出。" and found["doc"]["title"] == "怎么做好评测-示例"


def test_the_pages_list_the_成稿(client):
    assert client.get("/api/kb/docs").json() == {"docs": []}
    assert client.get("/api/kb/docs/none").status_code == 404

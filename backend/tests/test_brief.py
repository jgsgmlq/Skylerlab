"""The daily brief (ADR 0009): what counts as a change since the issue before, what the model is shown, and
what a line looks like when the model wrote it and when it did not."""

from __future__ import annotations

import json
from datetime import timedelta

from sqlalchemy import select

from app.llm.base import LLMResponse
from app.models import KbCase, Run
from app.prompts import BRIEF_SYSTEM
from app.search.base import SearchHit
from app.seed import seed
from app.services import brief, kb
from app.services.agent import SourceRegistry
from app.services.ingest import ingest_hits
from app.utils import utcnow
from tests.fixtures import ScriptedLLM
from tests.test_kb import _PRACTICE, _article, _concept, _live, _statements

SINCE = utcnow() - timedelta(hours=1)


def _tree(session) -> dict:
    """A card that got a statement and a case since ``SINCE``, a card made since, and a statement of the
    first card that the newer article shows to be out of date."""
    older = _article(session, "How we judged agents last year", url="https://acme.example.com/old")
    kb.apply_extraction(session, older, {"concepts": [_concept("LLM-as-judge")], "practice": None})
    card, (held,) = _statements(session, "LLM-as-judge")
    card.created_at = held.created_at = SINCE - timedelta(minutes=30)  # the issue before reported these
    newer = _article(session, "Another take on judging", url="https://acme.example.com/newer")
    kb.apply_extraction(
        session,
        newer,
        {"concepts": [_concept("LLM-as-judge", points=(("原理", "先试单个强评审。"),))], "practice": _PRACTICE},
    )
    third = _article(session, "Pass@k in practice", url="https://acme.example.com/passk")
    kb.apply_extraction(session, third, {"concepts": [_concept("Pass@k")], "practice": None})
    passk, _ = _statements(session, "Pass@k")
    case = session.execute(select(KbCase).where(KbCase.title == _PRACTICE["title"])).scalars().one()
    held.stale_by, held.stale_why, held.stale_at = newer.id, "多数投票不再更准", utcnow()
    session.commit()
    return {"card": card, "held": held, "newer": newer, "third": third, "passk": passk, "case": case}


def _news(session, title: str, attention: float, *, focus: str = "background", suffix: str = "", address: str = ""):
    item = ingest_hits(
        session,
        [
            SearchHit(
                title=title,
                url=address or f"https://news.example.com/{abs(hash(title + suffix))}",
                snippet="What happened.",
                source_name="News",
                source_type="news",
            )
        ],
    ).items[0]
    item.focus, item.attention_score = focus, attention
    session.commit()
    return item


def test_the_brief_counts_what_the_tree_gained_since_the_issue_before(settings, web):
    model = ScriptedLLM([])
    services = _live(settings, web, model)
    with services.db.session() as session:
        seed(session)
        session.commit()
        tree = _tree(session)
        targets = brief.changes(session, SINCE)
        assert {key: target["kind"] for key, target in targets.items()} == {
            f"card:{tree['card'].id}": "card_updated",
            f"card:{tree['passk'].id}": "card_new",
            f"case:{tree['case'].id}": "case",
            f"stale:{tree['held'].id}": "stale",
        }
        (point, article), *rest = targets[f"card:{tree['card'].id}"]["points"]
        assert not rest and point.text == "先试单个强评审。" and article == tree["newer"]  # not the older one
        stale = targets[f"stale:{tree['held'].id}"]
        assert stale["by"] == tree["newer"] and stale["card"] == tree["card"]
        assert targets[f"case:{tree['case'].id}"]["points"][0][1] == tree["newer"]

        # with nothing since there is nothing to ask about
        empty = brief.write(
            services, session, Run(type="radar", scope="industry", question="q"), SourceRegistry(), utcnow(), []
        )
        assert empty["lines"] == [] and empty["counts"]["background"] == 0 and model.calls == []


def test_a_line_is_the_models_conclusion_and_what_it_leaves_out_is_its_first_statement(settings, web):
    shown: list[list[dict]] = []

    def line(messages):
        blocks = json.loads(messages[-1]["content"].split("\n", 1)[1])
        shown.append(blocks)
        updated = next(block for block in blocks if block["kind"] == "更新的卡")
        return LLMResponse(
            content=json.dumps(
                {
                    "lines": [
                        {"id": updated["id"], "text": "多数投票不再更准 [98]"},
                        {"id": "card:not-asked", "text": "不在这次变化里"},
                    ]
                },
                ensure_ascii=False,
            )
        )

    model = ScriptedLLM([line])
    services = _live(settings, web, model)
    with services.db.session() as session:
        seed(session)
        session.commit()
        tree = _tree(session)
        collected = [
            _news(session, "OpenAI ships a new agent", 9.0),
            _news(session, "OpenAI ships a new agent", 8.0, suffix="again"),  # the same story twice
            _news(session, "OpenAI ships a new agent again", 7.5, address="https://news.example.com/story/"),
            _news(session, "OpenAI ships it once more", 7.4, address="https://news.example.com/story"),
            _news(session, "Claude adds a skill", 4.0),
            # first-hand: the tree takes it, and it is no headline
            _news(session, "How we build agents", 7.0, focus="build"),
        ]
        written = brief.write(
            services, session, Run(type="radar", scope="industry", question="q"), SourceRegistry(), SINCE, collected
        )

    assert model.calls[0]["messages"][0] == {"role": "system", "content": BRIEF_SYSTEM}
    assert [line["kind"] for line in written["lines"]] == ["card_new", "case", "card_updated", "stale"]
    by_kind = {line["kind"]: line for line in written["lines"]}
    # what the model wrote is kept, a number nobody handed out is marked, a target not asked about is dropped
    assert by_kind["card_updated"]["text"] == "多数投票不再更准 [未核实]" and by_kind["card_updated"]["cites"] == []
    # the rest is written from the first statement, and cites its article
    card_line = by_kind["card_new"]
    assert card_line["text"] == "新卡「Pass@k」：让评审比较两份输出。 [1]"
    assert card_line["card"] == {
        "id": tree["passk"].id,
        "name": "Pass@k",
        "card_kind": "方法卡",
        "path": card_line["card"]["path"],
    }
    recorded = by_kind["case"]
    assert recorded["text"] == f"Acme Team：{_PRACTICE['title']}：一致率 0.81 [2]" and recorded["cites"] == [2]
    assert recorded["case"] == {"id": tree["case"].id, "team": "Acme Team", "title": _PRACTICE["title"]}
    assert by_kind["stale"]["text"] == "LLM-as-judge里「让评审比较两份输出。」已被取代 [2]"
    assert by_kind["stale"]["point"]["id"] == tree["held"].id and by_kind["stale"]["card"]["id"] == tree["card"].id
    assert written["unknown_citations"] == [98]
    assert set(written["cited"]) == {tree["newer"].id, tree["third"].id}

    # what the model was shown: the card's new statement with its article's number, and those articles
    fresh, updated, case, stale = shown[0]
    assert updated["kind"] == "更新的卡" and updated["name"] == "LLM-as-judge"
    assert updated["path"].startswith("测评 › ") and updated["path"].endswith(" › 判分方式")
    assert updated["statements"] == ["先试单个强评审。 [2]"]
    assert updated["sources"] == [{"cite": 2, "title": "Another take on judging", "source": "Acme Engineering"}]
    assert fresh["kind"] == "新卡" and case["team"] == "Acme Team" and case["title"] == _PRACTICE["title"]
    assert stale["why"] == "多数投票不再更准" and stale["replaced_by"] == "Another take on judging [2]"

    # background: the most talked-about first, one entry per story (by title and by address), nothing first-hand
    assert [row["title"] for row in written["background"]] == ["OpenAI ships a new agent", "Claude adds a skill"]
    assert written["counts"] == {"card_new": 1, "card_updated": 1, "case": 1, "stale": 1, "doc": 0, "background": 2}
    assert brief.preview(written) == (
        "新增 1 张卡片、更新 1 张卡片、记下 1 个实践案例、1 条知识点标为过时。背景消息 2 条。"
    )


def test_the_preview_names_only_what_there_is():
    assert brief.preview({"counts": {"card_new": 2, "case": 0, "card_updated": 0, "stale": 0, "background": 7}}) == (
        "新增 2 张卡片。背景消息 7 条。"
    )
    assert brief.preview({"counts": {"background": 3}}) == "知识树没有变化。背景消息 3 条。"
    assert brief.preview({}) == "知识树没有变化。背景消息 0 条。"

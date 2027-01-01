"""The daily brief (ADR 0009): what counts as a change since the issue before, what the model is shown, and
what a line looks like when the model wrote it and when it did not. The article written from the lines (ADR 0011):
what it is shown, what of its reply is kept, what an issue looks like when there is none, and how old issues
get theirs."""

from __future__ import annotations

import json
from datetime import timedelta

import pytest
from sqlalchemy import select

from app.base.agent import SourceRegistry
from app.base.llm.base import LLMError, LLMResponse
from app.base.search.base import SearchHit
from app.base.utils import iso, utcnow
from app.collect.ingest import ingest_hits
from app.knowledge import extract
from app.models import KbCase, Run
from app.pipeline import brief
from app.pipeline.prompts import ARTICLE_SYSTEM, BRIEF_SYSTEM
from app.pipeline.seed import seed
from tests.fixtures import ScriptedLLM
from tests.test_kb import _PRACTICE, _article, _concept, _live, _statements

SINCE = utcnow() - timedelta(hours=1)


def _tree(session) -> dict:
    """A card that got a statement and a case since ``SINCE``, a card made since, and a statement of the
    first card that the newer article shows to be out of date."""
    older = _article(session, "How we judged agents last year", url="https://acme.example.com/old")
    extract.apply_extraction(session, older, {"concepts": [_concept("LLM-as-judge")], "practice": None})
    card, (held,) = _statements(session, "LLM-as-judge")
    card.created_at = held.created_at = SINCE - timedelta(minutes=30)  # the issue before reported these
    newer = _article(session, "Another take on judging", url="https://acme.example.com/newer")
    extract.apply_extraction(
        session,
        newer,
        {"concepts": [_concept("LLM-as-judge", points=(("原理", "先试单个强评审。"),))], "practice": _PRACTICE},
    )
    third = _article(session, "Pass@k in practice", url="https://acme.example.com/passk")
    extract.apply_extraction(session, third, {"concepts": [_concept("Pass@k")], "practice": None})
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


def _written(services, session, model, collected, registry=None):
    """The brief of an issue over the tree of ``_tree``, with what was said while it was written."""
    events: list[tuple[str, str]] = []
    written = brief.write(
        services,
        session,
        Run(type="radar", scope="industry", question="q"),
        registry if registry is not None else SourceRegistry(),
        SINCE,
        collected,
        emit=lambda kind, message, data=None: events.append((kind, message)),
    )
    return written, events


def test_the_article_is_written_from_the_lines_and_keeps_to_them(settings, web):
    def line(messages):
        blocks = json.loads(messages[-1]["content"].split("\n", 1)[1])
        updated = next(block for block in blocks if block["kind"] == "更新的卡")
        return LLMResponse(content=json.dumps({"lines": [{"id": updated["id"], "text": "多数投票不再更准 [2]"}]}))

    shown: dict = {}

    def article(messages):
        shown.update(json.loads(messages[-1]["content"].split("\n", 1)[1]))
        fresh, case, updated, stale = (row["id"] for row in shown["lines"])
        return LLMResponse(
            content=json.dumps(
                {
                    "title": "评审怎么用 [card:01NOTANUMBER]：先试单个强评审",
                    "lead": "今天最值得看的是评审怎么用：先试单个强评审，多数投票不再更准 [2]。",
                    "sections": [
                        {
                            "title": "判分方式",
                            "text": "两篇文章讲的是同一件事。\n\n多数投票不再更准 [2]，先试单个强评审 [77]。",
                            "lines": [updated, "card:not-a-line"],
                        },
                        {"title": "没有正文", "text": "  ", "lines": [fresh]},
                        {
                            "title": "Acme 的做法",
                            "text": "Acme Team 用评审模型给客服 agent 打分，一致率 0.81 [2]。",
                            "lines": [case, fresh, case],
                        },
                    ],
                    "closing": "OpenAI 发布了新的 agent [4]。",
                },
                ensure_ascii=False,
            ),
            usage={"prompt_tokens": 300, "completion_tokens": 120},
        )

    model = ScriptedLLM([line, article])
    model.script_article = True
    services = _live(settings, web, model)
    with services.db.session() as session:
        seed(session)
        session.commit()
        tree = _tree(session)
        news = [_news(session, "OpenAI ships a new agent", 9.0), _news(session, "Claude adds a skill", 4.0)]
        written, events = _written(services, session, model, news)

    assert [call["messages"][0]["content"] for call in model.calls] == [BRIEF_SYSTEM, ARTICLE_SYSTEM]
    article = written["article"]
    assert article["title"] == "评审怎么用：先试单个强评审"  # the bracket comes out of a title too
    assert article["lead"] == "今天最值得看的是评审怎么用：先试单个强评审，多数投票不再更准 [2]。"
    # the paragraphs are kept apart, a number nobody handed out is marked, and a line that is not there is dropped
    (first, second) = article["sections"]
    assert first["title"] == "判分方式"
    assert first["text"] == "两篇文章讲的是同一件事。\n\n多数投票不再更准 [2]，先试单个强评审 [未核实]。"
    assert first["lines"] == [f"card:{tree['card'].id}"]
    assert second["lines"] == [f"case:{tree['case'].id}", f"card:{tree['passk'].id}"]  # each once
    assert article["closing"] == "OpenAI 发布了新的 agent [4]。"
    # the article's citations count as the brief's: the headline it cites is among the cited, and nowhere before
    assert written["cited"] == [tree["third"].id, tree["newer"].id, news[0].id]
    assert written["unknown_citations"] == [77]
    assert [row["id"] for row in written["background"]] == [item.id for item in news]
    assert [line["id"] for line in written["lines"]] == [
        f"card:{tree['passk'].id}",
        f"case:{tree['case'].id}",
        f"card:{tree['card'].id}",
        f"stale:{tree['held'].id}",
    ]
    assert events[-1][1].startswith("简报：") and not any(kind == "warn" for kind, _ in events)

    # what the article's model was shown: each line with its id and what it is about; the headlines are numbered after
    # every article a line was shown with, the article of the outdated statement included
    fresh, case, updated, stale = shown["lines"]
    assert fresh["kind"] == "新卡" and fresh["card"] == "Pass@k"
    assert fresh["path"].startswith("测评 › ")
    assert fresh["text"] == "新卡「Pass@k」：让评审比较两份输出。 [1]"
    assert case["kind"] == "实践案例" and case["team"] == "Acme Team" and case["case"] == _PRACTICE["title"]
    assert updated["kind"] == "更新的卡" and updated["card"] == "LLM-as-judge" and updated["path"].startswith("测评 › ")
    assert stale["kind"] == "过时" and stale["card"] == "LLM-as-judge" and "path" not in stale
    assert shown["background"] == [
        {"cite": 4, "title": "OpenAI ships a new agent", "source": "News", "date": "", "summary": "What happened."},
        {"cite": 5, "title": "Claude adds a skill", "source": "News", "date": "", "summary": "What happened."},
    ]


def _lines_then(nothing_to_show):
    """A model that writes no line, and for the article raises or answers with nothing to show."""

    def answer(messages):
        if messages[-1]["content"].startswith("这一期的简报材料："):
            return nothing_to_show(messages)
        return LLMResponse(content='{"lines": []}')

    return answer


def _cannot(_messages):
    raise LLMError("模型服务超时")


def _empty(_messages):
    return LLMResponse(content="{}")


@pytest.mark.parametrize("answer, why", [(_lines_then(_cannot), "模型服务超时"), (_lines_then(_empty), None)])
def test_an_article_the_model_did_not_write_leaves_the_lines_alone(settings, web, answer, why):
    model = ScriptedLLM([answer, answer])
    model.script_article = True
    services = _live(settings, web, model)
    with services.db.session() as session:
        seed(session)
        session.commit()
        tree = _tree(session)
        news = [_news(session, "OpenAI ships a new agent", 9.0)]
        written, events = _written(services, session, model, news)

    assert written["article"] is None
    assert [line["kind"] for line in written["lines"]] == ["card_new", "case", "card_updated", "stale"]
    assert set(written["cited"]) == {tree["third"].id, tree["newer"].id}  # the lines', and not the headline's
    warnings = [message for kind, message in events if kind == "warn"]
    assert len(warnings) == 1 and "正文没有写成" in warnings[0]
    assert (why in warnings[0]) if why else warnings[0].endswith("只列出知识树上的变化")


# cites what its lines cite already
BARE = {"title": "评审多了一张卡", "lead": "评审这一期多了一张卡 [1]。", "sections": [], "closing": ""}
WITH_HEADLINE = {
    "title": "评审多了一张卡",
    "lead": "评审这一期多了一张卡。",
    "sections": [],
    "closing": "OpenAI 发布了新的 agent [3]。",
}


def _material(messages) -> dict:
    """What an ask for the article shows, the first line of its prompt being only a heading."""
    return json.JSONDecoder().raw_decode(messages[-1]["content"].split("\n", 1)[1])[0]


def _citing(replies: list[dict], shown: list[str]):
    """A model that writes no line, and answers each ask for the article with the next of ``replies``."""

    def answer(messages):
        prompt = messages[-1]["content"]
        if not prompt.startswith("这一期的简报材料："):
            return LLMResponse(content='{"lines": []}')
        shown.append(prompt)
        return LLMResponse(content=json.dumps(replies.pop(0)))

    return answer


BY_ID = {"lead": "评审这一期多了一张卡 [card:01NOTANUMBER]。", "sections": [], "closing": ""}


def test_an_article_that_cites_a_line_by_its_id_is_asked_for_again(settings, web):
    """A line with no number of its own, a 成稿 read in, carries nothing but its id. A model that then puts ids
    where citations belong is told so once, and what it writes then is kept."""
    shown: list[str] = []
    answer = _citing([BY_ID, {"lead": "评审这一期多了一张卡 [2]。", "sections": [], "closing": ""}], shown)
    model = ScriptedLLM([answer] * 3)
    model.script_article = True
    services = _live(settings, web, model)
    with services.db.session() as session:
        seed(session)
        session.commit()
        tree = _tree(session)
        news = [_news(session, "OpenAI ships a new agent", 9.0)]
        written, events = _written(services, session, model, news)

    assert written["article"]["lead"] == "评审这一期多了一张卡 [2]。"
    # the material is shown again as it was; what went wrong is said in the system prompt
    assert shown == [shown[0], shown[0]]
    systems = [call["messages"][0]["content"] for call in model.calls[1:]]
    assert systems == [ARTICLE_SYSTEM, ARTICLE_SYSTEM + brief.AGAIN]
    assert written["cited"] == [tree["third"].id, tree["newer"].id] and written["unknown_citations"] == []
    said = [message for kind, message in events if kind == "status"]
    assert said[-2] == "正文的引用没有写成编号，再问一次" and not any(kind == "warn" for kind, _ in events)


@pytest.mark.parametrize("again", [BY_ID, {}])
def test_an_article_still_cited_by_id_loses_the_ids_and_says_so(settings, web, again):
    """Asked twice and still cited by id: the ids come out of the text, the lines below carry the citations, and
    the timeline says so. A second answer with nothing to show leaves the first in place."""
    shown: list[str] = []
    model = ScriptedLLM([_citing([BY_ID, again], shown)] * 3)
    model.script_article = True
    services = _live(settings, web, model)
    with services.db.session() as session:
        seed(session)
        session.commit()
        _tree(session)
        written, events = _written(services, session, model, [_news(session, "OpenAI ships a new agent", 9.0)])

    assert written["article"]["lead"] == "评审这一期多了一张卡。"  # the id and the space before the full stop
    assert len(shown) == 2
    assert [message for kind, message in events if kind == "warn"] == ["正文里有引用没有写成编号，出处看下面的列表"]


def test_a_bracket_that_holds_no_number_comes_out_and_costs_no_second_ask(settings, web):
    """The model may copy a rule into the text as a bracketed note. A bracket that is no number is removed where
    it stands; the article is kept, and the model is not asked again."""
    noted = {
        "lead": "成稿读进了知识层 [成稿的行没有编号，不写方括号]。",
        "sections": [{"title": "判分", "text": "先试单个强评审 [2]。", "lines": []}],
        "closing": "",
    }
    shown: list[str] = []
    model = ScriptedLLM([_citing([noted], shown)] * 3)
    model.script_article = True
    services = _live(settings, web, model)
    with services.db.session() as session:
        seed(session)
        session.commit()
        _tree(session)
        written, events = _written(services, session, model, [_news(session, "OpenAI ships a new agent", 9.0)])

    assert written["article"]["lead"] == "成稿读进了知识层。"
    assert written["article"]["sections"] == [{"title": "判分", "text": "先试单个强评审 [2]。", "lines": []}]
    assert len(shown) == 1 and not any(kind == "warn" for kind, _ in events)


def test_old_issues_get_their_article_from_what_they_stored(settings, web):
    """An issue stored before the article has none, and its lines have no id. Both are made good when its
    article is written, with the numbers its sources had; a headline no line cites gets one after them. An
    issue that has an article, one from before the lines, and one of demo mode are left alone."""

    def says(reply):
        def article(messages):
            shown.append(_material(messages))
            return LLMResponse(content=json.dumps(reply), usage={"prompt_tokens": 300, "completion_tokens": 120})

        return article

    def titles(reply):
        def title(messages):
            titled.append(_material(messages))
            return LLMResponse(content=json.dumps(reply), usage={"prompt_tokens": 100, "completion_tokens": 20})

        return title

    shown: list[dict] = []
    titled: list[dict] = []
    steps = [says(BARE), says(WITH_HEADLINE), LLMResponse(content="{}"), titles({"title": "补上的标题"}), says(BARE)]
    model = ScriptedLLM(steps)
    model.script_article = True
    services = _live(settings, web, model)
    with services.db.session() as session:
        seed(session)
        session.commit()
        tree = _tree(session)
        news = _news(session, "OpenAI ships a new agent", 9.0)
        hour = timedelta(hours=1)
        sources = [
            {"n": 1, "item_id": tree["third"].id, "title": "Pass@k in practice", "url": tree["third"].url},
            {"n": 2, "item_id": tree["newer"].id, "title": "Another take on judging", "url": tree["newer"].url},
        ]
        stored = {
            "since": iso(SINCE),
            "counts": {"card_new": 1, "card_updated": 0, "case": 0, "stale": 1, "background": 1},
            "lines": [
                {
                    "kind": "card_new",
                    "text": "新卡「Pass@k」：让评审比较两份输出。 [1]",
                    "cites": [1],
                    "items": [tree["third"].id],
                    "card": {"id": tree["passk"].id, "name": "Pass@k", "card_kind": "方法卡", "path": ["测评"]},
                    "case": None,
                    "point": None,
                },
                {
                    "kind": "stale",
                    "text": "LLM-as-judge里「让评审比较两份输出。」已被取代 [2]",
                    "cites": [2],
                    "items": [tree["newer"].id],
                    "card": {"id": tree["card"].id, "name": "LLM-as-judge", "card_kind": "概念卡", "path": ["测评"]},
                    "case": None,
                    "point": {"id": tree["held"].id, "text": "让评审比较两份输出。"},
                },
            ],
            "background": [{"id": news.id, "title": news.title, "url": news.url}],
        }
        quiet = {**stored, "background": []}

        def issue(hours_ago, result):
            run = Run(
                type="radar",
                scope="industry",
                question=f"the issue {hours_ago} hours ago",
                status="completed",
                finished_at=utcnow() - hours_ago * hour,
                result=result,
                prompt_tokens=1000,
                completion_tokens=400,
                total_tokens=1400,
            )
            session.add(run)
            return run

        first = issue(
            1,
            {"mode": "live", "sources": sources, "cited": [tree["third"].id], "unknown_citations": [], "brief": quiet},
        )
        second = issue(2, {"mode": "live", "sources": sources, "cited": [tree["third"].id], "brief": stored})
        third = issue(3, {"mode": "live", "sources": sources, "cited": [], "brief": quiet})
        written_one = {"lead": "写过了。", "sections": [], "closing": ""}
        kept_one = {"lines": stored["lines"], "article": written_one}
        has = issue(4, {"mode": "live", "sources": sources, "brief": kept_one})
        early = issue(5, {"mode": "live", "digest": "要点", "brief": {"counts": {"background": 3}}})  # before the lines
        demo = issue(6, {"mode": "demo", "brief": {"lines": stored["lines"]}})
        session.commit()

        # the newest alone: its brief is the only thing that changes, and it reaches the database
        assert brief.rewrite_articles(services, session, limit=1) == {"written": 1, "unwritten": 0, "titled": 0}

        session.refresh(first)
        kept = first.result["brief"]
        assert [line["id"] for line in kept["lines"]] == [f"card:{tree['passk'].id}", f"stale:{tree['held'].id}"]
        assert kept["article"] == BARE and kept["background"] == []
        assert [row["n"] for row in first.result["sources"]] == [1, 2] and first.result["cited"] == [tree["third"].id]
        # what the call used is added onto what the scan had used
        assert (first.prompt_tokens, first.completion_tokens, first.total_tokens) == (1300, 520, 1820)
        fresh, outdated = shown[0]["lines"]
        assert fresh["id"] == f"card:{tree['passk'].id}"
        assert fresh["text"] == "新卡「Pass@k」：让评审比较两份输出。 [1]"
        assert outdated["id"] == f"stale:{tree['held'].id}" and outdated["kind"] == "过时"
        assert shown[0]["background"] == []

        # the rest, newest first: the second cites its headline, numbered after the sources it had; the third
        # gets nothing from the model; the fourth has an article from before there were titles, and is asked for
        # the title alone; the others are not asked about
        assert brief.rewrite_articles(services, session) == {"written": 1, "unwritten": 1, "titled": 1}
        assert len(model.calls) == 4
        session.refresh(second)
        assert second.result["brief"]["article"] == WITH_HEADLINE
        assert [row["n"] for row in second.result["sources"]] == [1, 2, 3]
        assert second.result["sources"][2]["item_id"] == news.id
        assert second.result["cited"] == [tree["third"].id, news.id]
        assert (second.prompt_tokens, second.total_tokens) == (1300, 1820)
        assert shown[1]["background"] == [
            {"cite": 3, "title": news.title, "source": "News", "date": "", "summary": "What happened."}
        ]
        assert titled == [
            {"lead": "写过了。", "sections": []}
        ]  # the article's lead and its sections' titles are all the model is shown
        for run in (third, early, demo):
            session.refresh(run)
            assert run.total_tokens == 1400
        session.refresh(has)
        assert has.result["brief"]["article"] == {**written_one, "title": "补上的标题"} and has.total_tokens == 1520
        assert "article" not in third.result["brief"]

        # an issue named by its id is written again, article or not; a name that is no issue writes nothing
        assert brief.rewrite_articles(services, session, only=has.id) == {"written": 1, "unwritten": 0, "titled": 0}
        session.refresh(has)
        assert has.result["brief"]["article"] == BARE and has.total_tokens == 1940  # the scan, the title, the article
        assert [line["id"] for line in has.result["brief"]["lines"]] == [
            f"card:{tree['passk'].id}",
            f"stale:{tree['held'].id}",
        ]
        assert brief.rewrite_articles(services, session, only="01NOTANISSUE") == {
            "written": 0,
            "unwritten": 0,
            "titled": 0,
        }

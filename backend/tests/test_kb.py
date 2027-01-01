"""The knowledge layer: the intake judgement, the extraction into cards and cases, the tree, and what the
reader changes on it."""

from __future__ import annotations

import json
from datetime import datetime, timedelta

import pytest
from sqlalchemy import func, select

from app import kbcli
from app.base.agent import SourceRegistry, ToolContext, build_tools
from app.base.llm import LLMError
from app.base.llm.base import LLMResponse
from app.base.preferences import save_preferences
from app.base.search.base import SearchHit
from app.base.utils import utcnow
from app.collect import judge
from app.collect.backlog import worth_analysing
from app.collect.ingest import ingest_hits
from app.collect.publishers import PUBLISHERS
from app.collect.radar import create_scan
from app.container import Services
from app.knowledge import cases, extract, filing, nodes, reader, signal, stale, taxonomy, tidy, tree
from app.models import (
    Item,
    ItemAnalysis,
    ItemContent,
    KbCase,
    KbExtraction,
    KbNode,
    KbPoint,
    KbProposal,
    KbSighting,
    kb_node_items,
)
from app.pipeline.analysis import analyze_collected
from app.pipeline.scheduler import Scheduler
from app.pipeline.seed import seed
from tests.fixtures import ScriptedLLM, analysis_data
from tests.test_analysis import _analysis_step

NOTHING = '{"concepts": [], "practice": null}'


def _live(settings, web, model: ScriptedLLM, *, tidy: bool = False, stale: bool = False) -> Services:
    """Services around a scripted model, with the starting rows in place. ``tidy`` lets the calls of the round of
    tidying (filing, leads, proposals) take the scripted steps; without it they are answered empty. ``stale``
    does the same for the 过时 check that follows an extraction."""
    model.script_extraction = True
    model.script_tidy = tidy
    model.script_stale = stale
    built = Services.build(settings, llm=model, http=web.client(), url_resolver=web.resolver)
    built.db.ensure_schema()
    with built.db.session() as session:
        seed(session)
        session.commit()
    return built


def _article(
    session,
    title="How we evaluate our support agent",
    *,
    url="https://acme.example.com/eval",
    focus="eval",
    first_hand=True,
    author="Acme Team",
    text="",
    source_type="blog",
) -> Item:
    """An item as it stands after it was judged and analysed: what the extraction starts from."""
    item = ingest_hits(
        session,
        [
            SearchHit(
                title=title,
                url=url,
                snippet="We graded 400 conversations with a model judge.",
                source_name="Acme Engineering",
                source_type=source_type,
                published_at=utcnow() - timedelta(days=1),
            )
        ],
    ).items[0]
    item.author = author
    item.analysis = ItemAnalysis(
        item_id=item.id,
        analyzer="llm",
        data=analysis_data(
            summary="一轮评测的记录。",
            key_points=["成对比较更稳"],
            evidence={"facts": ["一致率 0.81"], "opinions": [], "community": []},
        ),
    )
    item.analysis_status, item.focus, item.first_hand, item.judged_at = "done", focus, first_hand, utcnow()
    item.extra = {**(item.extra or {}), "intake": {"by": "model", "reason": ""}}
    if text:
        session.add(ItemContent(item_id=item.id, text=text, char_count=len(text), status="ok"))
    session.flush()
    return item


def _concept(
    name,
    *,
    kind="method",
    subject=True,
    parent="eval.method.offline.grading",  # 判分方式, a sub-category a card may hang under
    points=(("原理", "让评审比较两份输出。"),),
    **extra,
):
    concept = {
        "name": name,
        "kind": kind,
        "subject": subject,
        "parent": parent,
        "points": [{"facet": facet, "text": text, "quote": "原文"} for facet, text in points],
    }
    concept.update(extra)
    return concept


def _answer(concepts, practice=None) -> LLMResponse:
    return LLMResponse(content=json.dumps({"concepts": concepts, "practice": practice}, ensure_ascii=False))


def _texts(session, node_id: str, facet: str) -> list[str]:
    rows = session.execute(
        select(KbPoint).where(KbPoint.node_id == node_id, KbPoint.facet == facet).order_by(KbPoint.created_at)
    ).scalars()
    return [row.text for row in rows]


# -- the tree -------------------------------------------------------------------------
def test_the_tree_starts_with_the_two_roots_and_every_designed_category(client):
    data = client.get("/api/kb/tree").json()
    assert [root["name"] for root in data["roots"]] == ["搭建", "测评"]
    build, evaluate = data["roots"]
    assert [child["name"] for child in build["children"]] == [
        "架构",
        "应用与领域系统",
        "框架与运行时",
        "上下文与记忆",
        "工具调用",
        "Harness",
        "Coding agent",
        "工程方法",
        "具体案例",
    ]
    assert [child["key"] for child in build["children"][:2]] == ["build.arch", "build.app"]
    assert build["children"][0]["definition"] == "一个 agent 由哪些部分组成，怎么组织。"
    assert [child["name"] for child in build["children"][0]["children"]] == [
        "单智能体",
        "多智能体",
        "人机协同",
        "部署与运行形态",
    ]
    assert [child["name"] for child in evaluate["children"]] == [
        "测评维度",
        "指标",
        "方法",
        "专项评测",
        "基准",
        "工具",
        "可观测性与失败归因",
        "具体案例",
    ]
    assert len(taxonomy.SLOTS) == 123 and data["counts"] == {
        "branches": 121,
        "cards": 0,
        "points": 0,
        "cases": 0,
        "stale": 0,
        "fresh": 0,
        "new": 0,
        "sources": {"hand": 0, "paper": 0, "repo": 0},
        "retired": {},
    }
    assert data["proposals"] == []
    assert all(root["is_root"] and not root["has_fresh"] and not root["has_new"] for root in data["roots"])
    # the cases are divided by the kind of agent, the same way under both roots
    kinds = [child["name"] for child in _child(evaluate, "具体案例")["children"]]
    assert kinds[:3] == ["Coding agent", "深度研究 agent", "网页操作 agent"]
    assert kinds[-2:] == ["不限类型的实践", "模型与 LLM 应用"]
    assert [child["name"] for child in _child(build, "具体案例")["children"]] == kinds


def test_the_outline_gives_each_category_its_key_and_definition_and_the_readers_own_examples(services):
    with services.db.session() as session:
        seed(session)
        session.commit()
        outline = nodes.outline(session)
        assert "[build.arch.single] 搭建 › 架构 › 单智能体：一个 agent 自己完成任务的架构" in outline
        assert "[eval.method.offline.grading] 测评 › 方法 › 离线测评 › 判分方式：" in outline
        assert "待归类" not in outline and "读者放进来的例子" not in outline
        assert "[build.case" not in outline and "[eval.case" not in outline  # cases hang there, not cards
        article = _article(session)
        extract.apply_extraction(session, article, {"concepts": [_concept("LLM-as-judge")], "practice": None})
        assert "LLM-as-judge" not in nodes.outline(session)  # what the machine filed is no example
        reader.move_node(
            session, nodes.find_card(session, "LLM-as-judge"), taxonomy.by_key(session, "eval.method.offline.design").id
        )
        assert "读者放进来的例子：LLM-as-judge" in nodes.outline(session)
        session.commit()


# -- the intake judgement ---------------------------------------------------------------
def _raw(session, title, source_type="blog", url="https://acme.example.com/a"):
    item = ingest_hits(
        session,
        [
            SearchHit(
                title=title,
                url=url,
                snippet="A post.",
                source_name="Acme Engineering",
                source_type=source_type,
            )
        ],
    ).items[0]
    session.flush()
    return item


def test_the_rules_judge_by_keywords_and_call_papers_repos_and_models_first_hand(services):
    with services.db.session() as session:
        assert judge.rule_judge(_raw(session, "A benchmark for long tasks", url="b1"))[0] == "eval"
        assert judge.rule_judge(_raw(session, "Agent memory design", url="b2"))[0] == "build"
        release = _raw(session, "Introducing Example Model 3", url="b3")
        assert judge.rule_judge(release) == ("background", False, "按关键词判断")
        paper = _raw(session, "Anything at all", source_type="paper", url="https://arxiv.org/abs/2401.00009")
        assert judge.rule_judge(paper)[1] is True
        session.commit()


def test_in_demo_mode_every_item_is_judged_by_the_rules_once(services):
    with services.db.session() as session:
        items = [
            _raw(session, "A benchmark for long tasks", url="d1"),
            _raw(session, "Introducing Example Model 3", url="d2"),
        ]
        session.commit()
        outcome = judge.judge_items(services, session, items)
        assert outcome.judged == 2 and outcome.focus == {"eval": 1, "background": 1}
        assert items[0].extra["intake"] == {"by": "rule", "reason": "按关键词判断"}
        assert items[1].focus == "background" and items[1].first_hand is False
        assert judge.judge_items(services, session, items).judged == 0  # a judged item is not asked again


def test_the_model_judges_each_item_and_what_it_leaves_out_stays_unjudged(settings, web):
    def answering(messages):
        rows = json.loads(messages[-1]["content"].split("判断以下材料：\n", 1)[1])
        answers = {
            "Benchmarks roundup": {"focus": "eval", "first_hand": False, "reason": "盘点别人的基准"},
            "Build notes": {"focus": "build", "first_hand": True},
        }
        return LLMResponse(
            content=json.dumps(
                {"items": [{"id": row["id"], **answers[row["title"]]} for row in rows if row["title"] in answers]},
                ensure_ascii=False,
            )
        )

    model = ScriptedLLM([answering])
    services = _live(settings, web, model)
    with services.db.session() as session:
        roundup = _raw(session, "Benchmarks roundup", url="j1")
        notes = _raw(session, "Build notes", url="j2")
        left_out = _raw(session, "Not answered", url="j3")
        paper = _raw(session, "A paper", source_type="paper", url="https://arxiv.org/abs/2401.00010")
        session.commit()
        outcome = judge.judge_items(services, session, [roundup, notes, left_out])
        assert outcome.judged == 2 and outcome.focus == {"eval": 1, "build": 1}
        assert roundup.focus == "eval" and roundup.first_hand is False
        assert roundup.extra["intake"] == {"by": "model", "reason": "盘点别人的基准"} and roundup.judged_at
        assert notes.first_hand is True
        assert left_out.focus == "" and left_out.judged_at is None  # what the model left out stays unjudged
        prompt = model.calls[0]["messages"][1]["content"]
        assert all(item.title in prompt for item in (roundup, notes, left_out))
        assert model.calls[0]["messages"][0]["content"].startswith("你是 AI 与 agent 领域的收发员")

        # What was left out is asked about again, with what came in since; the two judged before are not.
        def second(messages):
            rows = json.loads(messages[-1]["content"].split("判断以下材料：\n", 1)[1])
            return LLMResponse(
                content=json.dumps(
                    {"items": [{"id": row["id"], "focus": "build", "first_hand": False} for row in rows]}
                )
            )

        model.steps.append(second)
        assert judge.judge_items(services, session, [roundup, notes, left_out, paper]).judged == 2
        asked = json.loads(model.calls[1]["messages"][1]["content"].split("判断以下材料：\n", 1)[1])
        assert [row["title"] for row in asked] == ["Not answered", "A paper"]
        assert left_out.focus == "build" and left_out.first_hand is False
        assert paper.focus == "build" and paper.first_hand is True  # a paper is its authors' own work
        session.commit()


def test_a_model_that_cannot_be_reached_leaves_the_items_unjudged(settings, web, monkeypatch):
    def broken(*_args, **_kwargs):
        raise LLMError("模型没有返回可解析的 JSON")

    services = _live(settings, web, ScriptedLLM([]))
    monkeypatch.setattr(services.analysis_llm, "complete_json", broken)
    with services.db.session() as session:
        items = [_raw(session, "Agent memory design", url="u1")]
        session.commit()
        events: list = []
        assert judge.judge_items(services, session, items, emit=lambda *event: events.append(event)).judged == 0
        assert items[0].focus == "" and events[-1][1].startswith("入库判断失败")
        session.commit()


# -- extraction into cards ----------------------------------------------------------------
def test_an_articles_subject_becomes_a_card_and_its_statements_become_points(services):
    with services.db.session() as session:
        seed(session)
        session.commit()
        article = _article(session)
        stats = extract.apply_extraction(
            session,
            article,
            {
                "concepts": [
                    {
                        "name": "LLM-as-judge",
                        "name_en": "LLM as a judge",
                        "kind": "method",
                        "subject": True,
                        "parent": "eval.method.offline.grading",
                        "dimensions": ["可靠性", "成本"],
                        "points": [
                            {
                                "facet": "原理",
                                "text": "让一个模型按标准给另一个模型的输出打分。",
                                "quote": "a model grades",
                            },
                            {"facet": "步骤", "text": "先写评审标准，再让评审逐条打分。"},
                            {"facet": "原理", "text": "让一个模型按标准给另一个模型的输出打分。"},  # a repeat
                            {"facet": "没有的栏目", "text": "评审的位置中立时更稳。"},  # not a facet of a method card
                            {
                                "facet": "局限",
                                "text": "材料未见代码，接入方式没有说明。",
                            },  # about the article, not the thing
                        ],
                    }
                ],
                "practice": None,
            },
        )
        node = nodes.find_card(session, "LLM as a judge")  # found by its English name too
        assert node is not None
        assert stats == {
            "points": 3,
            "cards": ["LLM-as-judge"],
            "case": 0,
        }  # the fourth statement was about the material
        assert node.card_kind == "method" and node.origin == "ai" and nodes.is_fresh(node)
        assert node.parent_id == taxonomy.by_key(session, "eval.method.offline.grading").id and node.focus == "eval"
        assert node.placed_by == "ai" and node.key == ""  # the machine filed it; a card carries no key
        detail = tree.card_detail(session, node)
        assert [(row["key"], row["label"]) for row in detail["facets"]] == [("principle", "原理"), ("steps", "步骤")]
        principle = detail["facets"][0]["points"]
        assert [row["text"] for row in principle] == [
            "让一个模型按标准给另一个模型的输出打分。",
            "评审的位置中立时更稳。",
        ]
        assert principle[0]["quote"] == "a model grades" and principle[0]["state"] == "single"
        assert principle[0]["item"]["id"] == article.id and principle[0]["item"]["source_name"]
        assert detail["tags"] == sorted(["成本", "可靠性"]) and detail["path"] == [
            "测评",
            "方法",
            "离线测评",
            "判分方式",
        ]
        assert detail["source"] == "hand" and detail["definition"] == ""  # a team's own article; a card defines nothing
        assert [item["id"] for item in detail["articles"]] == [article.id]
        assert (
            detail["used_in"] == []
            and detail["children"] == []
            and detail["facet_options"][1] == {"value": "steps", "label": "步骤"}
        )
        placed = [place["path"] for place in detail["places"] if place["id"] == node.parent_id]
        assert placed == ["测评 › 方法 › 离线测评 › 判分方式"]
        assert node.id not in {place["id"] for place in detail["places"]}
        assert session.execute(select(KbExtraction.item_id)).scalars().all() == [article.id]
        session.commit()


def test_what_a_tool_card_can_do_is_named_by_what_it_is_for(services):
    with services.db.session() as session:
        seed(session)
        session.commit()
        building = _article(session, "A tool for agents", url="https://acme.example.com/t1", focus="build")
        extract.apply_extraction(
            session,
            building,
            {
                "concepts": [
                    _concept(
                        "bob",
                        kind="tool",
                        parent="build.tool.projects",
                        points=(("能做什么", "给 agent 提供 3D 建模。"),),
                    )
                ],
                "practice": None,
            },
        )
        judging = _article(session, "A judge", url="https://acme.example.com/t2")
        extract.apply_extraction(
            session,
            judging,
            {
                "concepts": [
                    _concept(
                        "promptfoo", kind="tool", parent="eval.tool.judge", points=(("能测什么", "按断言检查输出。"),)
                    )
                ],
                "practice": None,
            },
        )
        built = tree.card_detail(session, nodes.find_card(session, "bob"))
        judge = tree.card_detail(session, nodes.find_card(session, "promptfoo"))
        assert [(row["key"], row["label"]) for row in built["facets"]] == [("capability", "能做什么")]
        assert [(row["key"], row["label"]) for row in judge["facets"]] == [("capability", "能测什么")]
        assert built["facet_options"][1]["label"] == "能做什么" and judge["facet_options"][1]["label"] == "能测什么"
        assert built["focus"] == "build" and judge["focus"] == "eval"
        session.commit()


def test_a_card_is_filed_by_its_category_made_on_demand_or_waits_in_待归类(services):
    with services.db.session() as session:
        seed(session)
        session.commit()
        # a designed category that is not there is made for the card that needs it
        coding = taxonomy.by_key(session, "eval.bench.coding")
        old_id = coding.id
        session.delete(coding)
        session.flush()
        article = _article(session)
        extract.apply_extraction(
            session,
            article,
            {
                "concepts": [
                    _concept("SWE-bench", kind="benchmark", parent="eval.bench.coding"),
                    _concept("Langfuse", kind="tool", parent="不存在的位置"),  # names no category
                    _concept("CoT", parent="方法"),  # a category of the first level
                    _concept("Best-of-n", parent="测评"),  # a root
                ],
                "practice": None,
            },
        )
        made = taxonomy.by_key(session, "eval.bench.coding")
        assert made is not None and made.id != old_id and made.name == "编程 Agent" and made.origin == "seed"
        assert nodes.find_card(session, "SWE-bench").parent_id == made.id
        unsorted = taxonomy.unsorted(session, "eval")
        for name in ("Langfuse", "CoT", "Best-of-n"):
            assert nodes.find_card(session, name).parent_id == unsorted.id
        assert unsorted.key == "eval.unsorted" and unsorted.parent_id == nodes.root(session, "eval").id

        # a designed category the reader deleted is not made again
        reader.archive_node(session, made)
        extract.apply_extraction(
            session,
            _article(session, "Again", url="https://acme.example.com/again"),
            {
                "concepts": [_concept("SWE-bench Verified", kind="benchmark", parent="eval.bench.coding")],
                "practice": None,
            },
        )
        assert nodes.find_card(session, "SWE-bench Verified").parent_id == unsorted.id
        assert taxonomy.by_key(session, "eval.bench.coding") is None

        # nothing fits: the model proposes a sub-category under one that exists, and the card goes under it
        proposal = {
            "under": "build.harness.engineering",
            "name": "Harness 适配",
            "definition": "把同一个 harness 接到别的模型上。",
        }
        building = _article(session, "Harness work", url="https://acme.example.com/h", focus="build")
        extract.apply_extraction(
            session,
            building,
            {
                "concepts": [_concept("Harness adapter", kind="method", parent="UNSORTED", new_branch=proposal)],
                "practice": None,
            },
        )
        grown = session.execute(select(KbNode).where(KbNode.name == "Harness 适配")).scalar_one()
        assert grown.kind == "branch" and grown.origin == "ai" and grown.key.startswith("g-")
        assert grown.parent_id == taxonomy.by_key(session, "build.harness.engineering").id
        assert (
            grown.definition == proposal["definition"]
            and nodes.find_card(session, "Harness adapter").parent_id == grown.id
        )
        # the same proposal again reuses it, and a name that stands for a card means the category that card sits in
        extract.apply_extraction(
            session,
            _article(session, "More harness work", url="https://acme.example.com/h2", focus="build"),
            {
                "concepts": [
                    _concept("Adapter kit", kind="method", parent="Harness adapter"),
                    _concept("Adapter kit 2", kind="method", parent="UNSORTED", new_branch=proposal),
                ],
                "practice": None,
            },
        )
        assert all(nodes.find_card(session, name).parent_id == grown.id for name in ("Adapter kit", "Adapter kit 2"))
        assert (
            session.execute(select(func.count()).select_from(KbNode).where(KbNode.name == "Harness 适配")).scalar_one()
            == 1
        )

        # a proposal under a category of the first level is refused: the machine never adds one there
        extract.apply_extraction(
            session,
            _article(session, "Loops", url="https://acme.example.com/loops", focus="build"),
            {
                "concepts": [
                    _concept(
                        "Loop guard",
                        kind="method",
                        parent="UNSORTED",
                        new_branch={"under": "build.harness", "name": "循环守护", "definition": "防活锁。"},
                    )
                ],
                "practice": None,
            },
        )
        assert nodes.find_card(session, "Loop guard").parent_id == taxonomy.unsorted(session, "build").id
        assert session.execute(select(KbNode).where(KbNode.name == "循环守护")).first() is None

        # a sub-category the reader deleted is not made again either
        reader.archive_node(session, grown)
        extract.apply_extraction(
            session,
            _article(session, "Yet more", url="https://acme.example.com/h3", focus="build"),
            {
                "concepts": [_concept("Adapter kit 3", kind="method", parent="UNSORTED", new_branch=proposal)],
                "practice": None,
            },
        )
        assert nodes.find_card(session, "Adapter kit 3").parent_id == taxonomy.unsorted(session, "build").id
        assert [
            row.status for row in session.execute(select(KbNode).where(KbNode.name == "Harness 适配")).scalars()
        ] == ["archived"]

        # A thing only mentioned, with no card to be mentioned in and no subject card either: nothing is written.
        mention = _article(session, "Only a mention", url="https://acme.example.com/mention", focus="build")
        stats = extract.apply_extraction(
            session, mention, {"concepts": [_concept("Needle", subject=False, parent="搭建")], "practice": None}
        )
        assert stats == {"points": 0, "cards": [], "case": 0} and nodes.find_card(session, "Needle") is None
        assert session.execute(select(KbSighting)).scalars().one().name_key == "needle"  # but it is remembered
        session.commit()


def test_a_card_the_reader_deleted_is_not_made_again(services):
    with services.db.session() as session:
        seed(session)
        session.commit()
        extract.apply_extraction(session, _article(session), {"concepts": [_concept("LLM-as-judge")], "practice": None})
        node = nodes.find_card(session, "LLM-as-judge")
        reader.archive_node(session, node)
        second = _article(session, "Another team's judge", url="https://beta.example.com/eval")
        stats = extract.apply_extraction(session, second, {"concepts": [_concept("LLM-as-judge")], "practice": None})
        assert stats == {"points": 0, "cards": [], "case": 0}
        assert nodes.find_card(session, "LLM-as-judge").status == "archived"
        session.commit()


def test_a_thing_two_teams_use_becomes_a_card_and_its_points_move_onto_it(services):
    with services.db.session() as session:
        seed(session)
        session.commit()
        acme = _article(session, "Acme: our coding agent", url="https://acme.example.com/agent", focus="build")
        extract.apply_extraction(
            session,
            acme,
            {
                "concepts": [
                    _concept("ReAct", kind="architecture", parent="单智能体"),
                    _concept(
                        "Reflexion",
                        subject=False,
                        parent="ReAct",
                        points=(("原理", "把失败的尝试写成文字提示再试一次。"),),
                    ),
                ],
                "practice": None,
            },
        )
        assert nodes.find_card(session, "Reflexion") is None  # one team using it is not enough for a card
        react = nodes.find_card(session, "ReAct")
        assert _texts(session, react.id, "principle") == [
            "让评审比较两份输出。",
            "把失败的尝试写成文字提示再试一次。",
        ]  # meanwhile the point sits on the card it was mentioned in
        sighting = session.execute(select(KbSighting)).scalars().one()
        assert sighting.team == "Acme Team" and len(sighting.point_ids) == 1

        # The same team again changes nothing; a second team makes the card.
        again = _article(session, "Acme: our coding agent 2", url="https://acme.example.com/agent2", focus="build")
        extract.apply_extraction(
            session, again, {"concepts": [_concept("Self-check", subject=False, parent="单智能体")], "practice": None}
        )
        assert nodes.find_card(session, "Self-check") is None
        beta = _article(
            session, "Beta: agents in review", url="https://beta.example.com/review", focus="build", author="Beta Team"
        )
        extract.apply_extraction(
            session,
            beta,
            {
                "concepts": [
                    _concept("Reflexion", subject=False, parent="ReAct", points=(("局限", "多试一轮要多花一倍调用。"),))
                ],
                "practice": None,
            },
        )
        reflexion = nodes.find_card(session, "Reflexion")
        # a card is a leaf: it goes into the category of the card it was named after, not under that card
        assert reflexion is not None and nodes.is_fresh(reflexion) and reflexion.parent_id == react.parent_id
        assert reflexion.origin == "ai"
        assert _texts(session, reflexion.id, "principle") == ["把失败的尝试写成文字提示再试一次。"]
        assert _texts(session, reflexion.id, "limit") == ["多试一轮要多花一倍调用。"]
        assert _texts(session, react.id, "principle") == ["让评审比较两份输出。"]  # moved, not copied
        # what one team alone has used so far is still only remembered
        assert [(row.name_key, row.team) for row in session.execute(select(KbSighting)).scalars()] == [
            ("selfcheck", "Acme Team")
        ]
        assert tree.card_detail(session, react)["children"] == []
        session.commit()


def test_an_article_that_reports_what_a_team_did_is_recorded_as_a_case(services):
    with services.db.session() as session:
        seed(session)
        session.commit()
        article = _article(session, url="https://acme.example.com/practice")
        article.publisher = "meituan"
        practice = {
            "title": "美团用成对比较评测客服 agent",
            "team": "",
            "category": "eval.case.chat",
            "scenario": ["客服 agent 上线前要判断回答是否可靠。"],
            "approach": ["让评审比较新旧两版回答。"],
            "results": ["一致率 0.81"],
            "limits": ["只测了一个场景"],
            "used": ["LLM-as-judge", "没有登记的东西"],
        }
        extract.apply_extraction(
            session,
            article,
            {"concepts": [_concept("LLM-as-judge")], "practice": practice},
        )
        case = session.execute(select(KbCase)).scalars().one()
        assert case.team == "美团" and case.title == "美团用成对比较评测客服 agent" and case.focus == "eval"
        # it is a leaf of the tree, under the kind of agent it is about
        assert case.branch_id == taxonomy.by_key(session, "eval.case.chat").id
        chat = _child(_child(tree.tree(session)["roots"][1], "具体案例"), "对话 agent")
        assert [(leaf["kind"], leaf["name"], leaf["team"]) for leaf in chat["children"]] == [
            ("case", "美团用成对比较评测客服 agent", "美团")
        ]
        assert chat["cases"] == 1 and chat["cards"] == 0 and chat["sources"] == {"hand": 0, "paper": 0, "repo": 0}
        detail = tree.case_detail(session, case)
        assert [(row["key"], len(row["points"])) for row in detail["fields"]] == [
            ("scenario", 1),
            ("approach", 1),
            ("results", 1),
            ("limits", 1),
        ]
        assert detail["fields"][2]["points"][0]["text"] == "一致率 0.81"
        assert detail["fields"][2]["points"][0]["item"]["id"] == article.id
        assert [card["name"] for card in detail["cards"]] == ["LLM-as-judge"]
        listed = tree.cases(session)
        assert listed["total"] == 1 and listed["teams"] == [("美团", 1)] and listed["cases"][0]["cards"]
        card = tree.card_detail(session, nodes.find_card(session, "LLM-as-judge"))
        assert [row["title"] for row in card["used_in"]] == ["美团用成对比较评测客服 agent"]
        assert card["used_in"][0]["cards"] == []  # on a card, a case is a line that opens the case

        # A method paper is not a case: a practice object without any field writes nothing.
        paper = _article(session, "A method", url="https://arxiv.org/abs/2401.00011", source_type="paper")
        extract.apply_extraction(
            session, paper, {"concepts": [_concept("pass@k")], "practice": {"title": "Only a title"}}
        )
        assert session.execute(select(func.count()).select_from(KbCase)).scalar_one() == 1
        session.commit()


def test_extracting_again_replaces_what_the_article_gave_before(services):
    with services.db.session() as session:
        seed(session)
        session.commit()
        article = _article(session)
        extract.apply_extraction(session, article, {"concepts": [_concept("LLM-as-judge")], "practice": None})
        judge = nodes.find_card(session, "LLM-as-judge")
        again = extract.apply_extraction(
            session,
            article,
            {"concepts": [_concept("pass@k")], "practice": {"title": "一轮 pass@k 评测", "results": ["成功率 0.6"]}},
        )
        # the points the first pass wrote are gone; the card it made, which the article names no more and nothing
        # else holds up, is off the tree and comes back when an article names it again
        assert _texts(session, judge.id, "principle") == [] and (judge.status, judge.retired_by) == (
            "archived",
            "empty",
        )
        assert _texts(session, nodes.find_card(session, "pass@k").id, "principle") == ["让评审比较两份输出。"]
        assert again["cards"] == ["pass@k"]  # pass@k shares nothing with the card that is left: another card
        assert session.execute(select(func.count()).select_from(KbPoint)).scalar_one() == 2  # the card, the case
        assert session.execute(select(KbExtraction)).scalars().one().item_id == article.id
        assert tree.tree(session)["counts"]["retired"] == {"empty": 1}
        extract.apply_extraction(session, article, {"concepts": [_concept("LLM-as-judge")], "practice": None})
        session.refresh(judge)
        assert (judge.status, judge.retired_by) == ("active", "")
        assert _texts(session, judge.id, "principle") == ["让评审比较两份输出。"]
        session.commit()


def test_an_article_asked_again_keeps_the_card_it_made_under_whatever_name(services):
    with services.db.session() as session:
        seed(session)
        session.commit()
        article = _article(session)
        extract.apply_extraction(session, article, {"concepts": [_concept("模型评审")], "practice": None})
        card = nodes.find_card(session, "模型评审")
        # read in full, the model names the same thing another way: the same card, with that name for an alias,
        # not a second card beside an emptied one
        stats = extract.apply_extraction(
            session,
            article,
            {"concepts": [_concept("让模型评审输出", points=(("原理", "让模型给输出打分。"),))], "practice": None},
        )
        assert stats == {"points": 1, "cards": [], "case": 0}
        assert card.status == "active" and card.name == "模型评审" and card.aliases == ["让模型评审输出"]
        assert nodes.find_card(session, "让模型评审输出").id == card.id
        assert _texts(session, card.id, "principle") == ["让模型给输出打分。"]
        assert tree.tree(session)["counts"]["retired"] == {}
        session.commit()


def test_a_card_another_article_also_holds_up_is_left_alone_when_one_is_asked_again(services):
    with services.db.session() as session:
        seed(session)
        session.commit()
        first = _article(session)
        second = _article(session, "Another take", url="https://acme.example.com/second")
        extract.apply_extraction(session, first, {"concepts": [_concept("LLM-as-judge")], "practice": None})
        extract.apply_extraction(
            session,
            second,
            {"concepts": [_concept("LLM-as-judge", points=(("原理", "多个评审取多数更稳。"),))], "practice": None},
        )
        card = nodes.find_card(session, "LLM-as-judge")
        # the first article is asked again and names the card no more: the second still holds it up
        extract.apply_extraction(session, first, {"concepts": [_concept("pass@k")], "practice": None})
        assert card.status == "active" and card.retired_by == ""
        assert _texts(session, card.id, "principle") == ["多个评审取多数更稳。"]
        assert tree.tree(session)["counts"]["retired"] == {}
        session.commit()


def test_a_card_that_holds_a_card_of_the_tree_stays_when_it_is_emptied(services):
    with services.db.session() as session:
        seed(session)
        session.commit()
        article = _article(session)
        extract.apply_extraction(session, article, {"concepts": [_concept("LLM-as-judge")], "practice": None})
        other = _article(session, "Another take", url="https://acme.example.com/second")
        extract.apply_extraction(session, other, {"concepts": [_concept("pass@k")], "practice": None})
        judge, passk = nodes.find_card(session, "LLM-as-judge"), nodes.find_card(session, "pass@k")
        passk.parent_id = judge.id  # the reader nested one card under the other
        session.flush()

        # named no more and emptied, with a card of the tree under it: it stays where it is
        extract.apply_extraction(session, article, {"concepts": [_concept("Sandboxing tools")], "practice": None})
        assert judge.status == "active" and judge.retired_by == ""
        assert stale.settle_signal(session)["cards"] == 0 and judge.status == "active"
        # the card under it goes: nothing holds the emptied card up, and the round takes it off the tree
        reader.archive_node(session, passk)
        assert stale.settle_signal(session)["cards"] == 1
        session.refresh(judge)
        assert (judge.status, judge.retired_by) == ("archived", "empty")
        session.commit()


def _unreachable(messages):
    raise LLMError("模型没有返回可解析的 JSON")


def test_extraction_asks_each_first_hand_article_once_and_skips_the_rest(settings, web):
    model = ScriptedLLM([_answer([_concept("LLM-as-judge")])])
    services = _live(settings, web, model)
    with services.db.session() as session:
        taken = _article(session, url="https://acme.example.com/a")
        second_hand = _article(session, "Second-hand", url="https://acme.example.com/b", first_hand=False)
        background = _article(session, "Background", url="https://acme.example.com/c", focus="background")
        unanalysed = _article(session, "Not analysed", url="https://acme.example.com/d")
        unanalysed.analysis_status = "pending"
        session.commit()
        events: list = []
        outcome = extract.extract_items(
            services, session, [taken, second_hand, background, unanalysed], emit=lambda *event: events.append(event)
        )
        assert (outcome.items, outcome.points, outcome.cards, outcome.cases, outcome.failed) == (
            1,
            1,
            ["LLM-as-judge"],
            0,
            [],
        )
        assert outcome.summary() == {"items": 1, "points": 1, "cards": ["LLM-as-judge"], "cases": 0}
        prompt = model.calls[0]["messages"][1]["content"]
        assert "[eval.method] 测评 › 方法：怎么测。" in prompt and taken.title in prompt and "一致率 0.81" in prompt
        assert model.calls[0]["messages"][0]["content"].startswith("你是严谨的技术编辑")
        assert events[-1][1] == "抽出 1 条知识点，新建 1 张卡，0 个实践案例"
        assert extract.extract_items(services, session, [taken]).items == 0  # asked once
        assert len(model.calls) == 1

        # Asked again by force: an answer that is not the agreed shape, then a model that cannot be reached.
        model.steps.extend([LLMResponse(content="[]"), _unreachable])
        assert extract.extract_items(services, session, [taken], force=True).failed == [taken.id]
        assert extract.extract_items(services, session, [taken], force=True).failed == [taken.id]
        assert len(model.calls) == 3
        assert nodes.find_card(session, "LLM-as-judge") is not None  # what the first pass wrote still stands
        session.commit()


def test_the_tree_is_read_again_between_batches_of_articles(settings, web, monkeypatch):
    monkeypatch.setattr(extract, "EXTRACT_CHUNK", 2)
    proposal = {"under": "eval.method.framework", "name": "早期做法", "definition": "还没归到别处的做法。"}
    model = ScriptedLLM(
        [
            lambda messages: _answer(
                [_concept("Early", points=(("原理", "先建的东西。"),), parent="UNSORTED", new_branch=proposal)]
            ),
            _answer([_concept("Later", points=(("原理", "后建的东西。"),))]),
            lambda messages: _answer([_concept("Last", points=(("原理", "最后的东西。"),))]),
        ]
    )
    services = _live(settings, web, model)
    with services.db.session() as session:
        articles = [_article(session, f"Article {i}", url=f"https://acme.example.com/b{i}") for i in range(3)]
        session.commit()
        events: list = []
        outcome = extract.extract_items(services, session, articles, emit=lambda *event: events.append(event))
        assert outcome.items == 3 and sorted(outcome.cards) == ["Early", "Last", "Later"]
        # the third article was asked about after the first two were written: the branch the first answer grew
        # is in its outline
        assert "早期做法" not in model.calls[0]["messages"][1]["content"]
        assert "早期做法" in model.calls[2]["messages"][1]["content"]
        assert [event[1] for event in events][1] == "已抽 2 / 3 篇：2 条知识点，2 张新卡"
        session.commit()


def test_an_answer_that_is_not_the_shape_agreed_is_refused_before_anything_is_written(services):
    with services.db.session() as session:
        article = _article(session)
        with pytest.raises(ValueError):
            extract.apply_extraction(session, article, ["not", "a", "dict"])
        assert session.execute(select(KbPoint)).scalars().all() == []
        session.commit()


def test_demo_mode_takes_nothing_from_any_article(services):
    with services.db.session() as session:
        article = _article(session)
        assert extract.extract_items(services, session, [article]).items == 0
        session.commit()


# -- a scan: judge, analyse, extract ----------------------------------------------------------
def test_what_a_scan_collected_is_judged_then_only_the_focus_is_analysed_and_extracted(settings, web):
    def judge(messages):
        rows = json.loads(messages[-1]["content"].split("判断以下材料：\n", 1)[1])
        first = {"focus": "build", "first_hand": True}
        second = {"focus": "eval", "first_hand": True}
        # the prompt's order is not the collection's, so the answer goes by title
        by_title = {"Collected 0": first, "Collected 1": second}
        answers = [{"id": row["id"], **by_title.get(row["title"], {"focus": "background"})} for row in rows]
        return LLMResponse(content=json.dumps({"items": answers}))

    model = ScriptedLLM([judge, _analysis_step, LLMResponse(content=NOTHING), LLMResponse(content=NOTHING)])
    services = _live(settings, web, model)
    with services.db.session() as session:
        items = [_raw(session, f"Collected {i}", url=f"https://acme.example.com/c{i}") for i in range(3)]
        session.commit()
        outcome = analyze_collected(services, session, [item.id for item in items])
        assert sorted(outcome.done) == sorted([items[0].id, items[1].id]) and items[2].analysis_status == "pending"
        assert [item.focus for item in items] == ["build", "eval", "background"]
        assert outcome.knowledge == {"items": 2, "points": 0, "cards": [], "cases": 0, "failed": 0}
        assert len(model.calls) == 4  # one judgement, one batch of analysis, one extraction per first-hand article
        session.commit()


def _page(text: str) -> str:
    return (
        f"<html><head><title>Our page</title></head><body><article><h1>Our page</h1>"
        f"<p>{text}</p></article></body></html>"
    )


# -- the page is read before the tree asks ---------------------------------------------
def test_an_article_asked_from_its_snippet_is_asked_again_once_its_page_has_been_read(settings, web):
    long = "The page says how the judge is calibrated before each run. " * 40
    model = ScriptedLLM([_answer([_concept("LLM-as-judge")])] * 4)
    services = _live(settings, web, model)
    said: list[str] = []
    with services.db.session() as session:
        seed(session)
        session.commit()
        page = _article(session, url="https://acme.example.com/page")
        abstract = _article(session, "An abstract", url="https://acme.example.com/abstract")
        down = _article(session, "A page that is down", url="https://down.example.com/page")
        web.fail_hosts.add("down.example.com")
        session.commit()

        # asked once with nothing but the snippet
        outcome = extract.extract_items(services, session, [page])
        assert outcome.items == 1 and "仅搜索摘要" in model.calls[0]["messages"][1]["content"]
        assert not extract.needs_extraction(session, page)  # asked, and its page has not been read

        web.data["pages"] = {
            "acme.example.com/page": _page(long),
            "acme.example.com/abstract": _page("Only the abstract. " * 50),
        }
        counts = extract.fetch_text(
            services, session, [page, abstract, down], emit=lambda kind, message, data=None: said.append(message)
        )
        assert counts == {"read": 1, "thin": 1, "failed": 1, "skipped": 0}
        assert [item.content_status for item in (page, abstract, down)] == ["fulltext", "fulltext", "failed"]
        assert said == ["先取 3 篇文章的全文", "取到全文 1 篇，1 篇没取到"]
        # a page that did not come is left alone for a week
        assert extract.fetch_text(services, session, [down]) == {"read": 0, "thin": 0, "failed": 0, "skipped": 1}

        # the page with something in it brings the article back; the other two are asked for the first time
        assert extract.needs_extraction(session, page)
        outcome = extract.extract_items(services, session, [page, abstract, down])
        assert outcome.items == 3 and len(model.calls) == 4
        asked = [call["messages"][1]["content"] for call in model.calls[1:]]
        assert "正文节选" in asked[0] and "calibrated" in asked[0] and "Only the abstract" in asked[1]
        assert "仅搜索摘要" in asked[2]
        assert session.get(KbExtraction, page.id).stats["from_text"] is True
        assert session.get(KbExtraction, abstract.id).stats["from_text"] is False
        # asked from its page, it is not asked again, not even when the page is read once more; and an abstract
        # alone never brings an article back
        assert not extract.needs_extraction(session, page) and not extract.needs_extraction(session, abstract)
        assert extract.fetch_text(services, session, [page]) == {"read": 0, "thin": 0, "failed": 0, "skipped": 0}
        assert {page.id, abstract.id, down.id}.isdisjoint({item.id for item in kbcli.candidates(session, force=False)})

        # a record older than the rule does not say whether the page was there: it was, if it had been read
        # before the tree asked
        old = session.get(KbExtraction, abstract.id)
        old.stats = {key: value for key, value in old.stats.items() if key != "from_text"}
        old.created_at = utcnow() - timedelta(days=1)
        abstract_page = session.get(ItemContent, abstract.id)
        abstract_page.text, abstract_page.status, abstract_page.fetched_at = long, "ok", utcnow() - timedelta(days=2)
        session.flush()
        assert extract.has_text(session, abstract) and not extract.needs_extraction(session, abstract)
        # a page read only after the tree asked brings the article back
        down_page = session.get(ItemContent, down.id)
        down_page.text, down_page.status, down_page.fetched_at = long, "ok", utcnow()
        session.flush()
        assert extract.needs_extraction(session, down)
        session.commit()


def test_what_was_said_of_an_articles_practice_stands_when_the_article_is_asked_again(services):
    practice = {"title": "Acme 的部署", "category": "eval.case.chat", "results": ["一致率 0.81"]}
    with services.db.session() as session:
        seed(session)
        session.commit()
        paper = _article(session, url="https://acme.example.com/practice")
        extract.apply_extraction(session, paper, {"concepts": [], "practice": practice})
        turned_down = session.execute(select(KbCase)).scalars().one()
        turned_down.status, turned_down.review, turned_down.reviewed_at = "rejected", "仅在合成基准上评测", utcnow()
        deployment = _article(session, "A deployment", url="https://acme.example.com/deployment")
        extract.apply_extraction(
            session, deployment, {"concepts": [], "practice": {**practice, "title": "Acme 给客户做的问答"}}
        )
        starred = session.execute(select(KbCase).where(KbCase.item_id == deployment.id)).scalars().one()
        starred.starred = True
        session.flush()

        # asked again from its page: the new case keeps the verdict and the star, and holds what was said now
        extract.apply_extraction(session, paper, {"concepts": [], "practice": {**practice, "results": ["一致率 0.90"]}})
        extract.apply_extraction(
            session,
            deployment,
            {"concepts": [], "practice": {**practice, "title": "Acme 给客户做的问答", "results": ["节省 30%"]}},
        )
        cases = {case.item_id: case for case in session.execute(select(KbCase)).scalars()}
        assert cases[paper.id].id != turned_down.id  # a new record, the old one is replaced
        assert (cases[paper.id].status, cases[paper.id].review) == ("rejected", "仅在合成基准上评测")
        assert cases[paper.id].reviewed_at == turned_down.reviewed_at
        assert cases[deployment.id].status == "active" and cases[deployment.id].starred is True

        def said_of(case_id: str) -> list[str]:
            return sorted(
                point.text for point in session.execute(select(KbPoint).where(KbPoint.case_id == case_id)).scalars()
            )

        assert said_of(cases[paper.id].id) == ["一致率 0.90"]  # the old points are gone
        assert said_of(cases[deployment.id].id) == ["节省 30%"]
        session.commit()


def test_a_scan_reads_the_page_of_an_article_before_the_tree_asks_it(settings, web):
    def judge(messages):
        rows = json.loads(messages[-1]["content"].split("判断以下材料：\n", 1)[1])
        by_title = {
            "Collected 0": {"focus": "build", "first_hand": True},
            "Collected 1": {"focus": "eval", "first_hand": True},
        }
        return LLMResponse(
            content=json.dumps(
                {"items": [{"id": row["id"], **by_title.get(row["title"], {"focus": "background"})} for row in rows]}
            )
        )

    web.data["pages"] = {
        f"acme.example.com/c{i}": _page("The page carries the practice in full. " * 70) for i in (0, 1)
    }
    model = ScriptedLLM([judge, _analysis_step, LLMResponse(content=NOTHING), LLMResponse(content=NOTHING)])
    services = _live(settings, web, model)
    with services.db.session() as session:
        items = [_raw(session, f"Collected {i}", url=f"https://acme.example.com/c{i}") for i in range(3)]
        session.commit()
        outcome = analyze_collected(services, session, [item.id for item in items])
        assert outcome.text == {"read": 2, "thin": 0, "failed": 0, "skipped": 0}
        # the background item is not read: the tree will not ask it
        assert [item.content_status for item in items] == ["fulltext", "fulltext", "none"]
        assert {request.url.path for request in web.sent("acme.example.com")} == {"/c0", "/c1"}
        # what the tree was asked from is the page
        asked = [call["messages"][1]["content"] for call in model.calls[2:]]
        assert len(asked) == 2 and all("正文节选" in prompt and "carries the practice" in prompt for prompt in asked)
        assert len(model.calls) == 4  # reading a page asks no model
        session.commit()


# -- what the reader changes ---------------------------------------------------------------------
def _child(node: dict, name: str) -> dict:
    return next(child for child in node["children"] if child["name"] == name)


def test_the_reader_adds_renames_moves_merges_and_deletes_on_the_tree(client):
    session = client.app.state.services.db.session()
    tree = client.get("/api/kb/tree").json()
    build, evaluate = tree["roots"]
    method, architecture = _child(evaluate, "方法"), _child(build, "架构")

    made = client.post(
        "/api/kb/nodes", json={"parent_id": method["id"], "kind": "card", "card_kind": "method", "name": " pass@k "}
    )
    assert made.status_code == 201
    card = made.json()
    assert card["name"] == "pass@k" and card["origin"] == "user" and card["fresh"] is False and card["opened_at"]
    assert (
        client.post(
            "/api/kb/nodes", json={"parent_id": method["id"], "kind": "card", "card_kind": "method", "name": "pass@k"}
        ).status_code
        == 400
    )
    assert (
        client.post("/api/kb/nodes", json={"parent_id": method["id"], "kind": "card", "name": "x"}).status_code == 400
    )
    assert (
        client.post("/api/kb/nodes", json={"parent_id": method["id"], "kind": "leaf", "name": "x"}).status_code == 400
    )
    assert client.post("/api/kb/nodes", json={"parent_id": "nope", "kind": "branch", "name": "x"}).status_code == 404
    branch = client.post("/api/kb/nodes", json={"parent_id": build["id"], "kind": "branch", "name": "安全"}).json()
    assert branch["kind"] == "branch" and branch["card_kind"] is None

    # rename and star; the card reads in its place
    patched = client.patch(f"/api/kb/nodes/{card['id']}", json={"name": "pass@k 采样", "starred": True}).json()
    assert patched["name"] == "pass@k 采样" and patched["starred"] is True and patched["path"] == ["测评", "方法"]

    # move: under 搭建 › 架构, so it belongs to the other 关注点 from then on
    moved = client.patch(f"/api/kb/nodes/{card['id']}", json={"parent_id": architecture["id"]}).json()
    assert moved["path"] == ["搭建", "架构"] and moved["focus"] == "build"
    assert moved["placed_by"] == "user"  # the reader placed it: the machine leaves it there
    inner = client.post(
        "/api/kb/nodes", json={"parent_id": card["id"], "kind": "card", "card_kind": "method", "name": "pass@1"}
    ).json()
    assert inner["focus"] == "build"
    assert client.patch(f"/api/kb/nodes/{card['id']}", json={"parent_id": inner["id"]}).status_code == 400
    assert client.patch(f"/api/kb/nodes/{card['id']}", json={"parent_id": "nope"}).status_code == 404
    moved_back = client.patch(f"/api/kb/nodes/{card['id']}", json={"parent_id": method["id"]}).json()
    assert [child["focus"] for child in moved_back["children"]] == ["eval"]  # what hangs under it follows

    # a root stays where it is
    assert client.patch(f"/api/kb/nodes/{build['id']}", json={"parent_id": architecture["id"]}).status_code == 400
    assert client.delete(f"/api/kb/nodes/{build['id']}").status_code == 400

    # merge: points, names and children go to the other card
    session.add_all(
        [
            KbPoint(node_id=card["id"], facet="principle", text="采样 k 次。"),
            KbPoint(node_id=inner["id"], facet="principle", text="只要有一次成功。"),
        ]
    )
    session.commit()
    assert client.post(f"/api/kb/nodes/{inner['id']}/merge", json={"into_id": inner["id"]}).status_code == 400
    assert client.post(f"/api/kb/nodes/{inner['id']}/merge", json={"into_id": build["id"]}).status_code == 400
    assert client.post(f"/api/kb/nodes/{inner['id']}/merge", json={"into_id": card["id"]}).status_code == 204
    merged = client.get(f"/api/kb/nodes/{card['id']}").json()
    assert [row["text"] for row in merged["facets"][0]["points"]] == ["采样 k 次。", "只要有一次成功。"]
    assert merged["aliases"] == ["pass@1"] and merged["children"] == []
    assert client.get(f"/api/kb/nodes/{inner['id']}").status_code == 404

    # delete: what hung under it moves up, and it leaves the tree
    kept = client.post("/api/kb/nodes", json={"parent_id": card["id"], "kind": "branch", "name": "变体"}).json()
    assert client.delete(f"/api/kb/nodes/{card['id']}").status_code == 204
    assert client.get(f"/api/kb/nodes/{card['id']}").status_code == 404
    after = client.get("/api/kb/tree").json()
    method_after = _child(after["roots"][1], "方法")
    # what hung under the deleted card moved up to it, after its own sub-categories
    assert [child["name"] for child in method_after["children"]][:3] == ["离线测评", "上线测评", "评测框架与设计"]
    assert [child["name"] for child in method_after["children"]][-1] == "变体"
    assert [child["name"] for child in _child(after["roots"][0], "架构")["children"]] == [
        "单智能体",
        "多智能体",
        "人机协同",
        "部署与运行形态",
    ]
    assert after["counts"]["cards"] == 0 and "安全" in [child["name"] for child in after["roots"][0]["children"]]
    assert session.get(KbNode, kept["id"]).parent_id == method["id"]
    session.close()


def test_opening_a_card_the_machine_made_ends_its_waiting(client):
    session = client.app.state.services.db.session()
    method = _child(client.get("/api/kb/tree").json()["roots"][1], "方法")
    node = KbNode(
        parent_id=method["id"], focus="eval", kind="card", card_kind="method", name="LLM-as-judge", origin="ai"
    )
    session.add(node)
    session.commit()
    assert client.get("/api/kb/tree").json()["counts"]["fresh"] == 1
    assert client.get(f"/api/kb/nodes/{node.id}").json()["fresh"] is True
    opened = client.post(f"/api/kb/nodes/{node.id}/open").json()
    assert opened["opened_at"] and client.get("/api/kb/tree").json()["counts"]["fresh"] == 0
    session.close()


def test_the_model_says_which_cases_from_papers_are_practice_and_why(settings, web):
    def judge(messages):
        rows = json.loads(messages[-1]["content"].split("论文与案例：\n", 1)[1])
        answers = [
            {
                "id": row["id"],
                "is_practice": row["title"] == "Deployed at a bank",
                "reason": "在银行客服里用了起来" if row["title"] == "Deployed at a bank" else "提出基准并在题库上验证",
            }
            for row in rows
        ]
        return LLMResponse(content=json.dumps({"cases": answers}, ensure_ascii=False))

    model = ScriptedLLM([judge])
    services = _live(settings, web, model)
    with services.db.session() as session:
        seed(session)
        session.commit()
        proposal = _article(session, "A new benchmark", url="https://arxiv.org/abs/2401.00021", source_type="paper")
        deployed = _article(session, "Deployed at a bank", url="https://arxiv.org/abs/2401.00022", source_type="paper")
        blog = _article(session, "A team writes it up", url="https://acme.example.com/p1")
        for article in (proposal, deployed, blog):
            extract.apply_extraction(
                session,
                article,
                {
                    "concepts": [_concept("LLM-as-judge")],
                    "practice": {"title": article.title, "results": ["一致率 0.8"]},
                },
            )
        marked = session.execute(select(KbCase).where(KbCase.item_id == blog.id)).scalars().one()
        marked.status = "rejected"  # the reader said so themselves
        session.commit()

        open_cases = kbcli.paper_cases(session)
        assert {case.item_id for case in open_cases} == {
            proposal.id,
            deployed.id,
        }  # the reader's own mark is left alone
        counts = cases.judge_cases(services, session, list(session.execute(select(KbCase)).scalars()))
        assert counts == {"kept": 1, "rejected": 1, "failed": 0}
        by_item = {case.item_id: case for case in session.execute(select(KbCase)).scalars()}
        assert by_item[proposal.id].status == "rejected" and by_item[proposal.id].review == "提出基准并在题库上验证"
        assert by_item[deployed.id].status == "active" and by_item[deployed.id].reviewed_at is not None
        assert by_item[blog.id].status == "rejected" and by_item[blog.id].reviewed_at is None
        prompt = model.calls[0]["messages"][1]["content"]
        assert "A new benchmark" in prompt and "一致率 0.8" in prompt and "A team writes it up" not in prompt
        assert cases.judge_cases(services, session, list(session.execute(select(KbCase)).scalars())) == {
            "kept": 0,
            "rejected": 0,
            "failed": 0,
        }  # judged once
        session.commit()


def test_a_point_can_be_starred_and_moved_to_another_facet_of_its_card(client):
    session = client.app.state.services.db.session()
    method = _child(client.get("/api/kb/tree").json()["roots"][1], "方法")
    node = KbNode(
        parent_id=method["id"], focus="eval", kind="card", card_kind="benchmark", name="SWE-bench", origin="ai"
    )
    session.add(node)
    session.flush()
    point = KbPoint(node_id=node.id, facet="principle", text="让 agent 修真实的 GitHub issue。")
    case = KbCase(team="Acme", title="A case")
    session.add_all([point, case])
    session.flush()
    case_point = KbPoint(case_id=case.id, facet="scenario", text="场景。")
    session.add(case_point)
    session.commit()

    starred = client.patch(f"/api/kb/points/{point.id}", json={"starred": True}).json()
    assert starred["starred"] is True and starred["state_label"] == "单一来源"
    moved = client.patch(f"/api/kb/points/{point.id}", json={"facet": "构成与指标"}).json()
    assert moved["facet"] == "composition"
    assert (
        client.patch(f"/api/kb/points/{point.id}", json={"facet": "步骤"}).status_code == 400
    )  # not on a benchmark card
    assert client.patch(f"/api/kb/points/{case_point.id}", json={"facet": "结果与数字"}).json()["facet"] == "results"
    assert client.patch(f"/api/kb/points/{case_point.id}", json={"facet": "原理"}).status_code == 400
    assert client.patch("/api/kb/points/nope", json={"starred": True}).status_code == 404
    assert [row["key"] for row in client.get(f"/api/kb/nodes/{node.id}").json()["facets"]] == ["composition"]
    assert client.get(f"/api/kb/nodes/{method['id']}").status_code == 404  # a branch has no facets to read
    session.close()


def test_a_case_the_reader_rejects_leaves_the_lists(client):
    session = client.app.state.services.db.session()
    article = _article(session)
    extract.apply_extraction(
        session,
        article,
        {
            "concepts": [_concept("LLM-as-judge")],
            "practice": {
                "title": "Acme 的客服评测",
                "team": "Acme",
                "results": ["一致率 0.81"],
                "used": ["LLM-as-judge"],
            },
        },
    )
    session.commit()
    listed = client.get("/api/kb/cases").json()
    assert listed["total"] == 1 and listed["teams"] == [["Acme", 1]]
    case = listed["cases"][0]
    assert case["team"] == "Acme" and [card["name"] for card in case["cards"]] == ["LLM-as-judge"]
    assert case["item"]["title"] == article.title
    detail = client.get(f"/api/kb/cases/{case['id']}").json()
    assert [(row["label"], row["points"][0]["text"]) for row in detail["fields"]] == [("结果与数字", "一致率 0.81")]
    assert client.get("/api/kb/cases", params={"team": "Beta"}).json() == {
        "cases": [],
        "total": 0,
        "teams": [["Acme", 1]],
    }

    rejected = client.patch(f"/api/kb/cases/{case['id']}", json={"status": "rejected", "starred": True}).json()
    assert rejected["status"] == "rejected" and rejected["starred"] is True
    assert client.get("/api/kb/cases").json()["total"] == 0
    assert client.get(f"/api/kb/nodes/{case['cards'][0]['id']}").json()["used_in"] == []
    assert client.patch(f"/api/kb/cases/{case['id']}", json={"status": "gone"}).status_code == 400
    assert client.patch("/api/kb/cases/nope", json={"status": "rejected"}).status_code == 404
    session.close()


def test_the_authors_list_counts_first_hand_articles_on_the_focus(services):
    with services.db.session() as session:
        item = _raw(session, "How we build agents", url="a1")
        item.publisher, item.focus, item.first_hand = "meituan", "build", True
        other = _raw(session, "A model release", url="a2")
        other.publisher, other.focus, other.first_hand = "openai", "background", True
        session.commit()
        authors = {row["key"]: row["articles"] for row in tree.authors(session)}
        assert authors["meituan"] == 1 and authors["openai"] == 0 and len(authors) == len(PUBLISHERS)
        session.commit()


# -- what waits for a model call, and the one-off command --------------------------------------------
def test_only_what_can_add_knowledge_waits_for_a_model_call(services):
    with services.db.session() as session:

        def waiting(title, url, **fields):
            item = _raw(session, title, url=url)
            for key, value in fields.items():
                setattr(item, key, value)
            if item.focus:
                item.extra = {**(item.extra or {}), "intake": {"by": "model", "reason": ""}}
            session.flush()
            return item

        unjudged_paper = waiting("Paper", "w1", source_type="paper")
        unjudged_blog = waiting("Blog", "w2")
        first_hand = waiting("First-hand", "w3", focus="build", first_hand=True)
        second_hand = waiting("Second-hand", "w4", focus="build", first_hand=False)
        background = waiting("Background", "w5", focus="background", first_hand=True)
        by_rules = waiting("By rules", "w6", focus="build", first_hand=True)
        by_rules.extra = {**(by_rules.extra or {}), "intake": {"by": "rule", "reason": ""}}
        session.commit()
        ids = set(session.execute(select(Item.id).where(worth_analysing(signal.allowed()))).scalars())
        assert {unjudged_paper.id, first_hand.id} <= ids
        assert not {unjudged_blog.id, second_hand.id, background.id, by_rules.id} & ids
        session.commit()


def test_the_command_takes_the_articles_with_full_text_first_and_honours_its_limit(settings, web):
    model = ScriptedLLM([_answer([_concept("A")]), _answer([_concept("B")])])
    services = _live(settings, web, model)
    with services.db.session() as session:
        plain = _article(session, "Plain", url="https://acme.example.com/p1")
        plain.attention_score = 0.9
        rich = _article(session, "Rich", url="https://acme.example.com/p2", text="Full text " * 200)
        rich.attention_score = 0.2
        second_hand = _article(session, "Second-hand", url="https://acme.example.com/p3", first_hand=False)
        session.commit()
        assert [item.id for item in kbcli.candidates(session, force=False)] == [rich.id, plain.id]
        # only what was judged 测评 is taken when the command is told so
        assert [item.id for item in kbcli.candidates(session, force=False, focus="eval")] == [rich.id, plain.id]
        rich.focus = "build"
        session.flush()
        assert [item.id for item in kbcli.candidates(session, force=False, focus="eval")] == [plain.id]
        rich.focus = "eval"
        session.flush()
        taken = kbcli.extract(services, session, limit=1, force=False)
        assert taken == {"articles": 1, "points": 1, "cards": 1, "cases": 0}
        assert "Rich" in model.calls[0]["messages"][1]["content"]
        assert kbcli.candidates(session, force=False)[0].id == plain.id
        assert second_hand.id not in {item.id for item in kbcli.candidates(session, force=True)}
        session.commit()


def test_judging_the_library_gives_the_model_what_matters_and_the_rules_the_rest(settings, web):
    def judge(messages):
        rows = json.loads(messages[-1]["content"].split("判断以下材料：\n", 1)[1])
        answers = [{"id": row["id"], "focus": "build", "first_hand": True} for row in rows]
        return LLMResponse(content=json.dumps({"items": answers}))

    model = ScriptedLLM([judge, judge])
    services = _live(settings, web, model)
    with services.db.session() as session:
        analysed = [_raw(session, f"Analysed {i}", url=f"https://acme.example.com/a{i}") for i in range(3)]
        waiting = _raw(session, "Waiting paper", source_type="paper", url="https://arxiv.org/abs/2401.00012")
        old = [_raw(session, f"Old {i}", url=f"https://acme.example.com/o{i}") for i in range(2)]
        for item in analysed:
            item.analysis_status = "done"
        session.commit()

        # the limit keeps the model to the four that matter; the two old ones are marked by the rules
        assert kbcli.judge_library(services, session, limit=4) == {"model": {"build": 4}, "rules": 2}
        assert [item.focus for item in [*analysed, waiting]] == ["build"] * 4 and all(
            item.extra["intake"]["by"] == "model" for item in [*analysed, waiting]
        )
        assert all(item.focus for item in old) and old[0].extra["intake"]["by"] == "rule"
        assert len(model.calls) == 1
        asked = json.loads(model.calls[0]["messages"][1]["content"].split("判断以下材料：\n", 1)[1])
        assert waiting.title in [row["title"] for row in asked] and "Old 0" not in [row["title"] for row in asked]

        # once everything is judged, there is nothing left to ask or to mark
        assert kbcli.judge_library(services, session) == {"model": {}, "rules": 0} and len(model.calls) == 1
        session.commit()


# -- the tree as it was before it was designed, the filing of what stood on it, the 导语 ---------------
def _card(session, parent: KbNode, name: str, *, kind: str = "tool", placed_by: str = "") -> KbNode:
    node = KbNode(
        parent_id=parent.id,
        focus=parent.focus,
        kind="card",
        card_kind=kind,
        name=name,
        origin="ai",
        placed_by=placed_by,
    )
    session.add(node)
    session.flush()
    return node


def test_an_older_tree_keeps_its_rows_and_gets_the_designed_names(services):
    with services.db.session() as session:
        for row in session.execute(select(KbNode)).scalars():
            session.delete(row)
        session.flush()
        build = KbNode(parent_id=None, focus="build", kind="branch", name="搭建", sort_order=0)
        evaluate = KbNode(parent_id=None, focus="eval", kind="branch", name="测评", sort_order=1)
        session.add_all([build, evaluate])
        session.flush()
        harness = KbNode(parent_id=build.id, focus="build", kind="branch", name="harness", sort_order=4)
        frame = KbNode(parent_id=build.id, focus="build", kind="branch", name="框架", sort_order=1)
        watch = KbNode(parent_id=evaluate.id, focus="eval", kind="branch", name="可观测性", sort_order=3)
        mine = KbNode(parent_id=build.id, focus="build", kind="branch", name="我的分支", origin="user")
        # a name the designed tree has in three places: here it is the category of the first level
        coding = KbNode(parent_id=build.id, focus="build", kind="branch", name="Coding agent", sort_order=5)
        session.add_all([harness, frame, watch, mine, coding])
        session.flush()
        bicycle = _card(session, harness, "Bicycle")
        ids = {node.id for node in (harness, frame, watch, mine, bicycle)}

        touched = taxonomy.sync(session)
        session.commit()
        assert {"build", "eval", "build.harness", "build.framework", "eval.observe"} <= set(touched)
        assert (harness.key, harness.name, harness.sort_order) == ("build.harness", "Harness", 5)
        assert harness.definition.startswith("围着模型的那一圈") and frame.name == "框架与运行时"
        assert watch.name == "可观测性与失败归因" and watch.key == "eval.observe"
        assert bicycle.parent_id == harness.id  # the card stayed where it was
        assert (coding.key, coding.parent_id, coding.sort_order) == ("build.coding", build.id, 6)
        assert taxonomy.by_key(session, "build.case.coding") is None  # not taken for the kind of agent
        assert mine.key == f"g-{mine.id}" and mine.name == "我的分支"
        assert ids == {node.id for node in (harness, frame, watch, mine, bicycle)}
        assert taxonomy.by_key(session, "build.app") is None  # what did not exist is not made now
        # every designed category is listed, also the ones not there yet, and the reader's own; no root, no card
        assert taxonomy.outline(session).count("[") == len(taxonomy.SLOTS) - 1

        # later runs leave a name the reader chose alone, and the key with it
        harness.name = "我的 harness"
        assert taxonomy.sync(session) == []
        assert (harness.key, harness.name) == ("build.harness", "我的 harness")
        session.commit()


def test_the_model_files_the_cards_nobody_placed_and_leaves_the_readers_own_alone(settings, web):
    def filer(messages):
        rows = json.loads(messages[-1]["content"].split("要归位的卡片：\n", 1)[1])
        answers = []
        for row in rows:
            if row["name"] == "WaOps":
                answers.append(
                    {
                        "id": row["id"],
                        "key": "UNSORTED",
                        "new": {
                            "under": "build.app.sci",
                            "name": "运维 agent",
                            "definition": "看生产告警、做运维动作的 agent 系统。",
                        },
                    }
                )
            elif row["name"] == "Mystery":
                answers.append({"id": row["id"], "key": "UNSORTED"})
            else:
                answers.append({"id": row["id"], "key": "eval.bench.coding"})
        return LLMResponse(content=json.dumps({"cards": answers}))

    model = ScriptedLLM([filer])
    services = _live(settings, web, model, tidy=True)
    with services.db.session() as session:
        single = taxonomy.by_key(session, "build.arch.single")
        memory = taxonomy.by_key(session, "build.context.memory")
        react = _card(session, single, "ReAct", kind="architecture", placed_by="user")
        reflexion = _card(session, react, "Reflexion", kind="method")
        waops = _card(session, memory, "WaOps")
        mystery = _card(session, memory, "Mystery")
        session.commit()

        events: list = []
        outcome = filing.file_cards(services, session, emit=lambda *event: events.append(event))
        session.commit()
        assert outcome.summary() == {
            "cards": 2,
            "moved": 2,
            "unsorted": 1,
            "grown": ["运维 agent"],
            "kept": 1,
            "failed": 0,
        }
        grown = session.execute(select(KbNode).where(KbNode.name == "运维 agent")).scalar_one()
        assert grown.parent_id == taxonomy.by_key(session, "build.app.sci").id and grown.origin == "ai"
        assert waops.parent_id == grown.id and waops.placed_by == "ai"
        assert mystery.parent_id == taxonomy.unsorted(session, "build").id
        assert react.parent_id == single.id and react.placed_by == "user"  # the reader's card was not touched
        assert reflexion.parent_id == react.id  # and neither was what hangs under it
        prompt = model.calls[0]["messages"][1]["content"]
        assert "[build.app.sci] 搭建 › 应用与领域系统 › 科学与工程" in prompt
        assert "读者放进来的例子：ReAct" in prompt
        assert model.calls[0]["messages"][0]["content"].startswith("你是严谨的技术编辑，维护一棵")
        asked = json.loads(prompt.split("要归位的卡片：\n", 1)[1])
        assert [row["name"] for row in asked] == [
            "WaOps",
            "Mystery",
        ]  # not the reader's card; a card under a card is no unit
        assert (
            asked[1]["cards_under_it"] == 0
            and events[-1][1] == "2 张卡各就各位：移动了 2 张，1 张进了待归类，新建了 运维 agent"
        )

        # a model that cannot be reached fails the batch and moves nothing; the next run asks again
        late = _card(session, memory, "Late")
        session.commit()
        model.steps.append(_unreachable)
        assert filing.file_cards(services, session).summary()["failed"] == 1 and late.parent_id == memory.id
        model.steps.append(filer)
        again = filing.file_cards(services, session).summary()
        assert again["failed"] == 0 and late.parent_id == taxonomy.by_key(session, "eval.bench.coding").id
        # everything is placed now: the model is not asked again
        assert filing.file_cards(services, session).summary()["cards"] == 0 and len(model.calls) == 3
        session.commit()


def test_the_model_says_which_kind_of_agent_each_case_is_about(settings, web):
    def filer(messages):
        rows = json.loads(messages[-1]["content"].split("要归位的实践案例：\n", 1)[1])
        answers = [{"id": row["id"], "key": "eval.case.chat"} for row in rows]
        if len(rows) > 1:
            answers[1] = {
                "id": rows[1]["id"],
                "key": "UNSORTED",
                "new": {"name": "运维 agent", "definition": "看生产告警、做运维动作的 agent。"},
            }
        if len(rows) > 2:
            answers[2] = {"id": rows[2]["id"], "key": "eval.case.coding"}  # a category of the other root
        return LLMResponse(content=json.dumps({"cases": answers}))

    model = ScriptedLLM([filer])
    services = _live(settings, web, model, tidy=True)
    with services.db.session() as session:

        def case(title: str, focus: str, status: str = "active") -> KbCase:
            row = KbCase(team="Acme Team", title=title, focus=focus, status=status)
            session.add(row)
            session.flush()
            return row

        support, ops, patch, gone = (
            case("客服 agent 的评测", "eval"),
            case("告警运维 agent", "build"),
            case("补丁 agent", "build"),
            case("不是案例", "eval", "rejected"),
        )
        session.commit()
        assert filing.file_cases(services, session) == {"cases": 3, "failed": 0, "grown": 1}
        session.commit()
        assert support.branch_id == taxonomy.by_key(session, "eval.case.chat").id
        grown = session.execute(select(KbNode).where(KbNode.name == "运维 agent")).scalar_one()
        assert grown.parent_id == taxonomy.by_key(session, "build.case").id and ops.branch_id == grown.id
        assert patch.branch_id == taxonomy.by_key(session, "build.case").id  # the other root's category is not taken
        assert gone.branch_id is None  # a case that is not a case is not put on the tree
        chat = _child(_child(tree.tree(session)["roots"][1], "具体案例"), "对话 agent")
        assert [leaf["kind"] for leaf in chat["children"]] == ["case"] and chat["children"][0][
            "name"
        ] == "客服 agent 的评测"
        assert chat["cases"] == 1 and chat["cards"] == 0
        prompt = model.calls[0]["messages"][1]["content"]
        assert "[eval.case.chat] 测评 › 具体案例 › 对话 agent" in prompt
        assert "[build.case.llm] 搭建 › 具体案例 › 模型与 LLM 应用" in prompt and "不是案例" not in prompt
        # a category the reader deleted is not made again: the case stands under 具体案例 itself.
        # Only the case that hangs nowhere is asked about; one already filed is left where it is.
        reader.archive_node(session, taxonomy.by_key(session, "eval.case.chat"))
        support.branch_id = None
        session.commit()
        model.steps.append(filer)
        assert filing.file_cases(services, session) == {"cases": 1, "failed": 0, "grown": 0}
        assert support.branch_id == taxonomy.by_key(session, "eval.case").id
        session.commit()
        assert filing.file_cases(services, session) == {"cases": 0, "failed": 0, "grown": 0} and len(model.calls) == 2


def _stale_step(said: dict[str, tuple[str, str]]):
    """The model's answer to the 过时 check: which statements, by id, the new article shows to be outdated."""
    rows = [{"id": key, "quote": quote, "why": why} for key, (quote, why) in said.items()]
    return LLMResponse(content=json.dumps({"stale": rows}, ensure_ascii=False))


def _statements(session, card_name: str) -> tuple[KbNode, list[KbPoint]]:
    card = nodes.find_card(session, card_name)
    points = list(
        session.execute(
            select(KbPoint).where(KbPoint.node_id == card.id).order_by(KbPoint.created_at, KbPoint.id)
        ).scalars()
    )
    return card, points


def test_a_newer_article_marks_the_statements_it_shows_to_be_out_of_date(settings, web):
    model = ScriptedLLM([])
    services = _live(settings, web, model, stale=True)
    with services.db.session() as session:
        older = _article(session, "How we judged agents last year", url="https://acme.example.com/old")
        extract.apply_extraction(
            session,
            older,
            {
                "concepts": [
                    _concept("LLM-as-judge", points=(("原理", "多个评审取多数更稳。"), ("步骤", "先定评测维度。")))
                ],
                "practice": None,
            },
        )
        newer = _article(session, "How we judge agents now", url="https://acme.example.com/new")
        extract.apply_extraction(
            session,
            newer,
            {
                "concepts": [_concept("LLM-as-judge", points=(("原理", "单个强评审已经比多数投票更准。"),))],
                "practice": None,
            },
        )
        session.commit()
        card, (first, second, own) = _statements(session, "LLM-as-judge")
        model.steps.append(
            _stale_step(
                {
                    first.id: ("单个强评审已经比多数投票更准。", "新文章说单个强评审更准，取代多数投票"),
                    "01MADEUP": ("x", "y"),  # named, but never asked about
                }
            )
        )
        events: list[tuple] = []
        done = stale.mark_stale(services, session, [newer], emit=lambda *event: events.append(event))
        assert (done.asked, done.marked, done.failed) == (1, 1, 0)
        session.commit()
        # The mark carries the newer article, its words and why. The statement itself is as it was.
        assert (first.stale_by, first.stale_quote, first.stale_why, first.stale_at is not None) == (
            newer.id,
            "单个强评审已经比多数投票更准。",
            "新文章说单个强评审更准，取代多数投票",
            True,
        )
        assert (first.text, first.item_id) == ("多个评审取多数更稳。", older.id)
        # what was not asked about is not touched: the other old statement, the article's own, an id made up
        assert second.stale_by is None and own.stale_by is None
        prompt = model.calls[0]["messages"][1]["content"]
        assert newer.title in prompt and first.text in prompt and own.text in prompt
        assert [message for kind, message in events] == [
            "核对 1 篇新文章是否让树上的知识点过时",
            "1 条知识点被新文章标为过时",
        ]
        # what the pages and the search say
        page = tree.card_detail(session, card)
        shown = {point["id"]: point for facet in page["facets"] for point in facet["points"]}
        mark = shown[first.id]["stale"]
        assert (mark["item"]["id"], mark["quote"], mark["why"], bool(mark["at"])) == (
            newer.id,
            "单个强评审已经比多数投票更准。",
            "新文章说单个强评审更准，取代多数投票",
            True,
        )
        assert shown[second.id]["stale"] is None and tree.tree(session)["counts"]["stale"] == 1
        found = next(row for row in tree.search_points(session, "取多数") if row["id"] == first.id)
        assert (found["stale_by"], found["stale_why"]) == (newer.id, "新文章说单个强评审更准，取代多数投票")
        assert "stale_by" not in next(row for row in tree.search_points(session, "取多数") if row["id"] == own.id)


def test_an_older_article_cannot_show_a_newer_one_to_be_out_of_date(services):
    with services.db.session() as session:
        seed(session)
        session.commit()
        june = _article(session, "The June take", url="https://acme.example.com/june")
        extract.apply_extraction(
            session,
            june,
            {"concepts": [_concept("LLM-as-judge", points=(("原理", "六月的说法。"),))], "practice": None},
        )
        january = _article(session, "The January take", url="https://acme.example.com/january")
        extract.apply_extraction(
            session,
            january,
            {"concepts": [_concept("LLM-as-judge", points=(("原理", "一月的说法。"),))], "practice": None},
        )
        june.published_at, january.published_at = utcnow() - timedelta(days=180), utcnow() - timedelta(days=330)
        session.commit()
        _card, (june_point, january_point) = _statements(session, "LLM-as-judge")
        # the newer article may show the older statement to be 过时, and not the other way round
        assert stale.stale_candidates(session, june) == [january_point]
        assert stale.stale_candidates(session, january) == []
        # an article whose date is unknown still gets its request
        june.published_at = None
        session.commit()
        assert "日期不详" in stale._stale_prompt(june, [], []) and stale.stale_candidates(session, june) == [
            january_point
        ]


def test_the_check_follows_the_extraction_and_leaves_alone_what_the_reader_kept(settings, web):
    model = ScriptedLLM([])
    services = _live(settings, web, model, stale=True)
    with services.db.session() as session:
        older = _article(session, "How we judged agents last year", url="https://acme.example.com/old")
        extract.apply_extraction(
            session,
            older,
            {"concepts": [_concept("LLM-as-judge", points=(("原理", "多个评审取多数更稳。"),))], "practice": None},
        )
        newer = _article(session, "How we judge agents now", url="https://acme.example.com/new")
        session.commit()
        card, (first,) = _statements(session, "LLM-as-judge")
        model.steps.append(_answer([_concept("LLM-as-judge", points=(("原理", "单个强评审已经比多数投票更准。"),))]))
        model.steps.append(_stale_step({first.id: ("单个强评审已经比多数投票更准。", "取代多数投票")}))
        events: list[tuple] = []
        taken = extract.extract_items(services, session, [newer], emit=lambda *event: events.append(event))
        assert (taken.items, taken.points, taken.stale) == (1, 1, 1) and first.stale_by == newer.id
        assert [message for kind, message in events][-1] == (
            "抽出 1 条知识点，新建 0 张卡，0 个实践案例；1 条旧知识点标为过时"
        )

        # the reader says it still holds: the mark goes, and the machine does not put it back
        reader.patch_point(session, first, stale=False)
        session.commit()
        assert (first.stale_by, first.stale_quote, first.stale_why, first.stale_at, first.stale_kept) == (
            None,
            "",
            "",
            None,
            True,
        )
        assert stale.stale_candidates(session, newer) == []
        model.steps.append(_stale_step({first.id: ("单个强评审已经比多数投票更准。", "取代多数投票")}))
        assert stale.mark_stale(services, session, [newer]) == stale.StaleOutcome() and len(model.calls) == 2
        assert first.text == "多个评审取多数更稳。"  # never changed, marked or not


def test_the_reader_takes_a_mark_off_in_one_request_and_cannot_put_one_on(services, client):
    with services.db.session() as session:
        seed(session)
        session.commit()
        older = _article(session, "How we judged agents last year", url="https://acme.example.com/old")
        extract.apply_extraction(
            session,
            older,
            {
                "concepts": [_concept("LLM-as-judge", points=(("原理", "旧说法。"), ("步骤", "另一条。")))],
                "practice": None,
            },
        )
        newer = _article(session, "How we judge agents now", url="https://acme.example.com/new")
        extract.apply_extraction(
            session,
            newer,
            {"concepts": [_concept("LLM-as-judge", points=(("原理", "新说法。"),))], "practice": None},
        )
        session.commit()
        card, (old, other, _own) = _statements(session, "LLM-as-judge")
        old.stale_by, old.stale_quote, old.stale_why, old.stale_at = newer.id, "新说法。", "新文章改了结论", utcnow()
        session.commit()

        answer = client.patch(f"/api/kb/points/{old.id}", json={"stale": False})
        assert answer.status_code == 200 and answer.json()["stale"] is None
        session.expire_all()
        assert (old.stale_by, old.stale_kept) == (None, True) and stale.stale_candidates(session, newer) == [other]
        assert client.patch(f"/api/kb/points/{old.id}", json={"stale": True}).status_code == 400

        # while a mark stands, the card page says which article put it there
        other.stale_by, other.stale_quote, other.stale_why, other.stale_at = newer.id, "新说法。", "改了结论", utcnow()
        session.commit()
        page = client.get(f"/api/kb/nodes/{card.id}").json()
        shown = {point["id"]: point for facet in page["facets"] for point in facet["points"]}
        assert shown[other.id]["stale"]["item"]["id"] == newer.id and shown[other.id]["stale"]["why"] == "改了结论"
        assert shown[old.id]["stale"] is None


def test_a_case_the_model_gave_no_kind_waits_for_the_filing_of_the_same_round(settings, web):
    def filer(messages):
        rows = json.loads(messages[-1]["content"].split("要归位的实践案例：\n", 1)[1])
        answers = [{"id": row["id"], "key": "eval.case.chat"} for row in rows]
        return LLMResponse(content=json.dumps({"cases": answers}))

    model = ScriptedLLM([filer])
    services = _live(settings, web, model, tidy=True)
    with services.db.session() as session:
        article = _article(session)
        practice = {"title": "Acme 给客服 agent 打分", "results": ["一致率 0.81"]}
        extract.apply_extraction(session, article, {"concepts": [_concept("LLM-as-judge")], "practice": practice})
        case = session.execute(select(KbCase).where(KbCase.item_id == article.id)).scalar_one()
        assert case.status == "active" and case.branch_id is None  # not put under 具体案例 itself unseen
        session.commit()
        assert filing.file_cases(services, session) == {"cases": 1, "failed": 0, "grown": 0}
        assert case.branch_id == taxonomy.by_key(session, "eval.case.chat").id
        session.commit()
        assert filing.unfiled_cases(session) == []  # asked once: what was filed is left where it is


def test_the_model_writes_the_导语_of_each_branch_that_holds_cards_and_nothing_else(settings, web):
    def writer(messages):
        rows = json.loads(messages[-1]["content"].split("分类和它下面的卡片：\n", 1)[1])
        leads = [{"key": row["key"], "lead": f"下面有 {len(row['cards'])} 张卡。"} for row in rows]
        return LLMResponse(content=json.dumps({"leads": [*leads, {"key": "build", "lead": "根不在这一批里。"}]}))

    model = ScriptedLLM([writer])
    services = _live(settings, web, model, tidy=True)
    with services.db.session() as session:
        single = taxonomy.by_key(session, "build.arch.single")
        memory = taxonomy.by_key(session, "build.context.memory")
        _card(session, single, "ReAct", kind="architecture")
        _card(session, memory, "claude-mem")
        reader.move_node(session, _card(session, memory, "Engram"), taxonomy.by_key(session, "build.context.skill").id)
        session.commit()
        assert filing.write_leads(services, session) == 5
        session.commit()
        asked = json.loads(model.calls[0]["messages"][1]["content"].split("分类和它下面的卡片：\n", 1)[1])
        assert [row["key"] for row in asked] == [
            "build.arch",
            "build.arch.single",
            "build.context",
            "build.context.memory",
            "build.context.skill",
        ]
        assert asked[2]["cards"] == [] and asked[2]["under"][1] == {"name": "长期记忆", "cards": ["claude-mem"]}
        assert taxonomy.by_key(session, "build.arch.single").lead == "下面有 1 张卡。"
        assert taxonomy.by_key(session, "build.context.memory").lead == "下面有 1 张卡。"
        assert (
            taxonomy.by_key(session, "build.arch").lead == "下面有 0 张卡。"
        )  # cards below it, none beside its branches
        assert taxonomy.by_key(session, "build").lead == ""  # a root is not asked about
        definition = taxonomy.by_key(session, "build.arch.single").definition
        assert definition == taxonomy.SLOTS["build.arch.single"].definition  # the 导语 is not the definition
        session.commit()


def test_a_card_is_marked_by_where_what_it_says_comes_from(services):
    with services.db.session() as session:
        seed(session)
        session.commit()
        single = taxonomy.by_key(session, "build.arch.single")
        hand, paper, both = (_card(session, single, name) for name in ("From a blog", "From a paper", "From both"))
        for node, kinds in ((hand, ("blog",)), (paper, ("paper",)), (both, ("blog", "repo", "paper"))):
            for kind in kinds:
                article = _article(
                    session,
                    f"Source {kind}",
                    url=f"https://acme.example.com/{node.id}-{kind}",
                    source_type=kind,
                    focus="build",
                )
                extract.link(session, kb_node_items, node_id=node.id, item_id=article.id)
        session.commit()
        assert tree.card_sources(session) == {hand.id: "hand", paper.id: "paper", both.id: "paper"}
        tally = {"hand": 1, "paper": 2, "repo": 0}
        shown = tree.tree(session)
        assert _child(_child(shown["roots"][0], "架构"), "单智能体")["sources"] == tally
        assert shown["counts"]["sources"] == tally and tree.card_detail(session, paper)["source"] == "paper"
        session.commit()


# -- the signal: what a paper or a repository needs to be let in --------------------------
BARS = {"repo_min_stars": 500, "paper_min_citations": 30}
NO_BARS = {"repo_min_stars": 0, "paper_min_citations": 0}


def _openalex(citations: int, *affiliations: str) -> dict:
    return {
        "cited_by_count": citations,
        "authorships": [{"raw_affiliation_strings": [place]} for place in affiliations],
    }


def _repo(session, stars: int, owner: str = "nobody") -> Item:
    """A repository with its stars on it, as a search leaves it."""
    count = session.execute(select(func.count()).select_from(Item)).scalar_one()
    item = _raw(session, f"Repo {count}", source_type="repo", url=f"https://github.com/{owner}/r{count}")
    item.extra = {**(item.extra or {}), "stars": stars}
    session.flush()
    return item


def _worth_analysing(session) -> set[str]:
    return set(session.execute(select(Item.id).where(worth_analysing(signal.allowed()))).scalars())


def test_a_source_is_let_in_by_its_team_its_stars_or_its_citations():
    assert signal.verdict(signal.paper_signal(_openalex(45, "University of Nowhere")), BARS) == (True, "引用 45")
    assert signal.verdict(signal.paper_signal(_openalex(3, "Google DeepMind, London")), BARS) == (True, "出自 Google")
    assert signal.verdict(
        signal.paper_signal(_openalex(3, "Department of Computer Science, Stanford University")), BARS
    ) == (False, "引用 3，门槛 30")
    # a number that could not be read yet lets the source in for now
    assert signal.verdict(signal.paper_signal(None), BARS) == (True, "引用数未知")
    assert signal.verdict({"kind": "repo", "stars": None, "teams": []}, BARS) == (True, "star 数未知")
    team = {"kind": "repo", "stars": 12, "owner": "anthropics", "teams": ["Anthropic"]}
    assert signal.verdict(team, BARS) == (True, "出自 Anthropic")
    assert signal.verdict({**team, "teams": [], "owner": "nobody"}, BARS) == (False, "star 12，门槛 500")
    assert signal.verdict({**team, "teams": [], "owner": "nobody", "stars": 500}, BARS) == (True, "star 500")
    # the team is read off what a paper lists as its authors' places, and only whole names count
    marks = signal.teams_in(["Noah's Ark Lab, Huawei", "Z.ai", "Laws of Singapore", "Meta Platforms"])
    assert marks == ["Meta", "Huawei", "智谱"]
    assert signal.repo_owner("https://github.com/LangChain-AI/langgraph/tree/main") == "langchain-ai"
    assert signal.repo_owner("https://gitlab.com/a/b") == ""


def test_the_number_of_a_paper_is_read_once_and_the_verdict_follows_the_thresholds(settings, web):
    services = _live(settings, web, ScriptedLLM([]))

    def asked(arxiv: str) -> int:
        return sum(request.url.host == "api.openalex.org" and arxiv in request.url.path for request in web.requests)

    web.data["openalex"] = {"2310.00001": _openalex(80), "2310.00002": _openalex(2)}
    with services.db.session() as session:
        cited = _raw(session, "Cited", source_type="paper", url="https://arxiv.org/abs/2310.00001")
        fresh = _raw(session, "Fresh", source_type="paper", url="https://arxiv.org/pdf/2310.00002v3")
        unknown = _raw(session, "Unknown", source_type="paper", url="https://arxiv.org/abs/2310.99999")
        small, theirs, post = _repo(session, 12), _repo(session, 3, "openai"), _raw(session, "Post")
        session.commit()

        passed = signal.check(services, session, [cited, fresh, unknown, small, theirs, post], BARS)
        assert [item.title for item in passed] == ["Cited", "Unknown", theirs.title, "Post"]
        assert cited.extra["signal"]["ok"] is True and cited.extra["signal"]["why"] == "引用 80"
        assert fresh.extra["signal"]["ok"] is False and fresh.extra["signal"]["why"] == "引用 2，门槛 30"
        assert small.extra["signal"]["ok"] is False and theirs.extra["signal"]["why"] == "出自 OpenAI"
        assert "signal" not in (post.extra or {})  # a team's own article needs no number
        assert signal.arxiv_id(fresh) == "2310.00002" and asked("2310.99999") == 1

        # a paper OpenAlex does not know is asked again; one it knows is not
        signal.check(services, session, [cited, unknown], BARS)
        assert (asked("2310.99999"), asked("2310.00001")) == (2, 1)
        before = len(web.requests)

        # what is refused is not worth a model call; a star on it is the reader's own word
        assert _worth_analysing(session) == {cited.id, unknown.id, theirs.id}
        small.starred = True
        session.flush()
        assert small.id in _worth_analysing(session)
        # the thresholds move: every source with a number is judged again, and nothing is asked from anyone
        assert signal.rejudge(session, NO_BARS) == 2 and signal.passes(fresh) and len(web.requests) == before
        assert signal.rejudge(session, BARS) == 2 and not signal.passes(fresh)
        session.commit()


def test_the_thresholds_are_kept_to_whole_numbers(services):
    with services.db.session() as session:
        saved = save_preferences(session, {"repo_min_stars": -5, "paper_min_citations": "many"})
        assert (saved["repo_min_stars"], saved["paper_min_citations"]) == (0, 30)
        saved = save_preferences(session, {"repo_min_stars": 5_000_000, "paper_min_citations": 12})
        assert (saved["repo_min_stars"], saved["paper_min_citations"]) == (1_000_000, 12)
        assert save_preferences(session, {})["repo_min_stars"] == 1_000_000  # left as it was
        session.commit()


def test_a_source_the_signal_refuses_is_judged_but_not_analysed_and_takes_no_slot(settings, web):
    def judge(messages):
        rows = json.loads(messages[-1]["content"].split("判断以下材料：\n", 1)[1])
        answers = [{"id": row["id"], "focus": "eval", "first_hand": True} for row in rows]
        return LLMResponse(content=json.dumps({"items": answers}))

    model = ScriptedLLM([judge, _analysis_step, LLMResponse(content=NOTHING)])
    services = _live(settings, web, model)
    events: list[tuple] = []
    with services.db.session() as session:
        big, tiny = _repo(session, 900), _repo(session, 3)
        session.commit()
        outcome = analyze_collected(services, session, [big.id, tiny.id], emit=lambda *event: events.append(event))
        assert outcome.done == [big.id] and outcome.refused == 1 and outcome.knowledge["items"] == 1
        assert tiny.analysis_status == "pending" and tiny.focus == "eval" and tiny.first_hand is True
        statuses = [message for kind, message in events if kind == "status"]
        assert "开始分析 1 条（本次共收录 2 条），1 条的 star 或引用没到门槛，留在资料库里不分析" in statuses
        assert set(outcome.tidy) == {"filed", "signal", "proposals", "leads"}  # the round of tidying ran
        assert extract.extractable(big) and not extract.extractable(tiny)
        assert kbcli.candidates(session, force=True) == [big]
        assert _worth_analysing(session) == set()
        session.commit()


def _official(session, title, days, *, by="rule", focus="build", first_hand=True) -> Item:
    """An article from an official source, published ``days`` ago.

    ``by`` is who judged it: ``model``, ``rule`` or nobody.
    """
    count = session.execute(select(func.count()).select_from(Item)).scalar_one()
    item = _raw(session, title, url=f"https://acme.example.com/o{count}")
    item.publisher, item.published_at, item.first_hand = "acme", utcnow() - timedelta(days=days), first_hand
    if by:
        item.focus = focus
        item.extra = {**(item.extra or {}), "intake": {"by": by, "reason": "said so"}}
    session.flush()
    return item


def _judge_step(focus_of: dict[str, str]):
    def judge(messages):
        rows = json.loads(messages[-1]["content"].split("判断以下材料：\n", 1)[1])
        answers = [
            {"id": row["id"], "focus": focus_of[row["id"]], "first_hand": True, "reason": "said so"} for row in rows
        ]
        return LLMResponse(content=json.dumps({"items": answers}))

    return judge


def test_an_article_from_an_official_source_is_worth_a_model_call_for_half_a_year(services):
    with services.db.session() as session:
        by_rules, nobody = _official(session, "By rules", 100), _official(session, "Nobody", 10, by="")
        by_model = _official(session, "By model", 150, by="model")
        too_old = _official(session, "Too old", 200)
        background = _official(session, "Background", 10, by="model", focus="background")
        not_theirs = _official(session, "Not theirs", 10, by="model", first_hand=False)
        post = _raw(session, "A post", url="p1")
        post.focus, post.first_hand, post.published_at = "build", True, utcnow() - timedelta(days=100)
        post.extra = {**(post.extra or {}), "intake": {"by": "model", "reason": "said so"}}
        session.commit()
        # Judged by the rules or by nobody: counted, and judged first. Judged by the model: only what it called
        # first-hand on a 关注点. Anybody else's article is held to the month.
        assert _worth_analysing(session) == {by_rules.id, nobody.id, by_model.id}
        assert {too_old.id, background.id, not_theirs.id, post.id}.isdisjoint(_worth_analysing(session))


def test_what_an_official_source_brought_in_and_the_model_has_not_judged_is_listed_newest_first(services):
    with services.db.session() as session:
        old, new = _official(session, "Old", 40), _official(session, "New", 2)
        _official(session, "By model", 1, by="model")
        _official(session, "Too old", 200)
        _raw(session, "Nobody's", url="n1")
        session.commit()
        assert judge.unjudged_official(session) == [new, old]
        assert judge.unjudged_official(session, limit=1) == [new]


def test_what_an_official_source_brought_in_is_judged_without_waiting_for_a_scan(settings, web):
    model = ScriptedLLM([])
    services = _live(settings, web, model)
    at = {"now": datetime.now().astimezone()}
    scheduler = Scheduler(services, clock=lambda: at["now"])
    with services.db.session() as session:
        new, old = _official(session, "New", 2), _official(session, "Old", 40)
        post = _raw(session, "A post", url="s1")
        post.focus, post.first_hand = "build", True
        post.extra = {**(post.extra or {}), "intake": {"by": "rule", "reason": "按关键词判断"}}
        session.commit()
        model.steps.append(_judge_step({new.id: "eval", old.id: "background"}))
        assert (
            scheduler.tick() is None and model.calls == []
        )  # the first look of a process: the Mac may only be stirring
        at["now"] += timedelta(minutes=1)
        assert scheduler.tick() is None  # the daily scan is off: this is not its doing
        session.expire_all()
        assert (new.focus, new.extra["intake"]["by"]) == ("eval", "model") and old.focus == "background"
        assert post.extra["intake"]["by"] == "rule"  # nobody else's article is asked about
        assert _worth_analysing(session) == {new.id}
        assert scheduler.tick() is None and len(model.calls) == 1  # nothing is left to ask


def test_a_model_that_judges_nothing_is_not_asked_again_every_minute(settings, web):
    model = ScriptedLLM([])
    services = _live(settings, web, model)
    at = {"now": datetime.now().astimezone()}
    scheduler = Scheduler(services, clock=lambda: at["now"])

    def later(minutes: int) -> None:
        """The clock moves on a Mac that stayed awake: the look before the next came a minute earlier."""
        at["now"] += timedelta(minutes=minutes)
        scheduler._last_tick = at["now"] - timedelta(minutes=1)

    with services.db.session() as session:
        _official(session, "New", 2)
        session.commit()
        scheduler.tick()
        later(1)
        scheduler.tick()
        later(1)
        scheduler.tick()
        assert len(model.calls) == 1  # not before a quarter of an hour has gone
        later(15)
        scheduler.tick()
        later(16)
        scheduler.tick()
        assert len(model.calls) == 2  # and the second wait is twice as long


def test_nothing_is_asked_of_the_official_sources_while_a_run_is_open(settings, web):
    model = ScriptedLLM([])
    services = _live(settings, web, model)
    at = {"now": datetime.now().astimezone()}
    scheduler = Scheduler(services, clock=lambda: at["now"])
    with services.db.session() as session:
        _official(session, "New", 2)
        create_scan(session, scope="industry", question="A week of news?", preset_id=None, time_range="week")
        session.commit()
        scheduler.tick()
        at["now"] += timedelta(minutes=1)
        assert scheduler.tick() is None and model.calls == []  # a scan judges what it collected itself


def test_what_rests_only_on_refused_sources_leaves_the_tree_and_comes_back_with_the_threshold(services):
    with services.db.session() as session:
        seed(session)
        session.commit()
        memory = taxonomy.by_key(session, "build.context.memory")
        low, high = _repo(session, 3), _repo(session, 900)
        alone = _card(session, memory, "Alone")
        mixed, starred, placed = (_card(session, memory, name) for name in ("Mixed", "Starred", "Placed"))
        starred.starred, placed.placed_by = True, "user"
        for node in (alone, starred, placed):
            extract.link(session, kb_node_items, node_id=node.id, item_id=low.id)
        for item in (low, high):
            extract.link(session, kb_node_items, node_id=mixed.id, item_id=item.id)
        # a card with nothing of its own hangs under a card that goes: it goes with it
        note = _card(session, alone, "Note")
        # a card that holds a card which stays by its own sources stays too
        holder = _card(session, memory, "Holder")
        keeper = _card(session, holder, "Keeper")
        extract.link(session, kb_node_items, node_id=holder.id, item_id=low.id)
        extract.link(session, kb_node_items, node_id=keeper.id, item_id=high.id)
        mine = KbNode(parent_id=memory.id, focus="build", kind="card", name="Mine", origin="user", placed_by="user")
        session.add(mine)
        refused_case = KbCase(
            team="Nobody", title="A small team's case", item_id=low.id, focus="build", status="active"
        )
        kept_case = KbCase(team="Somebody", title="A cited case", item_id=high.id, focus="build", status="active")
        judged = KbCase(
            team="Nobody",
            title="A proposal, not a case",
            item_id=low.id,
            focus="build",
            status="rejected",
            review="只是提出了一个方法",
        )
        session.add_all([refused_case, kept_case, judged])
        session.commit()
        signal.check(services, session, [low, high], BARS)

        assert stale.settle_signal(session) == {"cards": 2, "cases": 1, "back": 0}
        session.commit()
        assert alone.status == "archived" and alone.retired_by == "signal" and note.retired_by == "signal"
        assert [node.status for node in (mixed, starred, placed, mine, holder, keeper)] == ["active"] * 6
        assert refused_case.status == "rejected"
        assert refused_case.review == "来源的 star 或引用没到门槛（star 3，门槛 500）" and refused_case.reviewed_at
        assert kept_case.status == "active" and judged.review == "只是提出了一个方法"  # the model's word is not touched
        assert tree.tree(session)["counts"]["retired"] == {"signal": 2}
        assert stale.settle_signal(session) == {"cards": 0, "cases": 0, "back": 0}  # nothing more to do

        # the reader says the case stays: it is left alone from now on
        reader.patch_case(session, refused_case, status="active")
        session.commit()
        assert refused_case.review == stale.READER_KEPT and refused_case.status == "active"
        stale.settle_signal(session)
        assert refused_case.status == "active"
        # what the reader took out stays out
        deleted = _card(session, memory, "Deleted")
        extract.link(session, kb_node_items, node_id=deleted.id, item_id=low.id)
        reader.archive_node(session, deleted)
        session.commit()

        # the threshold comes down: each source is judged again from what it has, and the tree follows
        signal.rejudge(session, NO_BARS)
        assert stale.settle_signal(session) == {"cards": 0, "cases": 0, "back": 2}
        assert alone.status == "active" and alone.retired_by == "" and note.status == "active"
        assert deleted.status == "archived" and deleted.retired_by == "reader"
        # and goes up again
        signal.rejudge(session, BARS)
        assert stale.settle_signal(session) == {"cards": 2, "cases": 0, "back": 0}
        session.commit()


def test_moving_a_threshold_in_the_preferences_moves_the_tree_at_once(client):
    session = client.app.state.services.db.session()
    seed(session)
    memory = taxonomy.by_key(session, "build.context.memory")
    low = _repo(session, 3)
    signal.check(client.app.state.services, session, [low], BARS)
    card = _card(session, memory, "Only on a small repository")
    extract.link(session, kb_node_items, node_id=card.id, item_id=low.id)
    session.commit()
    assert client.get("/api/kb/tree").json()["counts"]["cards"] == 1

    answer = client.put("/api/preferences", json={"repo_min_stars": 0}).json()
    assert answer["preferences"]["repo_min_stars"] == 0 and answer["settled"] == {"cards": 0, "cases": 0, "back": 0}
    session.expire_all()
    assert client.put("/api/preferences", json={"repo_min_stars": 500}).json()["settled"] == {
        "cards": 1,
        "cases": 0,
        "back": 0,
    }
    session.expire_all()
    tree = client.get("/api/kb/tree").json()
    assert tree["counts"]["cards"] == 0 and tree["counts"]["retired"] == {"signal": 1}
    # a change to something else does not wake the signal
    assert client.put("/api/preferences", json={"max_items_per_scan": 20}).json()["settled"] == {}
    session.close()


def test_the_round_asks_again_for_what_it_refused_and_brings_back_what_rose(settings, web):
    services = _live(settings, web, ScriptedLLM([]))
    web.data["openalex"] = {"2310.00003": _openalex(2)}
    with services.db.session() as session:
        seed(session)
        session.commit()
        paper = _raw(session, "Fresh paper", source_type="paper", url="https://arxiv.org/abs/2310.00003")
        signal.check(services, session, [paper], BARS)
        card = _card(session, taxonomy.by_key(session, "eval.method.offline.grading"), "Grading on a shoestring")
        extract.link(session, kb_node_items, node_id=card.id, item_id=paper.id)
        session.commit()
        assert stale.settle_signal(session)["cards"] == 1
        session.commit()

        # the same number again changes nothing
        assert tidy._ask_again(services, session, BARS, None) == {"cards": 0, "cases": 0, "back": 0}
        web.data["openalex"]["2310.00003"] = _openalex(40)
        assert tidy._ask_again(services, session, BARS, None) == {"cards": 0, "cases": 0, "back": 1}
        assert card.status == "active" and card.retired_by == ""
        # a paper collected more than a month ago is outside what is looked at again
        old = _raw(session, "Old paper", source_type="paper", url="https://arxiv.org/abs/2310.00004")
        old.created_at = utcnow() - timedelta(days=40)
        session.flush()
        web.data["openalex"]["2310.00004"] = _openalex(1)
        signal.check(services, session, [old], BARS)
        before = len(web.requests)
        tidy._ask_again(services, session, BARS, None)
        assert len(web.requests) == before
        session.commit()


def test_a_lookup_that_is_not_answered_keeps_what_was_read_before(settings, web):
    services = _live(settings, web, ScriptedLLM([]))
    web.data["openalex"] = {"2310.00006": _openalex(2)}
    with services.db.session() as session:
        paper = _raw(session, "Low", source_type="paper", url="https://arxiv.org/abs/2310.00006")
        assert signal.check(services, session, [paper], BARS) == [] and paper.extra["signal"]["found"] is True

        # asked again and not answered: the paper is not suddenly one with no citations
        web.fail_hosts.add("api.openalex.org")
        assert signal.check(services, session, [paper], BARS, refresh=True) == []
        assert paper.extra["signal"]["citations"] == 2 and paper.extra["signal"]["ok"] is False
        # one never read that is not answered for is let in for now, and asked about another time
        other = _raw(session, "Unread", source_type="paper", url="https://arxiv.org/abs/2310.00007")
        assert [item.title for item in signal.check(services, session, [other], BARS)] == ["Unread"]
        assert other.extra["signal"]["found"] is False and not signal._known(other)
        session.commit()


def test_the_command_reads_the_whole_library_and_settles_the_tree(settings, web):
    services = _live(settings, web, ScriptedLLM([]))
    web.data["openalex"] = {"2310.00005": _openalex(60)}
    with services.db.session() as session:
        seed(session)
        session.commit()
        memory = taxonomy.by_key(session, "build.context.memory")
        low = _repo(session, 20)
        _repo(session, 1, "google")
        paper = _raw(session, "Cited", source_type="paper", url="https://arxiv.org/abs/2310.00005")
        card = _card(session, memory, "On a small repository")
        extract.link(session, kb_node_items, node_id=card.id, item_id=low.id)
        session.commit()
        assert kbcli.set_signal(services, session) == {
            "items": 3,
            "let_in": 2,
            "refused": 1,
            "cards": 1,
            "cases": 0,
            "back": 0,
        }
        assert card.status == "archived" and paper.extra["signal"]["ok"] is True
        session.commit()


# -- the round of tidying: what the machine proposes, and the 导语 -------------------------
def _names(session, branch: KbNode) -> list[str]:
    """The names directly under a branch, cards and branches alike."""
    rows = session.execute(select(KbNode).where(KbNode.parent_id == branch.id)).scalars()
    return sorted(row.name for row in rows)


def test_a_branch_the_machine_grew_is_marked_new_until_the_reader_opens_it(client):
    session = client.app.state.services.db.session()
    seed(session)
    memory = taxonomy.by_key(session, "build.context.memory")
    grown = extract.grow_branch(
        session, {"under": memory.key, "name": "记忆压缩", "definition": "把对话压成摘要再存。"}
    )
    session.commit()
    assert nodes.is_new(grown) and nodes.is_grown(grown)
    assert not nodes.is_new(memory) and not nodes.is_grown(memory) and not nodes.is_fresh(grown)
    tree = client.get("/api/kb/tree").json()
    context = _child(tree["roots"][0], "上下文与记忆")
    assert tree["counts"]["new"] == 1 and tree["roots"][0]["has_new"] and context["has_new"]
    leaf = next(row for row in _child(context, "长期记忆")["children"] if row["name"] == "记忆压缩")
    assert leaf["new"] and leaf["definition"] == "把对话压成摘要再存。" and leaf["opened_at"] is None
    assert client.post(f"/api/kb/nodes/{grown.id}/open").status_code == 200
    session.expire_all()
    tree = client.get("/api/kb/tree").json()
    assert tree["counts"]["new"] == 0 and not tree["roots"][0]["has_new"]
    session.close()


def test_a_crowded_category_gets_a_split_proposal_and_moves_only_when_the_reader_applies_it(settings, web):
    def splitter(messages):
        row = json.loads(messages[-1]["content"].split("卡片太多的分类：\n", 1)[1])[0]
        cards = [card for card in row["cards"] if not card["reader_placed"]]
        groups = [
            {
                "name": "记忆写入",
                "definition": "怎么把对话压成记忆存进去。",
                "cards": [card["name"] for card in cards[:2]] + [cards[3]["name"], "没有这张卡"],
            },
            {
                "name": "记忆检索",
                "definition": "怎么按需把记忆找回来。",
                "cards": [cards[1]["name"], cards[2]["name"], "Mine"],
            },
        ]
        return LLMResponse(
            content=json.dumps({"splits": [{"key": row["key"], "why": "写入和检索是两件事。", "groups": groups}]})
        )

    model = ScriptedLLM([splitter, splitter])
    services = _live(settings, web, model, tidy=True)
    with services.db.session() as session:
        seed(session)
        session.commit()
        memory = taxonomy.by_key(session, "build.context.memory")
        cards = [_card(session, memory, f"Card {index}") for index in range(tidy.SPLIT_AT + 1)]
        mine = _card(session, memory, "Mine", placed_by="user")
        session.commit()

        assert tidy.propose_splits(services, session) == 1
        session.commit()
        asked = json.loads(model.calls[0]["messages"][1]["content"].split("卡片太多的分类：\n", 1)[1])
        assert [row["key"] for row in asked] == ["build.context.memory"]
        assert asked[0]["path"] == "搭建 › 上下文与记忆 › 长期记忆" and asked[0]["children"] == []
        assert asked[0]["cards"][0] == {
            "id": cards[0].id,
            "name": "Card 0",
            "about": "",
            "source": "",  # no article is linked to it, so it has none
            "reader_placed": False,
        }
        assert [card["reader_placed"] for card in asked[0]["cards"]][-1] is True
        assert all(card.parent_id == memory.id for card in cards)  # nothing moves before the reader says so

        [proposal] = tree.tree(session)["proposals"]
        assert (proposal["kind"], proposal["branch"], proposal["path"]) == (
            "split",
            "长期记忆",
            ["搭建", "上下文与记忆", "长期记忆"],
        )
        assert proposal["title"] == "把「长期记忆」拆成 2 类" and proposal["why"] == "写入和检索是两件事。"
        # a name that is no card of this branch is dropped; the reader's card is not taken even when named
        assert [group["cards"] for group in proposal["payload"]["groups"]] == [
            ["Card 0", "Card 1", "Card 3"],
            ["Card 2"],
        ]
        assert tidy.propose_splits(services, session) == 0 and len(model.calls) == 1  # open: the branch is left alone

        tidy.apply_proposal(session, tidy.load_proposal(session, proposal["id"]))
        session.commit()
        writing = session.execute(select(KbNode).where(KbNode.name == "记忆写入")).scalar_one()
        reading = session.execute(select(KbNode).where(KbNode.name == "记忆检索")).scalar_one()
        assert writing.parent_id == memory.id and reading.parent_id == memory.id
        assert _names(session, writing) == ["Card 0", "Card 1", "Card 3"] and _names(session, reading) == ["Card 2"]
        assert _names(session, memory) == sorted(
            [*(f"Card {index}" for index in range(4, tidy.SPLIT_AT + 1)), "Mine", "记忆写入", "记忆检索"]
        )
        assert writing.definition == "怎么把对话压成记忆存进去。" and writing.origin == "ai" and nodes.is_new(writing)
        assert cards[0].placed_by == "ai"  # the reader approved the plan, not each card
        assert mine.parent_id == memory.id and mine.placed_by == "user"
        done = session.get(KbProposal, proposal["id"])
        assert done.status == "applied" and done.decided_at is not None
        with pytest.raises(ValueError):  # not twice
            tidy.apply_proposal(session, tidy.load_proposal(session, proposal["id"]))
        assert tree.tree(session)["proposals"] == []

        # crowded again at once: a split applied this week leaves the branch alone
        for index in range(3):
            _card(session, memory, f"Late {index}")
        session.commit()
        assert tidy.propose_splits(services, session) == 0 and len(model.calls) == 1
        done.decided_at = utcnow() - timedelta(days=8)
        session.flush()
        assert tidy.propose_splits(services, session) == 1 and len(model.calls) == 2
        session.commit()
        [second] = tree.tree(session)["proposals"]
        tidy.dismiss_proposal(session, tidy.load_proposal(session, second["id"]))
        session.commit()
        assert tidy.propose_splits(services, session) == 0 and len(model.calls) == 2
        ignored = session.get(KbProposal, second["id"])
        assert ignored.status == "dismissed" and ignored.decided_at is not None
        ignored.decided_at = utcnow() - timedelta(days=31)
        session.flush()
        model.steps.append(lambda messages: LLMResponse(content='{"splits": []}'))  # a month later it is asked again
        assert tidy.propose_splits(services, session) == 0 and len(model.calls) == 3
        session.commit()


def test_a_proposal_is_applied_or_dismissed_over_http(client):
    session = client.app.state.services.db.session()
    seed(session)
    memory = taxonomy.by_key(session, "build.context.memory")
    session.add(
        KbProposal(kind="rename", node_id=memory.id, title="把「长期记忆」改名为「记忆」", payload={"name": "记忆"})
    )
    session.commit()
    [proposal] = client.get("/api/kb/tree").json()["proposals"]
    assert proposal["status"] == "open" and proposal["decided_at"] is None
    assert client.post("/api/kb/proposals/nope/apply").status_code == 404
    answer = client.post(f"/api/kb/proposals/{proposal['id']}/apply")
    assert answer.status_code == 200 and answer.json()["status"] == "applied" and answer.json()["decided_at"]
    assert client.post(f"/api/kb/proposals/{proposal['id']}/dismiss").status_code == 400
    assert client.get("/api/kb/tree").json()["proposals"] == []  # decided ones leave the list
    session.expire_all()
    assert taxonomy.by_key(session, "build.context.memory").name == "记忆"
    other = KbProposal(kind="remove", node_id=memory.id, title="删掉", payload={})
    session.add(other)
    session.commit()
    assert client.post(f"/api/kb/proposals/{other.id}/dismiss").json()["status"] == "dismissed"
    # a proposal about a branch that left the tree is not shown, and is closed by the next round of tidying
    stale = KbProposal(kind="remove", node_id=memory.id, title="删掉", payload={})
    session.add(stale)
    session.commit()
    reader.archive_node(session, taxonomy.by_key(session, memory.key))
    session.commit()
    assert client.get("/api/kb/tree").json()["proposals"] == []
    services = client.app.state.services
    tidy.propose(services, session)  # what the round of tidying does first; demo mode asks no model
    session.commit()
    assert session.get(KbProposal, stale.id).status == "dismissed"
    session.close()


def test_sub_categories_are_checked_for_overlap_and_names_only_when_they_change(settings, web):
    def checker(messages):
        return LLMResponse(
            content=json.dumps(
                {
                    "issues": [
                        {
                            "branch": "eval.bench.coding",
                            "kind": "rename",
                            "name": "编程与软件工程 Agent",
                            "why": "名字太窄。",
                        },
                        {
                            "branch": "eval.bench.research",
                            "kind": "overlap",
                            "into": "eval.bench.tool",
                            "why": "两个定义说的是同一件事。",
                        },
                        {
                            "branch": "eval.method.offline",
                            "kind": "overlap",
                            "into": "nowhere",
                            "why": "并进去的分类不存在。",
                        },
                        {
                            "branch": "nowhere",
                            "kind": "overlap",
                            "into": "eval.bench.tool",
                            "why": "不是这个分类的子类。",
                        },
                    ]
                }
            )
        )

    model = ScriptedLLM([checker] * 40)
    services = _live(settings, web, model, tidy=True)
    with services.db.session() as session:
        seed(session)
        session.commit()
        research, tool = taxonomy.by_key(session, "eval.bench.research"), taxonomy.by_key(session, "eval.bench.tool")
        _card(session, research, "DeepResearch bench")
        _card(session, research, "BrowseComp")
        _card(session, tool, "ToolBench")
        asked_before = len(model.calls)
        assert tidy.propose_cleanup(services, session) == 1
        session.commit()
        assert len(model.calls) > asked_before
        [proposal] = tree.tree(session)["proposals"]
        assert (proposal["kind"], proposal["title"], proposal["why"]) == (
            "merge",
            "把「搜索与深度研究」并进「工具调用与业务流程」",
            "两个定义说的是同一件事。",
        )
        assert proposal["payload"] == {"into_id": tool.id}  # a designed name is not renamed, a stray key is not taken

        # nothing under the categories changed: nobody is asked again
        calls = len(model.calls)
        assert tidy.propose_cleanup(services, session) == 0 and len(model.calls) == calls
        # a sub-category appears under one category: that one is asked about, alone
        offline = taxonomy.by_key(session, "eval.method.offline")
        extract.grow_branch(session, {"under": offline.key, "name": "Agent 裁判", "definition": "考 agent 当裁判。"})
        session.commit()
        model.steps = [checker]
        assert tidy.propose_cleanup(services, session) == 0 and len(model.calls) == calls + 1
        asked = json.loads(model.calls[-1]["messages"][1]["content"].split("分类和它的子类：\n", 1)[1])
        assert [row["key"] for row in asked] == ["eval.method.offline"]
        assert next(child for child in asked[0]["children"] if child["name"] == "Agent 裁判")["designed"] is False

        # applying the merge: what hung under the one goes under the other, and it is not grown again
        tidy.apply_proposal(session, tidy.load_proposal(session, proposal["id"]))
        session.commit()
        assert research.status == "archived" and research.retired_by == "reader"
        assert _names(session, tool) == ["BrowseComp", "DeepResearch bench", "ToolBench"]
        assert (
            taxonomy.by_key(session, "eval.bench.research") is None
            and taxonomy.ensure(session, "eval.bench.research") is None
        )
        assert taxonomy.by_key(session, "eval.bench.coding").status == "active"
        session.commit()


def test_a_grown_sub_category_can_be_renamed_by_a_proposal_but_a_designed_one_cannot(settings, web):
    def renamer(messages):
        return LLMResponse(
            content=json.dumps(
                {"issues": [{"branch": "g-no", "kind": "rename", "name": "记忆与压缩", "why": "下面一半是压缩。"}]}
            )
        )

    model = ScriptedLLM([renamer, renamer])
    services = _live(settings, web, model, tidy=True)
    with services.db.session() as session:
        seed(session)
        session.commit()
        memory = taxonomy.by_key(session, "build.context.memory")
        grown = extract.grow_branch(
            session, {"under": memory.key, "name": "记忆检索", "definition": "怎么把记忆找回来。"}
        )
        other = extract.grow_branch(
            session, {"under": memory.key, "name": "记忆遗忘", "definition": "怎么忘掉没用的。"}
        )
        session.commit()
        model.steps = [renamer]

        # the key the model is given is the one the tree has now
        def by_key(messages):
            rows = json.loads(messages[-1]["content"].split("分类和它的子类：\n", 1)[1])
            row = next(row for row in rows if row["key"] == memory.key)
            target = next(child for child in row["children"] if child["name"] == "记忆检索")
            return LLMResponse(
                content=json.dumps(
                    {
                        "issues": [
                            {
                                "branch": target["key"],
                                "kind": "rename",
                                "name": "记忆检索与排序",
                                "why": "下面一半是排序。",
                            }
                        ]
                    }
                )
            )

        model.steps = [by_key]
        assert tidy.propose_cleanup(services, session) == 1
        session.commit()
        [proposal] = tree.tree(session)["proposals"]
        assert proposal["title"] == "把「记忆检索」改名为「记忆检索与排序」" and proposal["path"][-2:] == [
            "长期记忆",
            "记忆检索",
        ]
        assert grown.name == "记忆检索"  # not before the reader applies it
        tidy.apply_proposal(session, tidy.load_proposal(session, proposal["id"]))
        session.commit()
        assert grown.name == "记忆检索与排序" and grown.definition == "怎么把记忆找回来。" and other.name == "记忆遗忘"
        session.commit()


def test_a_branch_the_machine_grew_that_stayed_empty_for_a_month_is_proposed_for_removal(services):
    with services.db.session() as session:
        seed(session)
        session.commit()
        memory = taxonomy.by_key(session, "build.context.memory")
        old = extract.grow_branch(
            session, {"under": memory.key, "name": "记忆压缩", "definition": "把对话压成摘要再存。"}
        )
        old.created_at = utcnow() - timedelta(days=31)
        fresh = extract.grow_branch(
            session, {"under": memory.key, "name": "记忆遗忘", "definition": "怎么忘掉没用的。"}
        )
        session.commit()
        assert tidy.propose_removals(session) == 1
        [proposal] = tree.tree(session)["proposals"]
        assert (proposal["kind"], proposal["title"], proposal["node_id"]) == (
            "remove",
            "删掉空了三十天的「记忆压缩」",
            old.id,
        )
        assert tidy.propose_removals(session) == 0  # one is waiting already
        # a card, or a case, under it keeps a branch
        tidy.dismiss_proposal(session, tidy.load_proposal(session, proposal["id"]))
        _card(session, old, "Something at last")
        KbCase(team="Acme", title="A case", focus="build", status="active", branch_id=fresh.id)
        session.commit()
        assert tidy.propose_removals(session) == 0
        tidy.apply_proposal(
            session, tidy.load_proposal(session, tree.tree(session)["proposals"][0]["id"])
        ) if False else None
        session.commit()


def test_an_empty_grown_branch_is_taken_out_when_the_reader_applies_it(services):
    with services.db.session() as session:
        seed(session)
        session.commit()
        memory = taxonomy.by_key(session, "build.context.memory")
        old = extract.grow_branch(
            session, {"under": memory.key, "name": "记忆压缩", "definition": "把对话压成摘要再存。"}
        )
        old.created_at = utcnow() - timedelta(days=31)
        session.commit()
        tidy.propose_removals(session)
        session.commit()
        [proposal] = tree.tree(session)["proposals"]
        tidy.apply_proposal(session, tidy.load_proposal(session, proposal["id"]))
        session.commit()
        assert old.status == "archived" and old.retired_by == "reader"
        assert extract.grow_branch(session, {"under": memory.key, "name": "记忆压缩", "definition": "…"}) is None
        session.commit()


def test_the_导语_is_rewritten_only_where_something_under_it_changed(settings, web):
    def writer(messages):
        rows = json.loads(messages[-1]["content"].split("分类和它下面的卡片：\n", 1)[1])
        leads = [
            {"key": row["key"], "lead": f"下面有 {len(row['cards'])} 张卡。", "definition": "机器写的新定义。"}
            for row in rows
        ]
        return LLMResponse(content=json.dumps({"leads": leads}))

    def asked(call: dict) -> list[dict]:
        return json.loads(call["messages"][1]["content"].split("分类和它下面的卡片：\n", 1)[1])

    model = ScriptedLLM([writer, writer, writer, writer])
    services = _live(settings, web, model, tidy=True)
    with services.db.session() as session:
        seed(session)
        session.commit()
        single = taxonomy.by_key(session, "build.arch.single")
        memory = taxonomy.by_key(session, "build.context.memory")
        skill = taxonomy.by_key(session, "build.context.skill")
        _card(session, single, "ReAct")
        _card(session, memory, "claude-mem")
        _card(session, skill, "Engram")
        session.commit()
        assert filing.write_leads(services, session) == 5
        assert memory.lead == "下面有 1 张卡。" and memory.lead_signature == "claude-mem"
        assert single.definition == taxonomy.SLOTS["build.arch.single"].definition  # designed: never by the model

        # nothing under anything changed: nobody is asked
        assert filing.write_leads(services, session, changed_only=True) == 0 and len(model.calls) == 1
        # a card arrives under one sub-category: that one and what is above it are asked about
        _card(session, memory, "mem0")
        session.commit()
        assert filing.write_leads(services, session, changed_only=True) == 2 and len(model.calls) == 2
        assert [row["key"] for row in asked(model.calls[1])] == ["build.context", "build.context.memory"]
        assert memory.lead == "下面有 2 张卡。" and single.lead == "下面有 1 张卡。"

        # on a branch the machine grew the model may bring its definition up to date
        grown = extract.grow_branch(
            session, {"under": memory.key, "name": "记忆压缩", "definition": "把对话压成摘要。"}
        )
        _card(session, grown, "Letta")
        session.commit()
        assert filing.write_leads(services, session, changed_only=True) == 3
        assert [row["key"] for row in asked(model.calls[2])][-1] == grown.key
        assert grown.lead == "下面有 1 张卡。" and grown.definition == "机器写的新定义。"
        assert memory.definition == taxonomy.SLOTS["build.context.memory"].definition

        # a practice case under a branch is something under it too (what is above it is told about cards only)
        session.add(KbCase(team="Acme", title="客服 agent 的实践", focus="build", status="active", branch_id=skill.id))
        session.commit()
        assert filing.write_leads(services, session, changed_only=True) == 1
        rows = asked(model.calls[3])
        assert [row["key"] for row in rows] == ["build.context.skill"] and rows[0]["cases"] == ["客服 agent 的实践"]
        session.commit()


def test_the_round_of_tidying_runs_each_step_and_one_that_fails_does_not_stop_the_rest(settings, web, monkeypatch):
    def broken(*args, **kwargs):
        raise RuntimeError("the model did not answer")

    model = ScriptedLLM([])
    services = _live(settings, web, model, tidy=True)
    events: list[tuple] = []
    monkeypatch.setattr(tidy, "propose_splits", broken)
    with services.db.session() as session:
        seed(session)
        session.commit()
        done = tidy.tidy(services, session, emit=lambda *event: events.append(event))
        assert set(done) == {"filed", "signal", "leads"}
        assert done["leads"] == 0 and done["signal"] == {"cards": 0, "cases": 0, "back": 0}
        assert any(kind == "warn" and "「proposals」这一步没有做成" in message for kind, message in events)
        assert model.calls == []  # a quiet day: nothing to ask
        session.commit()


def test_a_branch_left_with_nothing_under_it_loses_its_导语_without_a_call(settings, web):
    def writer(messages):
        rows = json.loads(messages[-1]["content"].split("分类和它下面的卡片：\n", 1)[1])
        return LLMResponse(content=json.dumps({"leads": [{"key": row["key"], "lead": "下面有卡。"} for row in rows]}))

    model = ScriptedLLM([writer])
    services = _live(settings, web, model, tidy=True)
    with services.db.session() as session:
        seed(session)
        session.commit()
        single, memory = taxonomy.by_key(session, "build.arch.single"), taxonomy.by_key(session, "build.context.memory")
        _card(session, single, "ReAct")
        claude_mem = _card(session, memory, "claude-mem")
        session.commit()
        assert filing.write_leads(services, session) == 4 and memory.lead == "下面有卡。"

        # the card under it leaves the tree: what the 导语 said is no longer there
        claude_mem.status, claude_mem.retired_by = "archived", "signal"
        session.commit()
        assert filing.write_leads(services, session, changed_only=True) == 0 and len(model.calls) == 1
        assert memory.lead == "" and memory.lead_signature == "" and single.lead == "下面有卡。"
        session.commit()


# -- a paper a top venue took, and the half year -------------------------------------------
def _paper(note: str = "", journal: str = "") -> Item:
    return Item(source_type="paper", extra={"comment": note, "journal_ref": journal})


def test_a_paper_a_top_venue_took_is_let_in_whatever_its_citations():
    assert signal.paper_venue(_paper("Accepted at ICSE 2027 (Software Engineering in Practice track).")) == "ICSE"
    assert signal.paper_venue(_paper("17 pages, appearing in the Proceedings of the AAAI Conference")) == "AAAI"
    assert signal.paper_venue(_paper(journal="Nature Machine Intelligence, 2026")) == "Nature"
    # a workshop takes almost anything, a submission is not an acceptance, and a link names no venue
    assert signal.paper_venue(_paper("Accepted at the AAAI-27 Workshop on Human-AI Collaboration")) == ""
    assert signal.paper_venue(_paper("Accepted at the NeurIPS 2026 Verify-Agents Workshop")) == ""
    assert signal.paper_venue(_paper("EMNLP2026 submitted")) == ""
    assert signal.paper_venue(_paper("14 pages, https://www.example.com/NeurIPS-notes")) == ""
    assert signal.paper_venue(_paper("on the nature of agent loops, see www.example.com")) == ""
    assert signal.verdict({"kind": "paper", "citations": 1, "teams": [], "venue": "ICSE"}, BARS) == (True, "发在 ICSE")


def test_a_paper_a_top_venue_took_brings_its_card_back(settings, web):
    services = _live(settings, web, ScriptedLLM([]))
    web.data["openalex"] = {"2310.00008": _openalex(1, "University of Nowhere")}
    with services.db.session() as session:
        seed(session)
        session.commit()
        paper = _raw(session, "Practice at a conference", source_type="paper", url="https://arxiv.org/abs/2310.00008")
        signal.check(services, session, [paper], BARS)
        card = _card(session, taxonomy.by_key(session, "eval.method.offline.design"), "What they deployed")
        extract.link(session, kb_node_items, node_id=card.id, item_id=paper.id)
        session.commit()
        assert stale.settle_signal(session)["cards"] == 1 and card.retired_by == "signal"

        # arXiv learns where it was taken: the paper passes, and nothing is asked from anyone
        paper.extra = {**paper.extra, "comment": "Accepted at ICSE 2027."}
        session.flush()
        assert signal.rejudge(session, BARS) == 1
        assert paper.extra["signal"]["venue"] == "ICSE" and paper.extra["signal"]["why"] == "发在 ICSE"
        assert stale.settle_signal(session) == {"cards": 0, "cases": 0, "back": 1}
        assert card.status == "active" and card.retired_by == ""
        session.commit()


def test_the_tree_holds_nothing_older_than_half_a_year(settings, web):
    services = _live(settings, web, ScriptedLLM([]))
    with services.db.session() as session:
        seed(session)
        session.commit()
        memory = taxonomy.by_key(session, "build.context.memory")
        ago = lambda days: utcnow() - timedelta(days=days)  # noqa: E731
        kept_up, sleeping = _repo(session, 900), _repo(session, 900)
        kept_up.published_at, kept_up.event_at = ago(200), ago(3)  # made long ago, pushed to this week
        sleeping.published_at, sleeping.event_at = ago(200), ago(190)
        old = _article(session, "An old post", url="https://acme.example.com/old-post")
        old.published_at = ago(200)
        new = _article(session, "A new post", url="https://acme.example.com/new-post")
        signal.check(services, session, [kept_up, sleeping], BARS)
        assert signal.passes(sleeping) and not signal.supports(sleeping)
        names = ("A repo kept up", "A repo asleep", "Only the old post", "Old and new")
        up, asleep, only_old, both = (_card(session, memory, name) for name in names)
        for node, items in ((up, [kept_up]), (asleep, [sleeping]), (only_old, [old]), (both, [old, new])):
            for item in items:
                extract.link(session, kb_node_items, node_id=node.id, item_id=item.id)
        case = KbCase(team="Acme", title="An old case", item_id=old.id, focus="build", status="active")
        session.add(case)
        session.commit()

        assert stale.settle_signal(session) == {"cards": 2, "cases": 1, "back": 0}
        assert (asleep.retired_by, only_old.retired_by) == ("stale", "stale")
        assert [node.status for node in (up, both)] == ["active", "active"]
        assert case.status == "rejected" and case.review == stale.STALE_REVIEW
        assert tree.tree(session)["counts"]["retired"] == {"stale": 2}

        # a newer article joins the old one: the card and the case come back; the old one alone is never taken
        extract.link(session, kb_node_items, node_id=only_old.id, item_id=new.id)
        old.analysis_status, old.focus, old.first_hand = "done", "build", True
        session.commit()
        assert not extract.extractable(old) and extract.extractable(new)
        assert stale.settle_signal(session)["back"] == 1 and only_old.status == "active"
        # the reader says the case stays
        reader.patch_case(session, case, status="active")
        stale.settle_signal(session)
        assert case.status == "active" and case.review == stale.READER_KEPT
        session.commit()


# -- the tree seen from an item, or by a query ------------------------------------------------
_PRACTICE = {
    "title": "Acme 用评审模型给客服 agent 打分",
    "category": "eval.case.chat",
    "results": ["一致率 0.81"],
    "used": ["LLM-as-judge", "Pass@k"],
}


def _judging(session):
    """Two articles that both gave a point to one card; the first also reports a practice case."""
    first = _article(session, url="https://acme.example.com/judging")
    extract.apply_extraction(session, first, {"concepts": [_concept("LLM-as-judge")], "practice": _PRACTICE})
    second = _article(session, "Another take on judging", url="https://acme.example.com/judging-2")
    extract.apply_extraction(
        session,
        second,
        {"concepts": [_concept("LLM-as-judge", points=(("原理", "多个评审取多数更稳。"),))], "practice": None},
    )
    return first, second


def test_an_items_page_shows_what_the_tree_holds_from_it(client):
    session = client.app.state.services.db.session()
    seed(session)
    session.commit()
    made = client.post(  # a card the reader made, empty until an article fills it
        "/api/kb/nodes",
        json={
            "parent_id": taxonomy.by_key(session, "eval.method.offline.grading").id,
            "kind": "card",
            "card_kind": "method",
            "name": "Pass@k",
        },
    ).json()
    first, second = _judging(session)
    session.commit()

    page = client.get(f"/api/items/{first.id}").json()["knowledge"]
    judging = next(card for card in page["cards"] if card["name"] == "LLM-as-judge")
    assert judging["path"] == ["测评", "方法", "离线测评", "判分方式"]
    assert judging["card_kind_label"] == "方法卡" and judging["source"] == "hand" and judging["id"]
    # what this article gave, then all the card says
    assert [(point["text"], point["facet_label"], point["state_label"]) for point in judging["points"]] == [
        ("让评审比较两份输出。", "原理", "单一来源")
    ]
    assert judging["point_count"] == 2
    # the case used it, so it is listed although the article gave it nothing
    used = next(card for card in page["cards"] if card["name"] == "Pass@k")
    assert used["id"] == made["id"] and used["points"] == [] and used["point_count"] == 0
    assert page["case"]["title"] == _PRACTICE["title"] and page["case"]["team"] == "Acme Team"
    assert page["case"]["points"] == 1 and page["case"]["item"]["id"] == first.id
    other = client.get(f"/api/items/{second.id}").json()["knowledge"]
    assert [(card["name"], [point["text"] for point in card["points"]]) for card in other["cards"]] == [
        ("LLM-as-judge", ["多个评审取多数更稳。"])
    ]
    assert other["case"] is None

    # what is off the tree is not shown: a card the reader took off, a case turned down
    reader.archive_node(session, nodes.find_card(session, "LLM-as-judge"))
    case = session.execute(select(KbCase)).scalars().one()
    reader.patch_case(session, case, status="rejected")
    session.commit()
    page = client.get(f"/api/items/{first.id}").json()["knowledge"]
    assert [card["name"] for card in page["cards"]] == ["Pass@k"] and page["case"] is None
    stranger = _article(session, "Nothing to keep", url="https://acme.example.com/nothing")
    session.commit()
    assert client.get(f"/api/items/{stranger.id}").json()["knowledge"] == {"cards": [], "case": None}


def test_points_are_found_by_what_they_say_and_by_their_card(services):
    with services.db.session() as session:
        seed(session)
        session.commit()
        first, second = _judging(session)
        third = _article(session, "Scoring by rubric", url="https://acme.example.com/rubric")
        extract.apply_extraction(
            session,
            third,
            {
                "concepts": [_concept("Rubric scoring", points=(("步骤", "先写下每一条评分标准，再逐条打分。"),))],
                "practice": None,
            },
        )
        session.commit()

        # a Chinese run is matched piece by piece, and the point holding more of the query comes first
        found = tree.search_points(session, "评审 输出", 8)
        assert [row["text"] for row in found] == ["让评审比较两份输出。", "多个评审取多数更稳。"]
        assert {row["item_id"] for row in found} == {first.id, second.id}
        # one Chinese run without spaces: matched piece by piece
        assert {row["text"] for row in tree.search_points(session, "评审打分", 8)} == {
            "让评审比较两份输出。",
            "多个评审取多数更稳。",
            "先写下每一条评分标准，再逐条打分。",
        }
        assert found[0] == {
            "id": found[0]["id"],
            "text": "让评审比较两份输出。",
            "facet": "原理",
            "state": "single",
            "state_label": "单一来源",
            "quote": "原文",
            "item_id": first.id,
            "kind": "card",
            "card": {
                "id": nodes.find_card(session, "LLM-as-judge").id,
                "name": "LLM-as-judge",
                "path": ["测评", "方法", "离线测评", "判分方式"],
            },
        }
        # by the card it belongs to: the point does not say it, the card's name does
        by_name = tree.search_points(session, "judge", 8)
        assert [(row["text"], row["card"]["name"]) for row in by_name] == [
            ("多个评审取多数更稳。", "LLM-as-judge"),
            ("让评审比较两份输出。", "LLM-as-judge"),
        ]
        # a practice case's point, with where the case hangs
        (case,) = tree.search_points(session, "一致率", 8)
        assert case["kind"] == "case" and case["facet"] == "结果与数字"
        assert case["case"] == {
            "id": case["case"]["id"],
            "name": _PRACTICE["title"],
            "team": "Acme Team",
            "path": ["测评", "具体案例", "对话 agent"],
        }
        assert len(tree.search_points(session, "评审 输出", 1)) == 1
        assert tree.search_points(session, "   ", 8) == [] and tree.search_points(session, "评审", 0) == []

        # what is off the tree is not an answer
        reader.archive_node(session, nodes.find_card(session, "LLM-as-judge"))
        reader.patch_case(session, session.execute(select(KbCase)).scalars().one(), status="rejected")
        session.commit()
        assert tree.search_points(session, "judge", 8) == [] and tree.search_points(session, "一致率", 8) == []
        assert [row["text"] for row in tree.search_points(session, "打分", 8)] == ["先写下每一条评分标准，再逐条打分。"]


def test_the_knowledge_base_tool_answers_with_the_trees_points_first(services):
    with services.db.session() as session:
        seed(session)
        session.commit()
        article = _article(session)
        extract.apply_extraction(
            session,
            article,
            {
                "concepts": [_concept("LLM-as-judge", points=(("步骤", "先定评测维度，再让评审逐条打分。"),))],
                "practice": None,
            },
        )
        session.commit()
        events: list[tuple] = []
        ctx = ToolContext(
            services=services,
            session=session,
            run_id="",
            emit=lambda *event: events.append(event),
            registry=SourceRegistry(),
        )
        tools = {tool.name: tool.handler for tool in build_tools(ctx, ["search_knowledge_base", "get_item"])}

        # by the card's name and by the item's own words: both answer to "judge"
        found = tools["search_knowledge_base"](query="judge", max_results=4)
        assert list(found) == ["query", "points", "results"]
        assert found["points"] == [
            {
                "cite": 1,
                "item_id": article.id,
                "text": "先定评测维度，再让评审逐条打分。",
                "facet": "步骤",
                "state": "单一来源",
                "where": "测评 › 方法 › 离线测评 › 判分方式 › LLM-as-judge",
                "quote": "原文",
            }
        ]
        assert ctx.registry.get(1).item_id == article.id and ctx.registry.get(1).read_depth == "kb"
        assert [row["item_id"] for row in found["results"]] == [article.id]  # the same article, once more as an item
        assert events == [("kb", "检索知识库「judge」", {"query": "judge", "points": 1, "found": 1})]
        # by what the point says, which the item search cannot see: the analysis is stored with its Chinese escaped
        only_points = tools["search_knowledge_base"](query="评测维度", max_results=4)
        assert [point["text"] for point in only_points["points"]] == ["先定评测维度，再让评审逐条打分。"]
        assert only_points["results"] == []
        # the item a point comes from can be read like any other
        assert tools["get_item"](item_id=only_points["points"][0]["item_id"])["cite"] == 1
        assert tools["search_knowledge_base"](query="arctic wolves", max_results=4)["points"] == []

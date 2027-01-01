from __future__ import annotations

import json

from app.base.search.base import SearchHit
from app.base.utils import utcnow
from app.collect.analysis import AnalysisOutcome, analyze_items, apply_topics, coerce_level, normalize_entry
from app.collect.ingest import ingest_hits
from app.models import ItemAnalysis, ItemRelation, Topic
from app.pipeline import demo


def test_coerce_level_accepts_only_sane_values():
    assert coerce_level(4) == 4 and coerce_level("3") == 3 and coerce_level({"level": "5/5"}) == 5
    for value in (None, 0, -1, "null", "未知", "", True, "no digit"):
        assert coerce_level(value) is None, value
    assert coerce_level(12) == 5


def test_normalize_entry_tolerates_shapes():
    entry = normalize_entry(
        {
            "id": "x",
            "summary": "  A  summary. ",
            "kind": "Paper",
            "source_nature": "official",
            "key_points": "one single point",
            "evidence": {"facts": ["f1", {"note": "f2"}], "opinions": "o1"},
            "popularity": {"level": "4"},
            "technical": {"level": 0, "rationale": "r"},
            "relevance": {"level": 3},
            "ai_analysis": "analysis",
            "flags": ["snippet_only", "made_up_flag"],
            "follow_ups": ["q"],
            "topics": ["Agent 架构", {"name": "New Thing", "new": True, "reason": "why"}],
            "relations": [{"item_id": "other", "reason": "compares"}, {"reason": "no id"}],
            "confidence": "HIGH",
        }
    )
    assert entry["summary"] == "A summary." and entry["kind"] == "paper" and entry["source_nature"] == "official"
    assert entry["key_points"] == ["one single point"] and entry["evidence"] == {
        "facts": ["f1", "{'note': 'f2'}"],
        "opinions": ["o1"],
        "community": [],
    }
    assert (
        entry["popularity"]["level"] == 4 and entry["technical"]["level"] is None and entry["relevance"]["level"] == 3
    )
    assert entry["flags"] == ["snippet_only"] and entry["confidence"] == "high"
    assert entry["topics"][1]["new"] is True and entry["relations"] == [{"item_id": "other", "reason": "compares"}]


def _items(session, count=2, start=0):
    from datetime import timedelta

    hits = [
        SearchHit(
            title=f"Agent memory paper {i}",
            url=f"https://arxiv.org/abs/2401.{100 + start + i:05d}",
            snippet="agent memory architecture",
            source_name="arXiv",
            source_type="paper",
            published_at=utcnow() - timedelta(days=i),
        )
        for i in range(count)
    ]
    return ingest_hits(session, hits).items


def test_analysis_output_shape_follows_the_contract(services):
    with services.db.session() as session:
        from app.pipeline.seed import seed

        seed(session)
        items = _items(session)
        raw = demo.analyze_item(items[0])
        assert set(raw) == set(normalize_entry(raw))
        assert raw["topics"] and raw["topics"][0]["name"] == "记忆与上下文工程" and raw["technical"]["level"] is None


def test_demo_analysis_is_labelled_and_keeps_levels_unassessed(services):
    with services.db.session() as session:
        from app.pipeline.seed import seed

        seed(session)
        items = _items(session, 3)
        outcome = analyze_items(services, session, items)
        assert outcome.done == [item.id for item in items] and outcome.new_topics == []
        item = items[0]
        assert item.analysis_status == "done" and item.analyzer == "demo"
        assert item.tech_level is None and item.pop_level is None and item.kind == "paper"
        assert item.analysis.data["ai_analysis"].startswith("演示模式")
        assert [topic.name for topic in item.topics] == ["记忆与上下文工程"]


def test_apply_topics_creates_new_topics_only_when_asked_and_within_budget(services):
    with services.db.session() as session:
        from app.pipeline.seed import seed

        seed(session)
        item = _items(session, 1)[0]
        outcome = AnalysisOutcome()
        budget = {"left": 2}
        apply_topics(
            session,
            item,
            [
                {"name": "Agent Memory", "new": False, "reason": ""},  # alias of an existing topic
                {"name": "Optical Computing", "new": True, "reason": "new direction"},
                {"name": "Quantum Error Correction", "new": True, "reason": "another"},
                {"name": "Third New Thing", "new": True, "reason": "over budget"},
                {"name": "Unlabelled New", "new": False, "reason": "not marked new"},
            ],
            budget,
            outcome,
        )
        assert outcome.new_topics == ["Optical Computing", "Quantum Error Correction"] and budget["left"] == 0
        assert sorted(topic.name for topic in item.topics) == [
            "Optical Computing",
            "Quantum Error Correction",
            "记忆与上下文工程",
        ]
        assert all(session.get(Topic, topic.id).status == "proposed" for topic in item.topics[1:])
        assert session.get(Topic, item.topics[1].id).origin == "ai"

        # a later analysis reuses the proposed topic instead of creating a duplicate
        other = _items(session, 1, start=7)[0]
        apply_topics(
            session, other, [{"name": "Optical Computing", "new": True, "reason": "again"}], {"left": 2}, outcome
        )
        assert [topic.name for topic in other.topics] == ["Optical Computing"]
        assert outcome.new_topics == ["Optical Computing", "Quantum Error Correction"]


def _intake_step(messages):
    """The intake judgement (collect/judge.py) comes before the analysis: every item is about 搭建, first-hand."""
    from app.base.llm.base import LLMResponse

    prompt = messages[-1]["content"]
    payload = json.loads(prompt.split("判断以下材料：\n", 1)[1])
    answer = {"items": [{"id": row["id"], "focus": "build", "first_hand": True} for row in payload]}
    return LLMResponse(content=json.dumps(answer, ensure_ascii=False))


def _analysis_step(messages):
    from tests.fixtures import ScriptedLLM

    prompt = messages[-1]["content"]
    if "待分析信息：\n" not in prompt:  # an extraction prompt took this step's turn: it gets nothing to keep
        return ScriptedLLM._nothing_to_keep(messages)
    payload = json.loads(prompt.split("待分析信息：\n", 1)[1])
    ids = [row["id"] for row in payload]
    from app.base.llm.base import LLMResponse

    entries = [
        {
            "id": item_id,
            "title_zh": "智能体记忆",
            "summary": "提出一种情景记忆架构。",
            "kind": "paper",
            "source_nature": "research",
            "key_points": ["情景记忆", "压缩后检索"],
            "evidence": {"facts": ["论文提出了记忆架构"], "opinions": [], "community": []},
            "popularity": {"level": 2, "evidence": "暂无讨论"},
            "technical": {"level": 5, "rationale": "新方法"},
            "relevance": {"level": 5, "reason": "核心方向"},
            "ai_analysis": "值得深入阅读。",
            "flags": ["snippet_only"],
            "follow_ups": ["如何评测？"],
            "topics": [{"name": "Agent Memory", "new": False, "reason": "记忆"}],
            "relations": [{"item_id": ids[-1] if len(ids) > 1 else "", "reason": "后续工作"}],
            "confidence": "high",
        }
        for item_id in ids
    ]
    return LLMResponse(content=json.dumps({"items": entries}, ensure_ascii=False), usage={"total_tokens": 500})


def test_model_analysis_is_persisted_with_levels_topics_and_relations(services):
    from tests.fixtures import ScriptedLLM

    class ServicesWithModel:
        def __init__(self, base, model):
            self.__dict__.update(base.__dict__)
            self.llm = self.analysis_llm = model
            self.is_demo = False

    model = ScriptedLLM([_analysis_step])
    fake = ServicesWithModel(services, model)
    with services.db.session() as session:
        from app.pipeline.seed import seed

        seed(session)
        items = _items(session, 2)
        outcome = analyze_items(fake, session, items)
        assert outcome.done == [item.id for item in items] and outcome.failed == []
        assert model.calls[0]["json_mode"] is True and "现有分类" in model.calls[0]["messages"][-1]["content"]
        first = items[0]
        assert first.analysis_status == "done" and first.analyzer == "llm:scripted-model"
        assert (first.tech_level, first.pop_level, first.relevance_level) == (5, 2, 5)
        assert first.analysis.data["summary"] == "提出一种情景记忆架构。"
        assert [topic.name for topic in first.topics] == ["记忆与上下文工程"]
        assert session.get(ItemAnalysis, items[1].id) is not None
        assert [row.reason for row in session.query(ItemRelation).all()] == ["后续工作"]
        # hidden-gem: high technical significance, low popularity
        from app.services.knowledge import hidden_gems

        assert [item.id for item in hidden_gems(session, 5)] == [first.id, items[1].id]
        assert first.attention_score > 0


class _WithModel:
    """The demo services with a scripted model in place of the rules."""

    def __init__(self, base, model):
        self.__dict__.update(base.__dict__)
        self.llm = self.analysis_llm = model
        self.is_demo = False


def test_an_item_analysed_by_another_run_meanwhile_is_left_to_that_run(services):
    from app.models import Item
    from tests.fixtures import ScriptedLLM

    def step(messages):
        ids = [row["id"] for row in json.loads(messages[-1]["content"].split("待分析信息：\n", 1)[1])]
        # A second run, started at the same time, analyses the first item while the model works on this batch.
        with services.db.SessionLocal() as rival:
            assert analyze_items(services, rival, [rival.get(Item, ids[0])]).done == [ids[0]]
            rival.commit()
        return _analysis_step(messages)

    with services.db.session() as session:
        from app.pipeline.seed import seed

        seed(session)
        items = _items(session, 2)  # read before the other run wrote; this session keeps what it read
        outcome = analyze_items(_WithModel(services, ScriptedLLM([step])), session, items)
        assert outcome.done == [items[1].id] and outcome.failed == []
        assert items[0].analyzer == "demo" and items[1].analyzer == "llm:scripted-model"


def test_a_write_that_collides_with_another_run_leaves_that_runs_analysis(services, monkeypatch):
    from app.collect import analysis
    from app.models import Item
    from tests.fixtures import ScriptedLLM

    write = analysis._write

    def racing_write(item, data, *, analyzer, model):
        # The other run commits its analysis of this item after this run read the row and before it wrote.
        write(item, data, analyzer=analyzer, model=model)
        with services.db.SessionLocal() as rival:
            write(rival.get(Item, item.id), data, analyzer="llm:other-run", model="m")
            rival.commit()

    monkeypatch.setattr(analysis, "_write", racing_write)
    with services.db.session() as session:
        from app.pipeline.seed import seed

        seed(session)
        items = _items(session, 2)
        outcome = analyze_items(_WithModel(services, ScriptedLLM([_analysis_step])), session, items)
        assert outcome.done == [] and outcome.failed == []
        assert [session.get(ItemAnalysis, item.id).analyzer for item in items] == ["llm:other-run"] * 2


def test_the_database_is_not_held_while_the_model_works(services):
    from sqlalchemy import text

    from app.base.events import log_activity, recent_activity
    from app.base.utils import new_id
    from app.models import ActivityLog
    from tests.fixtures import ScriptedLLM

    def step(messages):
        # A request from the page, or another run, writes while the model is thinking. It must not wait for this one.
        with services.db.SessionLocal() as page:
            page.execute(text("PRAGMA busy_timeout=200"))
            page.add(ActivityLog(id=new_id(), kind="test", message="written during analysis", data={}))
            page.commit()
        return _analysis_step(messages)

    with services.db.session() as session:
        from app.pipeline.seed import seed

        seed(session)
        items = _items(session, 2)
        log_activity(session, "radar", "written by this run before it asked the model")  # flushed, not committed
        outcome = analyze_items(_WithModel(services, ScriptedLLM([step])), session, items)
        assert outcome.done == [item.id for item in items]
    with services.db.session() as check:
        assert recent_activity(check, 2)[0].message == "written during analysis"


def test_analysis_failure_is_recorded_not_hidden(services):
    from tests.fixtures import ScriptedLLM

    class Failing(ScriptedLLM):
        def chat(self, messages, **kwargs):
            from app.base.llm.base import LLMError

            raise LLMError("API Key 无效或未授权（401）")

    class ServicesWithModel:
        def __init__(self, base, model):
            self.__dict__.update(base.__dict__)
            self.llm = self.analysis_llm = model
            self.is_demo = False

    events = []
    with services.db.session() as session:
        from app.pipeline.seed import seed

        seed(session)
        items = _items(session, 1)
        outcome = analyze_items(
            ServicesWithModel(services, Failing([])),
            session,
            items,
            emit=lambda kind, message, data=None: events.append((kind, message)),
        )
        assert outcome.failed == [items[0].id] and items[0].analysis_status == "failed"
        assert events[-1][0] == "warn" and "API Key 无效" in events[-1][1]


def test_analysis_batches_are_requested_together_and_a_failure_stays_with_its_batch(services):
    """Batches are requested at the same time. One that fails is marked failed and the others are still written."""
    import threading

    from app.base.llm.base import LLMError
    from tests.fixtures import ScriptedLLM

    class Gate(ScriptedLLM):
        """Answers only once every batch is in flight, so the test passes only when the requests overlap."""

        def __init__(self, parties):
            super().__init__([])
            self.gate = threading.Barrier(parties, timeout=5)

        def chat(self, messages, **kwargs):
            self.gate.wait()
            if "failing" in messages[-1]["content"].split("待分析信息：\n", 1)[1]:
                raise LLMError("模型服务响应超时")
            return _analysis_step(messages)

    class ServicesWithModel:
        def __init__(self, base, model):
            self.__dict__.update(base.__dict__)
            self.llm = self.analysis_llm = model
            self.is_demo = False
            self.settings = base.settings.model_copy(update={"analysis_batch_size": 2, "analysis_workers": 3})

    with services.db.session() as session:
        from app.pipeline.seed import seed

        seed(session)
        items = _items(session, 6)
        items[2].title = "a failing one"
        session.flush()
        outcome = analyze_items(ServicesWithModel(services, Gate(3)), session, items)
        assert outcome.failed == [items[2].id, items[3].id]
        assert outcome.done == [item.id for item in items if item.analysis_status == "done"]
        assert [item.analysis_status for item in items] == ["done", "done", "failed", "failed", "done", "done"]


def test_translate_query_uses_vetted_hints_per_source_kind():
    hints = {"papers": ["agent memory"], "code": ["agent memory", "memory agent"]}
    assert demo.translate_query("x", hints, "code") == ["agent memory", "memory agent"]
    assert demo.translate_query("x", hints, "community", "agent") == ["AI agent"]  # a kind without its own hint
    assert demo.translate_query("x", ["agent memory", "context"]) == ["agent memory", "context"]


def test_translate_query_keeps_the_topic_and_drops_news_words():
    # "论文", "开源项目", "重要" name the kind of thing wanted, not its topic; as queries they match anything.
    assert demo.translate_query("最近大模型的泛 Coding 能力有什么进展？", None, "papers") == [
        "coding LLM",
        "large language model",
    ]
    assert demo.translate_query("最近有哪些重要的 AI 论文和开源项目？", None, "code") == ["AI"]
    assert demo.translate_query("Agent Memory 有哪些新方法？", None, "community", "agent") == [
        "agent memory",
        "AI agent",
    ]
    assert demo.translate_query("本周有什么重要进展？", None, "models") == ["LLM"]


def test_scope_of_questions():
    assert demo.scope_of("Agent Memory 有哪些新方法？") == "agent"
    assert demo.scope_of("多智能体协作的收益") == "agent"
    assert demo.scope_of("最近哪些大模型比较火？") == "industry"


def test_prompt_examples_are_well_formed():
    from app.collect import prompts

    json.loads(prompts.ANALYSIS_SCHEMA)  # the schema example must itself be valid JSON
    assert '{"digest": "…",' in prompts.RADAR_SYSTEM and "{{" not in prompts.RADAR_SYSTEM


def test_demo_output_orders_by_attention_and_read_depth():
    from app.pipeline.demo import radar_digest, radar_highlights

    sources = [
        {
            "n": 1,
            "item_id": "old-hot",
            "title": "Hot repo",
            "source_type": "repo",
            "source_name": "GitHub",
            "published_at": "2026-12-07T00:00:00Z",
            "signals": {"stars": 6564},
        },
        {
            "n": 2,
            "item_id": "new-cold",
            "title": "New repo",
            "source_type": "repo",
            "source_name": "GitHub",
            "published_at": "2026-12-11T00:00:00Z",
            "signals": {"stars": 12},
        },
        {
            "n": 3,
            "item_id": "read",
            "title": "Read post",
            "source_type": "blog",
            "source_name": "OpenAI News",
            "published_at": "2026-12-10T00:00:00Z",
            "read_depth": "fulltext",
            "signals": {},
        },
        {
            "n": 4,
            "item_id": "top",
            "title": "Top story",
            "source_type": "web",
            "source_name": "example.com",
            "published_at": "2026-12-08T00:00:00Z",
            "signals": {"points": 1162},
        },
    ]
    digest = radar_digest(sources, [])
    repos = digest[digest.index("### 开源项目") : digest.index("### 网页")]
    assert repos.index("Hot repo") < repos.index("New repo") and "★ 6564" in repos
    assert "检索到 4 条不重复的资料：官方发布 1 条、开源项目 2 条、网页 1 条。" in digest
    assert "★ 6564，在 2 条开源项目里最高。" in digest and "1162 分，在 1 条网页里最高。" in digest
    assert [row["item_id"] for row in radar_highlights(sources)] == ["read", "old-hot", "top", "new-cold"]


def test_demo_brief_counts_what_was_found_and_quotes_each_source():
    from app.pipeline.demo import radar_digest

    opening = "The lab released a memory framework that keeps a record of every tool call an agent makes."
    sources = [
        {
            "n": 1,
            "item_id": "post",
            "title": "Long post title about memory",
            "source_type": "blog",
            "source_name": "lab.org",
            "published_at": "2026-12-10T00:00:00Z",
            "read_depth": "fulltext",
            "snippet": f"Long post title about memory. {opening} {'Later words fill the whole page here. ' * 12}",
        },
        {
            "n": 2,
            "item_id": "talk",
            "title": "Agent [12] memory_v2 *framework*",
            "source_type": "community",
            "source_name": "Hacker News",
            "published_at": "2026-12-11T00:00:00Z",
            "signals": {"points": 90, "num_comments": 4},
            "snippet": "HN 讨论：90 分，4 条评论。A comment of some length follows here.",
        },
        {
            "n": 3,
            "item_id": "card",
            "title": "Model card",
            "source_type": "model",
            "source_name": "Hugging Face",
            "published_at": None,
            "snippet": "Hugging Face 模型 · text-generation · ❤ 9",
        },
        {
            "n": 4,
            "item_id": "teaser",
            "title": "Short teaser",
            "source_type": "news",
            "source_name": "example.net",
            "published_at": "2026-12-12T00:00:00Z",
            "snippet": "“AI时代的奈飞正在冉冉升起”",
        },
        {
            "n": 5,
            "item_id": "link",
            "title": "Only a link",
            "source_type": "web",
            "source_name": "example.org",
            "published_at": "2026-12-12T00:00:00Z",
            "snippet": "HN 讨论：500 分，40 条评论。https://example.org/doc/2001-12-02-reginald-gibbon.html",
        },
    ]
    digest = radar_digest(sources, ["网页搜索"])

    assert "检索到 5 条不重复的资料：官方发布 1 条、模型 1 条、社区讨论 1 条、网页 2 条。" in digest
    assert "发布时间从 12 月 10 日到 12 月 12 日。" in digest
    assert "程序读了其中 1 条的全文，其余 4 条只有搜索摘要。" in digest
    assert "90 分，在 1 条社区讨论里最高。" in digest and "★" not in digest
    assert "未能覆盖的来源：网页搜索" in digest

    # the opening words follow the title, without the title itself, and stop at the end of a sentence
    def entry(start: str, after: str = "") -> list[str]:
        return digest[digest.index(start, digest.index(after) if after else 0) :].split("\n\n")[0].splitlines()

    assert entry("- **Long post title about memory**") == [
        "- **Long post title about memory** [1]  ",
        "  lab.org · 12 月 10 日 · 已读全文  ",
        f"  {opening}",
    ]
    # the label of a discussion is gone, and characters that would format the title are escaped
    assert entry("- **Agent ", after="### 社区讨论") == [
        "- **Agent \\[12\\] memory\\_v2 \\*framework\\*** [2]  ",
        "  Hacker News · 12 月 11 日 · 仅有摘要 · 90 分  ",
        "  A comment of some length follows here.",
    ]
    assert "[12]" not in digest
    # a line of counts and a description shorter than a sentence are not quoted
    assert "Hugging Face · 仅有摘要\n" in digest and "example.net · 12 月 12 日 · 仅有摘要\n" in digest
    # neither is an address
    assert "example.org · 12 月 12 日 · 仅有摘要\n\n" in digest and "example.org/doc" not in digest


def test_demo_reading_order_keeps_search_rank_and_prefers_newest_feeds():
    from app.pipeline.demo import reading_order

    def row(n, kind, published):
        return {"n": n, "source_type": kind, "published_at": published}

    rows = [
        row(1, "paper", "2026-12-10"),
        row(2, "paper", "2026-12-12"),  # ranked second by the search although newer
        row(3, "blog", "2026-12-08"),
        row(4, "repo", "2026-12-14"),
        row(5, "blog", "2026-12-11"),
    ]
    news = reading_order(rows, "industry")
    assert [item["n"] for item in news] == [5, 3, 1, 2]  # newest blog first, then papers in search order
    assert [item["n"] for item in reading_order(rows, "agent")] == [1, 2, 4, 5]
    assert len(reading_order(rows, "agent", limit=2)) == 2

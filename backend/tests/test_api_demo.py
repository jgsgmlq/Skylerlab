"""API behaviour in demo mode (no model key). External services are simulated; every step of the
chain still runs for real: search → store → analyse → report → knowledge base."""

from __future__ import annotations

from datetime import timedelta
from pathlib import Path

from sqlalchemy import select

from app.base.search.base import SearchHit
from app.base.utils import utcnow
from app.collect.ingest import ingest_hits
from app.container import Services
from app.main import create_app
from app.models import Item
from tests.conftest import start_scan, wait_run


def test_system_status_is_honest_about_what_is_configured(client):
    status = client.get("/api/system/status").json()
    assert status["demo_mode"] is True and status["llm"]["mode"] == "demo"
    providers = {row["name"]: row for row in status["search"]}
    assert providers["arxiv"]["configured"] and providers["github"]["configured"]
    assert not providers["tavily"]["configured"] and not providers["zhipu_search"]["configured"]
    assert status["groups"]["web"] == [] and status["groups"]["papers"] == ["arxiv", "huggingface"]
    assert status["counts"]["items"] == 0
    assert client.get("/api/system/models").json() == {"models": []}
    assert client.get("/api/system/activity").json()["activity"][0]["kind"] == "system"


def test_waiting_for_analysis_counts_only_what_is_worth_a_model_call(client, services):
    with services.db.session() as session:
        from app.pipeline.seed import seed

        seed(session)
        hits = [
            SearchHit(
                title="Fresh paper",
                url="https://arxiv.org/abs/2501.00001",
                snippet="agent memory architecture",
                source_name="arXiv",
                source_type="paper",
                published_at=utcnow() - timedelta(days=3),
            ),
            SearchHit(
                title="New model",
                url="https://huggingface.co/example/new-model",
                snippet="agent memory model",
                source_name="Hugging Face",
                source_type="model",
                published_at=utcnow() - timedelta(days=2),
            ),
            SearchHit(
                title="Old repository",
                url="https://github.com/example/old-memory",
                snippet="agent memory",
                source_name="GitHub",
                source_type="repo",
                published_at=utcnow() - timedelta(days=45),
            ),
            SearchHit(
                title="Commentary on a paper",
                url="https://blog.example.com/commentary",
                snippet="agent memory",
                source_name="A blog",
                source_type="web",
                published_at=utcnow() - timedelta(days=1),
            ),
        ]
        items = {item.title: item for item in ingest_hits(session, hits).items}
        items["New model"].analysis_status = "failed"
        session.commit()

    assert client.get("/api/system/status").json()["counts"]["pending_analysis"] == 2
    assert client.post("/api/items/analyze-pending", json={"limit": 10}).json()["analyzed"] == 2
    with services.db.session() as session:
        statuses = {item.title: item.analysis_status for item in session.execute(select(Item)).scalars()}
    assert statuses == {
        "Fresh paper": "done",
        "New model": "done",
        "Old repository": "pending",
        "Commentary on a paper": "pending",
    }
    assert client.get("/api/system/status").json()["counts"]["pending_analysis"] == 0


def test_taxonomy_is_seeded_and_editable(client):
    tree = client.get("/api/topics").json()
    assert [root["name"] for root in tree["tree"]] == ["AI 行业技术雷达", "Agent 深度研究"]
    agent = tree["tree"][1]
    assert len(agent["children"]) == 12 and {child["name"] for child in agent["children"]} >= {
        "Agent 架构",
        "自进化 Agent",
    }
    memory = next(child for child in agent["children"] if child["name"] == "记忆与上下文工程")

    created = client.post(
        "/api/topics",
        json={"name": "世界模型", "name_en": "World Models", "parent_id": agent["id"], "aliases": ["world model"]},
    )
    assert created.status_code == 201 and created.json()["status"] == "active" and created.json()["origin"] == "user"
    assert client.post("/api/topics", json={"name": "世界模型"}).status_code == 400
    patched = client.patch(
        f"/api/topics/{created.json()['id']}", json={"description": "预测下一状态", "aliases": ["wm"]}
    ).json()
    assert patched["description"] == "预测下一状态" and patched["aliases"] == ["wm"]

    assert client.post(f"/api/topics/{created.json()['id']}/merge", json={"into_id": memory["id"]}).status_code == 204
    tree = client.get("/api/topics").json()
    assert all(child["name"] != "世界模型" for child in tree["tree"][1]["children"])
    assert client.post("/api/topics/nope/merge", json={"into_id": memory["id"]}).status_code == 404


def test_radar_scan_runs_the_whole_chain_in_demo_mode(client, web):
    presets = client.get("/api/radar/presets").json()["presets"]
    assert {p["scope"] for p in presets} == {"industry", "agent"}

    run = start_scan(client, scope="agent", question="Agent Memory 有哪些新方法？", time_range="week", depth="quick")
    assert run["status"] == "queued"
    run_id = run["id"]
    assert wait_run(client, run_id)["status"] == "completed"

    detail = client.get(f"/api/runs/{run_id}").json()
    assert detail["result"]["mode"] == "demo" and "演示模式" in detail["result"]["digest"]
    assert "### 论文" in detail["result"]["digest"] and "[1]" in detail["result"]["digest"]
    assert "已读全文" in detail["result"]["digest"] and "仅有摘要" in detail["result"]["digest"]
    assert "条不重复的资料" in detail["result"]["digest"]  # the brief opens with what was found
    assert detail["result"]["unknown_citations"] == []  # and every number in it belongs to a collected source
    # rule analysis is free, so everything about 搭建 or 测评 is analysed; the model release is background
    assert detail["stats"]["items"] == 7 and detail["stats"]["analyzed"] == 6
    assert detail["stats"]["searches"] == 9 and detail["stats"]["reads"] == 4 and detail["stats"]["fulltext_reads"] == 2
    kinds = [event["kind"] for event in detail["events"]]
    assert (
        kinds[0] == "status" and "search" in kinds and "read" in kinds and "analysis" in kinds and kinds[-1] == "done"
    )
    assert detail["events"][1]["message"] == "官方博客巡检：时间范围内的全部文章"
    assert len(detail["result"]["highlights"]) == 7
    queries = {
        (event["data"]["kind"], event["data"]["query"]) for event in detail["events"] if event["kind"] == "search"
    }
    assert ("papers", "agent memory") in queries and ("code", "agent memory") in queries  # free text keeps its topic
    github_queries = [
        request.url.params["q"] for request in web.sent("api.github.com") if request.url.path == "/search/repositories"
    ]
    assert github_queries and all("agent" in query for query in github_queries)

    items = {item["url"]: item for item in client.get("/api/items", params={"page_size": 50}).json()["items"]}
    assert set(items) == {
        "https://arxiv.org/abs/2401.00001",
        "https://arxiv.org/abs/2401.00002",
        "https://github.com/acme/agent-memory",
        "https://huggingface.co/acme/agent-mem",
        "https://blog.example.com/agent-memory",
        "https://news.ycombinator.com/item?id=43",
        "https://blog.example.com/introducing-example-3",
    }
    paper = items["https://arxiv.org/abs/2401.00001"]
    assert (
        paper["mention_count"] == 1 and paper["is_demo"] is False
    )  # two arXiv queries are one source: no corroboration
    assert paper["content_status"] == "snippet" and paper["analysis_status"] == "done" and paper["analyzer"] == "demo"
    assert "记忆与上下文工程" in [topic["name"] for topic in paper["topics"]]
    assert paper["analysis"]["flags"] == ["snippet_only"] and paper["tech_level"] is None
    repo = items["https://github.com/acme/agent-memory"]
    assert repo["content_status"] == "fulltext" and repo["signals"]["stars"] == 1200
    assert repo["pop_level"] == 4  # read off the stars the source reports; the number is kept as evidence
    popularity = client.get(f"/api/items/{repo['id']}").json()["analysis"]["popularity"]
    assert popularity["level"] == 4 and "GitHub Star 1200" in popularity["evidence"]
    article = items["https://blog.example.com/agent-memory"]
    assert article["source_type"] == "web" and article["signals"]["points"] == 300
    assert items["https://news.ycombinator.com/item?id=43"]["source_type"] == "community"

    dashboard = client.get("/api/dashboard").json()
    assert dashboard["last_scan"]["id"] == run_id and len(dashboard["focus"]) == 7
    assert dashboard["reading_list"] == []  # nothing is starred or set aside to read yet
    order = [row["id"] for row in dashboard["focus"]]
    assert order[0] == article["id"]  # attention read off the reported numbers, then recency
    post = items["https://blog.example.com/introducing-example-3"]
    # a model release is background: judged so by the rules, it keeps its title and snippet and is not analysed
    assert post["focus"] == "background" and post["analysis_status"] != "done" and post["relevance_level"] is None
    assert order.index(repo["id"]) < order.index(post["id"])
    assert len(dashboard["sections"]["papers"]) == 2 and len(dashboard["sections"]["repos"]) == 1
    assert sum(row["analyzer"] == "demo" for row in dashboard["focus"]) == 6


def test_demo_scan_uses_each_sources_own_queries_for_a_preset(client, web):
    hot = next(
        preset for preset in client.get("/api/radar/presets").json()["presets"] if preset["label"] == "AI 行业热点"
    )
    run = start_scan(client, **{"preset_id": hot["id"], "time_range": "week"})
    assert wait_run(client, run["id"])["status"] == "completed"
    github = [
        request.url.params["q"] for request in web.sent("api.github.com") if request.url.path == "/search/repositories"
    ]
    assert github and all("announcement" not in query and "release" not in query for query in github)
    assert any(query.startswith("AI in:name,description") for query in github)
    news = [request.url.params["query"] for request in web.sent("hn.algolia.com")]
    assert "OpenAI" in news or "AI" in news

    agent_preset = next(
        row for row in client.get("/api/radar/presets").json()["presets"] if row["label"] == "Agent 论文与项目"
    )
    run = start_scan(client, **{"preset_id": agent_preset["id"], "time_range": "week"})
    assert run["scope"] == "agent"  # a request that names no scope gets the preset's own
    assert wait_run(client, run["id"])["status"] == "completed"


def test_seeded_queries_follow_the_shipped_starting_points(client):
    from sqlalchemy import select

    from app.models import RadarPreset
    from app.pipeline.seed import PRESETS, seed

    with client.app.state.services.db.session() as session:
        hot = next(preset for preset in session.execute(select(RadarPreset)).scalars() if preset.label == "AI 行业热点")
        assert hot.queries_hint == PRESETS[0][3] and isinstance(hot.queries_hint, dict)
        hot.queries_hint = ["AI announcement"]  # what an earlier version shipped
        session.add(
            RadarPreset(
                scope="industry",
                label="我的问题",
                question="自定义问题？",
                queries_hint=["mine"],
                origin="user",
                sort_order=99,
            )
        )
        session.commit()
        assert seed(session) is False
        session.commit()
        assert hot.queries_hint == PRESETS[0][3]
        mine = next(preset for preset in session.execute(select(RadarPreset)).scalars() if preset.label == "我的问题")
        assert mine.queries_hint == ["mine"]  # the user's own rows are never touched


def test_a_seeded_feed_follows_its_moved_address(client):
    from sqlalchemy import select

    from app.models import Feed
    from app.pipeline.seed import MOVED_FEEDS, seed

    old, new = next(iter(MOVED_FEEDS.items()))
    with client.app.state.services.db.session() as session:
        seeded = list(session.execute(select(Feed).where(Feed.origin == "seed")).scalars())
        assert new in [feed.url for feed in seeded]  # a new database starts with the current addresses
        moved = next(feed for feed in seeded if feed.url == new)
        moved.url = old  # what an earlier version shipped
        session.add(Feed(url=new, name="Mine", origin="user"))
        session.commit()
        assert seed(session) is False
        session.commit()
        assert moved.url == old  # the new address is subscribed already: the two rows are left as they are
        session.delete(session.execute(select(Feed).where(Feed.name == "Mine")).scalar_one())
        session.commit()
        seed(session)
        session.commit()
        assert moved.url == new

        own = Feed(url="https://example.com/own.xml", name="My own", origin="user")
        session.add(own)
        session.flush()
        own.url = old
        session.commit()
        seed(session)
        session.commit()
        assert own.url == old  # a feed the reader added is never rewritten


def test_runs_cut_off_by_a_restart_are_closed_at_startup(settings, web):
    from fastapi.testclient import TestClient

    from app.models import Run
    from tests.conftest import start_scan, use_test_feeds, wait_run

    built = Services.build(settings, http=web.client(), url_resolver=web.resolver)
    built.db.ensure_schema()
    with built.db.session() as session:
        run = Run(type="radar", scope="industry", question="服务停止时还在运行的扫描", status="running")
        session.add(run)
        session.commit()
        run_id = run.id
    app = create_app(settings, services=built, start_scheduler=False)
    with TestClient(app) as client:
        use_test_feeds(app)
        detail = client.get(f"/api/runs/{run_id}").json()
        assert detail["status"] == "failed" and "中断" in detail["error"]
        assert detail["events"][-1]["kind"] == "error"
        # the slot is free again: a new scan starts and finishes
        again = start_scan(client, **{"question": "Agent Memory 新方法", "time_range": "week"})
        assert wait_run(client, again["id"])["status"] == "completed"
    built.close()


def test_the_daily_brief_without_a_model_lists_the_tree_by_rule_and_says_so(client):
    run = start_scan(client, scope="industry", question="AI 行业热点", time_range="week")
    assert wait_run(client, run["id"])["status"] == "completed"
    result = client.get(f"/api/runs/{run['id']}").json()["result"]
    assert result["digest"].startswith("（演示模式：简报由程序按规则列出，没有结论。）\n知识树没有变化。")
    brief = result["brief"]
    assert brief["lines"] == [] and brief["counts"]["background"] == len(brief["background"]) > 0
    assert all(row["focus"] == "background" for row in brief["background"])
    assert result["delta"] == {"new": 0, "again": 0, "background": len(brief["background"])}
    history = client.get("/api/radar/runs").json()["runs"][0]
    assert history["delta"] == result["delta"] and history["brief"] == brief["counts"]


def test_a_scan_cannot_be_started_by_hand_any_more(client):
    """The scheduler starts the daily scan and 深挖 starts one per tracked question; there is no other way in."""
    assert client.post("/api/radar/scan", json={"question": "Agent Memory 新方法"}).status_code == 404
    assert client.get("/api/runs", params={"type": "radar"}).json()["runs"] == []


def test_scan_history_and_cancellation_of_finished_runs(client):
    first = start_scan(client, **{"question": "Agent Memory 新方法", "time_range": "week"})
    wait_run(client, first["id"])
    history = client.get("/api/radar/runs").json()["runs"]
    assert history[0]["id"] == first["id"] and history[0]["items"] >= 5
    assert client.post(f"/api/runs/{first['id']}/cancel").status_code == 400
    assert client.delete(f"/api/runs/{first['id']}").status_code == 204
    assert client.get(f"/api/runs/{first['id']}").status_code == 404


def test_agent_radar_questions(client):
    questions = client.get("/api/agent-questions").json()
    assert len(questions["active"]) == 7 and questions["proposed"] == []
    added = client.post(
        "/api/agent-questions", json={"question": "世界模型能否替代规划？", "rationale": "值得跟踪"}
    ).json()
    assert added["status"] == "active" and added["origin"] == "user"
    run = client.post(f"/api/agent-questions/{added['id']}/dig", json={"time_range": "week", "depth": "quick"}).json()
    assert run["scope"] == "agent" and run["question_id"] == added["id"]
    assert wait_run(client, run["id"])["status"] == "completed"
    tracked = next(row for row in client.get("/api/agent-questions").json()["active"] if row["id"] == added["id"])
    assert tracked["last_run"]["id"] == run["id"] and tracked["last_checked_at"]
    assert client.patch(f"/api/agent-questions/{added['id']}", json={"status": "paused"}).json()["status"] == "paused"
    assert client.patch(f"/api/agent-questions/{added['id']}", json={"status": "nope"}).status_code == 400
    assert client.delete(f"/api/agent-questions/{added['id']}").status_code == 204


def test_deep_research_in_demo_mode_writes_a_cited_report(client):
    run = client.post("/api/research", json={"question": "多 Agent 协作与记忆机制", "depth": "quick"}).json()
    assert wait_run(client, run["id"])["status"] == "completed"
    detail = client.get(f"/api/runs/{run['id']}").json()
    report = detail["report_md"]
    assert report.startswith("# 多 Agent 协作与记忆机制") and "演示模式" in report
    assert "## 参考来源" in report and "### 可信度说明" in report and "仅基于搜索摘要" in report
    assert detail["result"]["validation"]["cited"] >= 3 and detail["result"]["validation"]["unknown_citations"] == []
    assert Path(detail["report_path"]).is_file() and "可信度说明" in Path(detail["report_path"]).read_text(
        encoding="utf-8"
    )
    listed = client.get("/api/research").json()["runs"]
    assert listed[0]["id"] == run["id"] and listed[0]["has_report"] and listed[0]["cited"] >= 3
    assert client.post("/api/research", json={"question": "ab"}).status_code == 422


def test_reading_state_notes_topics_and_learned_interest(client):
    wait_run(
        client,
        start_scan(client, **{"question": "Agent Memory 新方法", "time_range": "week"})["id"],
    )
    items = client.get("/api/items", params={"q": "episodic", "source_type": "paper"}).json()
    assert items["total"] == 1
    paper = items["items"][0]
    topics = client.get("/api/topics").json()["all"]
    architecture = next(topic for topic in topics if topic["name"] == "Agent 架构")

    patched = client.patch(
        f"/api/items/{paper['id']}", json={"starred": True, "status": "reading", "user_note": "重要", "rating": 1}
    ).json()
    assert patched["starred"] and patched["status"] == "reading" and patched["user_note"] == "重要"
    linked = client.post(f"/api/items/{paper['id']}/topics", json={"add": [architecture["id"]]}).json()
    assert architecture["name"] in [topic["name"] for topic in linked["topics"]]
    removed = client.post(f"/api/items/{paper['id']}/topics", json={"remove": [architecture["id"]]}).json()
    assert architecture["name"] not in [topic["name"] for topic in removed["topics"]]
    client.post(f"/api/items/{paper['id']}/topics", json={"add": [architecture["id"]]})

    filtered = client.get("/api/items", params={"topic_id": architecture["id"]}).json()
    assert filtered["total"] == 1
    starred = client.get("/api/items", params={"starred": True, "has_note": True, "unread": True}).json()
    assert [item["id"] for item in starred["items"]] == [paper["id"]]
    assert client.get("/api/items", params={"is_demo": True}).json()["total"] == 0

    meta = client.get("/api/preferences").json()["meta"]
    learned = {row["topic"]: row["score"] for row in meta["learned_interest"]}
    assert learned["记忆与上下文工程"] == 3.0  # star (+1) and useful (+2)
    client.post("/api/preferences/reset-learning")
    assert client.get("/api/preferences").json()["meta"]["learned_interest"] == []


def test_opening_an_item_is_remembered_and_the_lists_leave_it_out(client):
    wait_run(
        client,
        start_scan(client, **{"question": "Agent Memory 新方法", "time_range": "week"})["id"],
    )
    items = client.get("/api/items", params={"page_size": 50}).json()["items"]
    assert len(items) == 7 and all(item["opened_at"] is None for item in items)
    assert client.get("/api/system/status").json()["counts"]["opened"] == 0
    first, second = items[0]["id"], items[1]["id"]

    opened = client.post(f"/api/items/{first}/open")
    assert opened.status_code == 200 and opened.json()["opened_at"]
    again = client.post(f"/api/items/{first}/open").json()["opened_at"]
    assert again == opened.json()["opened_at"]  # the first opening is what is kept
    assert client.get(f"/api/items/{first}").json()["opened_at"] == again
    assert client.get(f"/api/items/{first}").json()["status"] == "inbox"  # opening is not a reading status
    client.post(f"/api/items/{second}/open")
    assert client.get("/api/system/status").json()["counts"]["opened"] == 2

    unseen = client.get("/api/items", params={"unopened": True}).json()
    assert unseen["total"] == 5 and first not in {item["id"] for item in unseen["items"]}
    client.patch(f"/api/items/{first}", json={"starred": True})
    assert client.get("/api/items", params={"unopened": True, "starred": True}).json()["total"] == 0

    def listed(dashboard: dict) -> set:
        return {
            item["id"]
            for item in dashboard["focus"] + dashboard["hidden_gems"] + sum(dashboard["sections"].values(), [])
        }

    everything = client.get("/api/dashboard").json()
    assert everything["unopened"] is False and everything["unopened_total"] == 5
    assert {first, second} <= listed(everything)
    fresh = client.get("/api/dashboard", params={"unopened": True}).json()
    assert fresh["unopened"] is True and fresh["unopened_total"] == 5
    assert not {first, second} & listed(fresh)  # what was opened is left out of every list of what to read
    assert [item["id"] for item in fresh["reading_list"]] == [first]  # and stays on the reading list


def test_the_rule_based_brief_marks_what_the_issue_before_it_listed(client):
    def scan(question="Agent Memory 新方法"):
        run_id = start_scan(client, scope="agent", question=question, time_range="week")["id"]
        assert wait_run(client, run_id)["status"] == "completed"
        return client.get(f"/api/runs/{run_id}").json()

    first = scan()
    assert first["result"]["previous"] is None and first["result"]["cited"]
    assert "上期已报道" not in first["result"]["digest"]

    second = scan()  # the same question again: the same sources come back
    assert second["result"]["previous"]["run_id"] == first["id"]
    assert "上期已报道" in second["result"]["digest"]
    assert set(second["result"]["cited"]) <= set(first["result"]["cited"])
    assert second["result"]["delta"] == {"new": 0, "again": len(second["result"]["cited"])}
    assert scan("多 Agent 协作")["result"]["previous"] is None  # another question has no issue before it

    # The same question as a preset's follows a scan started from that preset
    preset = next(p for p in client.get("/api/radar/presets").json()["presets"] if p["label"] == "Agent 论文与项目")
    from_preset = start_scan(client, preset_id=preset["id"], time_range="week")
    assert wait_run(client, from_preset["id"])["status"] == "completed"
    assert scan(preset["question"])["result"]["previous"]["run_id"] == from_preset["id"]

    # A brief written by rule has no points, so what the model would be told starts with that and its banner
    with client.app.state.services.db.session() as session:
        from app.collect.radar import previous_issue_block
        from app.models import Run

        memory, reported = previous_issue_block(session, session.get(Run, first["id"]), [])
    assert reported == set(first["result"]["cited"]) and f"- {first['result']['sources'][0]['title']}" in memory
    assert memory.split("\n")[1].startswith("（上一期是演示模式的简报") and "⚠️" not in memory

    listed = {run["id"]: run for run in client.get("/api/runs", params={"type": "radar"}).json()["runs"]}
    assert listed[second["id"]]["delta"] == {"new": 0, "again": len(second["result"]["cited"])}
    assert listed[first["id"]]["previous"] is None
    assert listed[first["id"]]["delta"] == {"new": len(first["result"]["cited"]), "again": 0}  # an opening issue


def test_the_home_page_remembers_the_visit_before(client):
    from datetime import timedelta

    from sqlalchemy import select

    from app.base.utils import utcnow
    from app.models import HomeVisit

    assert client.get("/api/dashboard").json()["since"] is None  # nothing came before the first visit
    wait_run(
        client,
        start_scan(client, **{"question": "Agent Memory 新方法", "time_range": "week"})["id"],
    )
    assert client.get("/api/dashboard").json()["since"] is None  # still the same visit: not news of a visit

    with client.app.state.services.db.session() as session:
        visit = session.execute(select(HomeVisit).where(HomeVisit.id == 1)).scalar_one()
        first_visit = visit.started_at
        visit.seen_at = utcnow() - timedelta(minutes=31)  # the reader was away for half an hour
        session.commit()
    since = client.get("/api/dashboard").json()["since"]
    assert since["at"].endswith("Z") and since["new_items"] == 7 and since["briefs"] == 1 and since["reports"] == 0
    with client.app.state.services.db.session() as session:
        assert session.execute(select(HomeVisit).where(HomeVisit.id == 1)).scalar_one().previous_at == first_visit


def test_item_content_relations_and_manual_save(client):
    wait_run(
        client,
        start_scan(client, **{"question": "Agent Memory 新方法", "time_range": "week"})["id"],
    )
    items = client.get("/api/items", params={"page_size": 50}).json()["items"]
    by_url = {item["url"]: item for item in items}
    repo, article = by_url["https://github.com/acme/agent-memory"], by_url["https://blog.example.com/agent-memory"]

    content = client.get(f"/api/items/{repo['id']}/content", params={"max_chars": 300}).json()
    assert content["total_chars"] > 800 and 0 < len(content["text"]) <= 300
    assert content["next_offset"] == len(content["text"]) and content["status"] == "ok"
    assert content["format"] == "markdown"  # a README is Markdown and the drawer renders it as such

    paper = by_url["https://arxiv.org/abs/2401.00001"]
    related = client.get(f"/api/items/{paper['id']}/related").json()["related"]
    assert any(row["id"] == article["id"] and "共同标签" in row["reason"] for row in related)
    client.post(f"/api/items/{repo['id']}/relations", json={"target_id": article["id"], "reason": "同一话题"})
    detail = client.get(f"/api/items/{repo['id']}").json()
    assert {"target_id": article["id"], "kind": "user", "reason": "同一话题"} in detail["relations"]
    assert client.post(f"/api/items/{repo['id']}/relations", json={"target_id": repo["id"]}).status_code == 400
    assert client.delete(f"/api/items/{repo['id']}/relations/{article['id']}").status_code == 204
    assert all(row["kind"] != "user" for row in client.get(f"/api/items/{repo['id']}").json()["relations"])

    saved = client.post("/api/items/from-url", json={"url": "https://blog.example.com/introducing-example-3"})
    assert saved.status_code == 201 and saved.json()["content"]["char_count"] > 300
    assert saved.json()["analysis_status"] == "done"
    assert client.post("/api/items/from-url", json={"url": "http://127.0.0.1:8000/x"}).status_code == 400
    assert client.post("/api/items/from-url", json={"url": "https://blocked.example.com/new-page"}).status_code == 400

    assert client.get("/api/items/nope").status_code == 404
    assert client.get("/api/items/nope").json() == {"detail": "条目不存在"}


def test_leads_turn_into_research_or_tracked_questions(client):
    lead = client.post("/api/leads", json={"title": "Agent 记忆的遗忘机制", "reason": "评测缺失"}).json()
    assert lead["status"] == "new" and lead["origin"] == "user"
    dismissed = client.post("/api/leads", json={"title": "无关方向"}).json()
    assert client.patch(f"/api/leads/{dismissed['id']}", json={"status": "dismissed"}).json()["status"] == "dismissed"
    assert client.patch(f"/api/leads/{lead['id']}", json={"status": "accepted"}).status_code == 400

    started = client.post(f"/api/leads/{lead['id']}/research", json={"depth": "quick"}).json()
    assert started["lead"]["status"] == "accepted" and started["lead"]["target_type"] == "research"
    assert wait_run(client, started["run"]["id"])["status"] == "completed"
    listed = client.get("/api/leads", params={"status": "accepted"}).json()["leads"]
    assert [row["id"] for row in listed] == [lead["id"]]

    # 跟一跟 makes a 课题 the lead points at (ADR 0013); it does not start a dig unless asked
    tracked = client.post(f"/api/leads/{lead['id']}/track").json()
    assert tracked["lead"]["target_type"] == "topic" and tracked["run"] is None
    followed = client.get(f"/api/research-topics/{tracked['topic_id']}").json()["topic"]
    assert followed["question"] == lead["title"] and followed["origin"] == "lead"
    assert client.post("/api/leads/nope/research", json={"depth": "quick"}).status_code == 404


def test_preferences_are_validated_and_reorder_the_dashboard(client):
    wait_run(
        client,
        start_scan(client, **{"question": "Agent Memory 新方法", "time_range": "week"})["id"],
    )
    topics = client.get("/api/topics").json()["all"]
    memory = next(topic for topic in topics if topic["name"] == "记忆与上下文工程")
    saved = client.put(
        "/api/preferences",
        json={
            "weights": {"technical": 500, "recency": -3},
            "exploration_ratio": 4,
            "default_time_range": "fortnight",
            "max_items_per_scan": 1000,
            "focus_topic_ids": [memory["id"]],
            "tracked_entities": ["  ", "GLM"],
        },
    ).json()
    prefs = saved["preferences"]
    assert prefs["weights"] == {"technical": 100.0, "popularity": 15.0, "relevance": 20.0, "recency": 0.0}
    assert (
        prefs["exploration_ratio"] == 1.0
        and prefs["default_time_range"] == "week"
        and prefs["max_items_per_scan"] == 60
    )
    assert prefs["focus_topic_ids"] == [memory["id"]] and prefs["tracked_entities"] == ["GLM"]
    assert saved["meta"]["llm"]["mode"] == "demo"
    # the page nests children under their root, so every active topic must be offered along with its parent
    offered = {row["id"]: row for row in saved["meta"]["topics"]}
    assert memory["id"] in offered and offered[memory["id"]]["parent_id"] in offered
    dashboard = client.get("/api/dashboard").json()
    assert dashboard["has_focus"] and {row["feed"] for row in dashboard["focus"]} <= {"focus", "explore"}
    assert (
        client.put("/api/preferences", json={"unknown_key": 1}).json()["preferences"]["weights"]["technical"] == 100.0
    )


def test_tutor_in_demo_mode_is_clearly_labelled(client):
    wait_run(
        client,
        start_scan(client, **{"question": "Agent Memory 新方法", "time_range": "week"})["id"],
    )
    item = client.get("/api/items", params={"source_type": "paper"}).json()["items"][0]
    assert client.get(f"/api/items/{item['id']}/explainer").json()["explainer"] is None
    explainer = client.post(f"/api/items/{item['id']}/explainer", json={}).json()["explainer"]
    assert explainer["generated_by"] == "demo" and explainer["basis"] == "snippet"
    assert "演示模式" in explainer["markdown"] and explainer["markdown"].startswith(f"# {item['title']}")
    assert (
        client.post(f"/api/items/{item['id']}/explainer", json={}).json()["explainer"]["id"] == explainer["id"]
    )  # cached
    chat = client.post(f"/api/items/{item['id']}/tutor/messages", json={"content": "它和 MemGPT 有什么区别？"}).json()
    assert chat["message"]["role"] == "assistant" and "演示模式" in chat["message"]["content"]
    messages = client.get(f"/api/items/{item['id']}/tutor/messages").json()["messages"]
    assert [message["role"] for message in messages] == ["user", "assistant"]
    assert client.post(f"/api/items/{item['id']}/tutor/messages", json={"content": "   "}).status_code == 400


def test_feeds_can_be_added_checked_and_disabled(client):
    feeds = client.get("/api/feeds").json()["feeds"]
    enabled = [feed for feed in feeds if feed["enabled"]]
    assert enabled[0]["url"] == "https://blog.example.com/feed.xml"
    added = client.post("/api/feeds", json={"url": "https://blog.example.com/feed.xml?x=1", "name": "Second"})
    assert added.status_code == 201 and added.json()["entries"] == 2
    assert client.post("/api/feeds", json={"url": "https://missing.example.com/feed.xml"}).status_code == 400
    results = client.post("/api/feeds/check").json()["results"]
    assert all(row["ok"] for row in results) and len(results) == 2
    assert client.patch(f"/api/feeds/{added.json()['id']}", json={"enabled": False}).json()["enabled"] is False
    assert client.delete(f"/api/feeds/{added.json()['id']}").status_code == 204


def test_demo_data_is_flagged_and_removable(client, monkeypatch):
    # the sample set is loaded through the same arXiv lookup as everything else
    monkeypatch.setattr("app.base.search.arxiv.ArxivProvider.min_interval", 0)
    result = client.post("/api/system/demo-data").json()
    assert result["found"] == 3 and result["analyzed"] == 3
    items = client.get("/api/items", params={"is_demo": True}).json()
    assert items["total"] == 3 and all(item["is_demo"] for item in items["items"])
    assert client.get("/api/items", params={"is_demo": False}).json()["total"] == 0
    assert client.delete("/api/system/demo-data").json() == {"deleted": 3}
    assert client.get("/api/items").json()["total"] == 0


def test_content_chunks_end_on_a_paragraph_break():
    from app.collect.router import _chunk

    text = "a" * 200 + "\n\n" + "b" * 500
    assert _chunk(text, 0, 300) == "a" * 200  # a break in the second half of the window ends the chunk
    assert _chunk(text, 0, 150) == "a" * 150  # one in the first half does not: the chunk would be too short
    assert _chunk(text, 200, 300) == "\n\n" + "b" * 298  # no break ahead
    assert _chunk(text, 0, 900) == text

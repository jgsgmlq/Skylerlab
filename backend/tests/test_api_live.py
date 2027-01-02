"""API behaviour with a model: the agent decides which tools to call, citations are checked and
proposals wait for a decision. The model is a scripted double that reacts to real tool output."""

from __future__ import annotations

import json
import re

from app.base.llm.base import LLMError, LLMResponse
from app.collect.prompts import COLLECT_SYSTEM, RADAR_SYSTEM
from app.pipeline.prompts import ARTICLE_SYSTEM
from app.pipeline.seed import seed
from app.research.prompts import RESEARCH_SYSTEM
from tests.conftest import start_scan, wait_run
from tests.fixtures import ScriptedLLM, tool_results, tool_step
from tests.test_kb import _article, _judging

QUESTION = "Agent Memory 有哪些新方法？"


def _analysis_step(messages):
    from tests.test_analysis import _analysis_step as step

    return step(messages)


def _intake_step(messages):
    from tests.test_analysis import _intake_step as step

    return step(messages)


def _first_item_id(messages) -> str:
    return tool_results(messages)[0]["results"][0]["item_id"]


def _radar_model() -> ScriptedLLM:
    def final(messages):
        item_id = _first_item_id(messages)
        digest = "整体态势：记忆架构在从静态检索走向经验积累。\n- 情景记忆成为主流路线 [1]\n- 一条没有出处的说法 [98]"
        return LLMResponse(
            content=json.dumps(
                {
                    "digest": digest,
                    "highlights": [
                        {"item_id": item_id, "why": "提出新的记忆架构"},
                        {"item_id": "does-not-exist", "why": "x"},
                    ],
                    "proposals": [
                        {"type": "question", "title": "如何评测 Agent 记忆的遗忘行为？", "reason": "现有评测很少覆盖"},
                        {"type": "extension", "title": "记忆压缩对长程任务的影响", "reason": "值得单独研究"},
                    ],
                    "gaps": "没有配置网页搜索，媒体来源未覆盖",
                },
                ensure_ascii=False,
            )
        )

    return ScriptedLLM(
        [
            tool_step("search_papers", "c1", query="agent memory", time_range="week"),
            tool_step("read_page", "c2", url="https://arxiv.org/abs/2401.00001"),
            final,
            _intake_step,  # the run judges what it collected, then analyses it
            _analysis_step,
            _analysis_step,
        ]
    )


def test_radar_scan_follows_the_agents_own_path_and_validates_its_citations(make_client):
    with make_client(_radar_model()) as (client, model):
        status = client.get("/api/system/status").json()
        assert status["demo_mode"] is False and status["llm"]["mode"] == "live"

        run_id = start_scan(
            client, scope="agent", question=QUESTION, time_range="week", depth="standard"
        )["id"]
        assert wait_run(client, run_id)["status"] == "completed"
        detail = client.get(f"/api/runs/{run_id}").json()

        # the model chose two tool calls; the system supplied sources, numbering and analysis
        assert detail["stats"]["steps"] == 2 and detail["stats"]["tool_calls"] == 2
        assert detail["stats"]["items"] == 3  # two papers and the item picked up by the feed sweep
        assert detail["stats"]["fulltext_reads"] == 0  # the paper only has an abstract in this fixture
        first_call = model.calls[0]
        assert first_call["tools"] is True and first_call["messages"][0] == {"role": "system", "content": RADAR_SYSTEM}
        assert (
            QUESTION in first_call["messages"][1]["content"]
            and "web_search：本次不可用" in first_call["messages"][1]["content"]
        )

        result = detail["result"]
        assert result["mode"] == "live" and "[未核实]" in result["digest"] and "[1]" in result["digest"]
        assert "brief" not in result  # a scan of a tracked question writes its own digest

        assert result["unknown_citations"] == [98]
        assert len(result["highlights"]) == 1 and result["highlights"][0]["why"] == "提出新的记忆架构"
        assert {row["type"] for row in result["proposals"]} == {"question", "extension"}
        assert result["gaps"].startswith("没有配置网页搜索")

        kinds = [event["kind"] for event in detail["events"]]
        assert kinds.count("search") == 2 and "read" in kinds and kinds.count("proposal") == 2 and "analysis" in kinds
        assert all("等待你决定" in event["message"] for event in detail["events"] if event["kind"] == "proposal")
        assert any("对不上检索记录" in event["message"] for event in detail["events"])

        questions = client.get("/api/agent-questions").json()["proposed"]
        assert [row["question"] for row in questions] == ["如何评测 Agent 记忆的遗忘行为？"]
        assert questions[0]["origin"] == "ai" and questions[0]["topic_name"] == "记忆与上下文工程"
        assert [row["title"] for row in client.get("/api/leads").json()["leads"]] == ["记忆压缩对长程任务的影响"]

        item = client.get(f"/api/items/{result['highlights'][0]['item_id']}").json()
        assert item["analysis_status"] == "done" and item["analyzer"] == "llm:scripted-model"
        assert (item["tech_level"], item["pop_level"]) == (5, 2) and item["analysis"][
            "summary"
        ] == "提出一种情景记忆架构。"
        assert "记忆与上下文工程" in [topic["name"] for topic in item["topics"]]
        assert model.calls[-1]["json_mode"] is True  # the analysis call asked for JSON


def test_a_scan_carries_on_from_the_issue_before_it(make_client):
    def final(messages):
        row = tool_results(messages)[0]["results"][0]
        digest = f"本期要点。\n- 论文提出新的记忆架构 [{row['cite']}]"
        return LLMResponse(
            content=json.dumps(
                {
                    "digest": digest,
                    "highlights": [{"item_id": row["item_id"], "why": "新的记忆架构"}],
                    "proposals": [],
                    "gaps": "无",
                },
                ensure_ascii=False,
            )
        )

    one_scan = [tool_step("search_papers", "c1", query="agent memory"), final, _intake_step, _analysis_step]
    with make_client(ScriptedLLM([*one_scan, *one_scan])) as (client, model):

        def scan() -> str:
            run_id = start_scan(client, scope="agent", question=QUESTION, time_range="week")["id"]
            assert wait_run(client, run_id)["status"] == "completed"
            return run_id

        first = scan()
        opening_issue = client.get(f"/api/runs/{first}").json()["result"]
        assert opening_issue["previous"] is None and len(opening_issue["cited"]) == 1
        assert opening_issue["delta"] == {"new": 1, "again": 0}
        assert "上一期简报" not in model.calls[0]["messages"][1]["content"]

        calls_before = len(model.calls)
        second = scan()
        task = model.calls[calls_before]["messages"][1]["content"]
        title = client.get(f"/api/items/{opening_issue['cited'][0]}").json()["title"]
        assert "上一期简报" in task and f"- {title}" in task  # the issue before is part of the task
        rows = tool_results(model.calls[calls_before + 1]["messages"])[0]["results"]
        assert [row["item_id"] for row in rows if row.get("previous_issue")] == opening_issue["cited"]
        assert all("previous_issue" not in row for row in rows if row["item_id"] not in opening_issue["cited"])

        result = client.get(f"/api/runs/{second}").json()["result"]
        assert result["previous"]["run_id"] == first and result["previous"]["finished_at"]
        assert result["cited"] == opening_issue["cited"] and result["delta"] == {"new": 0, "again": 1}


def test_radar_digest_that_is_not_json_is_still_saved_as_text(make_client):
    def final(messages):
        return LLMResponse(content="## 本期要点\n- 记忆架构 [1]\n（忘记输出 JSON 了）")

    with make_client(
        ScriptedLLM([tool_step("search_papers", "c1", query="agent memory"), final, _intake_step, _analysis_step])
    ) as (
        client,
        _model,
    ):
        run_id = start_scan(client, scope="agent", question=QUESTION, time_range="week")["id"]
        assert wait_run(client, run_id)["status"] == "completed"
        detail = client.get(f"/api/runs/{run_id}").json()
        assert "本期要点" in detail["result"]["digest"] and detail["result"]["highlights"] == []
        assert any("不是约定的 JSON" in event["message"] for event in detail["events"])


def _research_model() -> ScriptedLLM:
    def final(messages):
        return LLMResponse(
            content=(
                "# 多 Agent 协作的收益\n\n## 结论\n\n结论一 [1]。\n\n一条没有依据的话 [77]。"
                "另见 https://alien.example.com/paper 。"
            )
        )

    return ScriptedLLM(
        [
            tool_step("search_papers", "c1", query="multi-agent collaboration"),
            tool_step("log_insight", "c2", text="论文 [1] 认为协作收益依赖任务可分解性"),
            tool_step("propose_extension", "c3", title="协作开销的度量", reason="成本侧证据少"),
            final,
        ]
    )


def test_research_report_gets_sources_and_a_credibility_note(make_client):
    with make_client(_research_model()) as (client, model):
        run_id = client.post(
            "/api/research", json={"question": "多 Agent 协作的实际收益", "depth": "standard", "hints": "关注成本"}
        ).json()["id"]
        assert wait_run(client, run_id)["status"] == "completed"
        detail = client.get(f"/api/runs/{run_id}").json()
        assert detail["stats"]["steps"] == 3 and detail["stats"]["usage"] == {
            "prompt_tokens": 300,
            "completion_tokens": 60,
        }

        report = detail["report_md"]
        assert report.startswith("# 多 Agent 协作的收益") and "[77]" not in report and "[未核实]" in report
        assert (
            "## 参考来源\n\n1. Agent Memory with Episodic Recall — arXiv · 仅搜索摘要 · https://arxiv.org/abs/2401.00001"
            in report
        )
        assert "### 可信度说明" in report
        assert "本次共引用 1 条资料：0 条已阅读全文，1 条仅基于搜索摘要" in report
        assert "https://alien.example.com/paper" in report
        validation = detail["result"]["validation"]
        assert validation["cited"] == 1 and validation["unknown_citations"] == [77]
        assert validation["unregistered_urls"] == ["https://alien.example.com/paper"]
        assert detail["result"]["insights"] == ["论文 [1] 认为协作收益依赖任务可分解性"]
        assert [row["title"] for row in client.get("/api/leads").json()["leads"]] == ["协作开销的度量"]
        assert model.calls[0]["messages"][0]["content"] == RESEARCH_SYSTEM
        assert "用户补充：关注成本" in model.calls[0]["messages"][1]["content"]


def test_research_starts_from_what_the_knowledge_base_already_holds(make_client):
    model = ScriptedLLM(
        [
            tool_step("search_papers", "c1", query="agent memory"),
            LLMResponse(content="报告 [1]"),
            _intake_step,  # the run judges, then analyses, what it collected, as a scan does
            _analysis_step,
            tool_step("search_papers", "c2", query="agent memory limitations"),
            LLMResponse(content="报告 [1]（知识库中已有的资料）"),
            _intake_step,
            _analysis_step,
        ]
    )
    with make_client(model) as (client, _):
        first = client.post("/api/research", json={"question": "agent memory 架构"}).json()
        wait_run(client, first["id"])
        item_id = client.get("/api/items").json()["items"][0]["id"]
        assert client.get(f"/api/items/{item_id}").json()["analysis_status"] == "done"
        assert client.get(f"/api/runs/{first['id']}").json()["stats"]["analyzed"] >= 1

        second = client.post("/api/research", json={"question": "agent memory 架构的局限"}).json()
        assert wait_run(client, second["id"])["status"] == "completed"
        prompt = model.calls[4]["messages"][1]["content"]  # the second run's first model call
        assert "知识库中已有的相关资料" in prompt and "Agent Memory with Episodic Recall" in prompt
        assert client.get(f"/api/runs/{second['id']}").json()["report_md"].count("知识库条目") == 1


def test_model_errors_are_reported_on_the_run_and_over_http(make_client):
    class Failing(ScriptedLLM):
        def chat(self, messages, **kwargs):
            raise LLMError("API Key 无效或未授权（invalid key）")

        def check(self):
            return {"ok": False, "error": "API Key 无效或未授权（invalid key）"}

        def list_models(self):
            raise LLMError("API Key 无效或未授权（invalid key）")

    with make_client(Failing([])) as (client, _model):
        run_id = start_scan(client, **{"question": QUESTION, "time_range": "week"})["id"]
        outcome = wait_run(client, run_id)
        assert outcome["status"] == "failed" and "API Key 无效" in outcome["error"]
        item = client.post(
            "/api/items/from-url", json={"url": "https://blog.example.com/agent-memory", "analyze": False}
        ).json()
        response = client.post(f"/api/items/{item['id']}/analyze")
        assert response.status_code == 502 and "模型调用失败" in response.json()["detail"]
        assert client.post("/api/system/check").json()["llm"]["ok"] is False
        assert client.get("/api/system/models").status_code == 502


def test_tutor_explains_and_answers_from_collected_material(make_client):
    def answer(messages):
        return LLMResponse(content="它把记忆当作可寻址的分页存储 [1]。模型知识补充：这与传统 RAG 不同。")

    model = ScriptedLLM(
        [
            LLMResponse(
                content="## 技术背景与要解决的问题\n\n长期运行的 Agent 需要跨会话记忆 [1]。"
                "\n\n## 核心原理\n\n分页管理 [1]。"
            ),
            tool_step("get_item", "c1", item_id="placeholder"),
            answer,
        ]
    )
    with make_client(model) as (client, _):
        saved = client.post(
            "/api/items/from-url", json={"url": "https://github.com/acme/agent-memory", "analyze": False}
        ).json()
        item_id = saved["id"]
        explainer = client.post(f"/api/items/{item_id}/explainer", json={}).json()["explainer"]
        assert (
            explainer["generated_by"] == "llm"
            and explainer["model"] == "scripted-model"
            and explainer["basis"] == "fulltext"
        )
        assert explainer["markdown"].startswith("## 技术背景与要解决的问题") and "参考来源：" in explainer["markdown"]
        assert [row["n"] for row in explainer["citations"]] == [1]
        prompt = model.calls[0]["messages"][-1]["content"]
        assert "材料依据：正文节选" in prompt and "A memory layer for LLM agents." in prompt

        model.steps[0] = tool_step("get_item", "c1", item_id=item_id)  # the model looks the item up before answering
        chat = client.post(
            f"/api/items/{item_id}/tutor/messages", json={"content": "它的记忆机制和 MemGPT 有什么区别？"}
        ).json()
        assert "分页存储 [1]" in chat["message"]["content"] and "参考来源：" in chat["message"]["content"]
        assert chat["message"]["citations"][0]["item_id"] == item_id and chat["message"]["meta"]["mode"] == "live"
        assert model.calls[2]["tools"] is True
        assert any(
            message["role"] == "tool" and item_id in message["content"] for message in model.calls[2]["messages"]
        )

        # a follow-up question carries the earlier exchange as history
        model.steps.insert(0, LLMResponse(content="局限是遗忘与检索噪声。"))
        client.post(f"/api/items/{item_id}/tutor/messages", json={"content": "再讲讲局限"})
        assert [message["role"] for message in model.calls[3]["messages"]] == ["system", "user", "assistant", "user"]


def test_the_tutor_is_told_what_the_tree_holds_from_the_item_and_its_cards(make_client):
    def answer(messages):
        # the model cites the other article by the number the prompt gave it
        number = re.search(r"其他出处的：\[(\d+)\] 多个评审取多数更稳", messages[1]["content"]).group(1)
        return LLMResponse(content=f"本篇让评审比较两份输出 [1]；另一篇资料说多个评审取多数更稳 [{number}]。")

    model = ScriptedLLM([LLMResponse(content="## 技术背景与要解决的问题\n\n评审比较两份输出 [1]。"), answer])
    with make_client(model) as (client, _):
        session = client.app.state.services.db.session()
        seed(session)
        first, second = _judging(session)
        session.commit()
        client.post(f"/api/items/{first.id}/explainer", json={})
        chat = client.post(f"/api/items/{first.id}/tutor/messages", json={"content": "别的资料怎么说？"}).json()
        # the item's own points with its number, then what another article says on the same card with that article's
        head = (
            "这篇资料在知识树里：\n"
            "卡片「LLM-as-judge」：测评 › 方法 › 离线测评 › 判分方式 › LLM-as-judge（方法卡，共 2 条知识点）\n"
            "- 本篇给出的：[1] 让评审比较两份输出。（原理）\n"
            "- 其他出处的：["
        )
        tail = "实践案例「Acme 用评审模型给客服 agent 打分」（Acme Team）：本篇报告的实践，记成了 1 条"
        explained, asked = model.calls[0]["messages"][-1]["content"], model.calls[1]["messages"][1]["content"]
        assert head in explained and explained.endswith(tail)
        assert head in asked and asked.endswith(f"{tail}\n\n用户的问题：别的资料怎么说？")
        number = int(re.search(r"其他出处的：\[(\d+)\] 多个评审取多数更稳。（原理）", asked).group(1))
        assert f"另一篇资料说多个评审取多数更稳 [{number}]。" in chat["message"]["content"]
        # the citation opens the article the point comes from
        assert {row["n"]: row["item_id"] for row in chat["message"]["citations"]} == {1: first.id, number: second.id}

        # an item the tree holds nothing from gets no such block
        stranger = _article(session, "Nothing to keep", url="https://acme.example.com/nothing")
        session.commit()
        model.steps.insert(0, LLMResponse(content="材料中没有说明。"))
        client.post(f"/api/items/{stranger.id}/tutor/messages", json={"content": "它是什么？"})
        asked = model.calls[2]["messages"][1]["content"]
        assert "这篇资料在知识树里" not in asked and asked.endswith("用户的问题：它是什么？")


def test_the_daily_scan_collects_and_its_brief_is_written_from_the_tree_afterwards(make_client):
    """The scan the scheduler starts asks its agent to collect and nothing more: it carries nothing over from
    the issue before and writes no digest. What came in is judged and analysed onto the tree first; then the
    brief is asked for a line per change, shown the card's statements, and its line cites the article. Last the
    article is asked for from the lines, and its section names the line it draws from."""
    from tests.test_kb import _concept

    shown: list[dict] = []

    def collect(messages):
        item_id = _first_item_id(messages)
        picked = {"item_id": item_id, "why": "新的记忆做法"}
        return LLMResponse(content=json.dumps({"highlights": [picked], "proposals": [], "gaps": "无"}))

    def answer(messages):
        prompt = messages[-1]["content"]
        if "判断以下材料：\n" in prompt:
            return _intake_step(messages)
        if "待分析信息：\n" in prompt:
            return _analysis_step(messages)
        if "\n一手文章：\n" in prompt:  # the extraction: one card under 记忆
            concept = _concept("情景记忆", parent="build.context.memory")
            return LLMResponse(content=json.dumps({"concepts": [concept], "practice": None}, ensure_ascii=False))
        if "上一期之后知识树上的变化：\n" in prompt:
            block = json.loads(prompt.split("\n", 1)[1])[0]
            shown.append(block)
            number = re.search(r"\[(\d+)\]", block["statements"][0]).group(1)
            line = {"id": block["id"], "text": f"情景记忆按场景存取经验 [{number}]"}
            return LLMResponse(content=json.dumps({"lines": [line]}, ensure_ascii=False))
        if "这一期的简报材料：\n" in prompt:  # the article, from the line just written
            (line,) = json.loads(prompt.split("\n", 1)[1])["lines"]
            number = re.search(r"\[(\d+)\]", line["text"]).group(1)  # the article cites what its line cites
            section = {"title": "记忆", "text": f"按场景存取经验 [{number}]", "lines": [line["id"]]}
            article = {"title": "记忆按场景存取", "lead": "今天树上的记忆多了一张卡。", "sections": [section]}
            return LLMResponse(content=json.dumps(article, ensure_ascii=False))
        raise AssertionError(f"a call the test did not expect: {prompt[:40]}")

    model = ScriptedLLM([tool_step("search_papers", "c1", query="agent memory"), collect, *[answer] * 9])
    model.script_extraction = True
    model.script_article = True
    with make_client(model) as (client, _):
        run = start_scan(client, scope="industry", question=QUESTION, time_range="week")
        assert wait_run(client, run["id"])["status"] == "completed"
        result = client.get(f"/api/runs/{run['id']}").json()["result"]
        rows = client.get("/api/radar/runs").json()["runs"]

    first = model.calls[0]["messages"]
    assert first[0] == {"role": "system", "content": COLLECT_SYSTEM}
    assert "上一期简报" not in first[1]["content"]  # the daily scan starts from the tree, not from the last brief
    assert [line["kind"] for line in result["brief"]["lines"]] == ["card_new"]
    line = result["brief"]["lines"][0]
    assert line["card"]["name"] == "情景记忆" and line["card"]["path"][-1] == "长期记忆"
    assert line["text"] == f"情景记忆按场景存取经验 [{line['cites'][0]}]"
    assert result["sources"][line["cites"][0] - 1]["item_id"] == line["items"][0]  # the number opens the article
    assert shown[0]["statements"][0].startswith("让评审比较两份输出。 [")  # the model saw the card's statement
    article = result["brief"]["article"]
    assert article["title"] == "记忆按场景存取" and article["lead"] == "今天树上的记忆多了一张卡。"
    assert article["closing"] == ""
    # the list of issues shows the title
    assert [row["headline"] for row in rows if row["id"] == run["id"]] == ["记忆按场景存取"]
    assert article["sections"] == [
        {"title": "记忆", "text": f"按场景存取经验 [{line['cites'][0]}]", "lines": [line["id"]]}
    ]
    # asked for once: it cites by number
    asks = [call for call in model.calls if call["messages"][-1]["content"].startswith("这一期的简报材料：")]
    assert len(asks) == 1 and asks[0]["messages"][0]["content"] == ARTICLE_SYSTEM
    assert result["delta"] == {"new": 1, "again": 0, "background": result["brief"]["counts"]["background"]}
    assert result["digest"] == f"新增 1 张卡片。背景消息 {result['brief']['counts']['background']} 条。"
    assert result["mode"] == "live" and result["unknown_citations"] == []


def test_a_brief_the_model_cannot_write_leaves_the_scan_finished_with_a_line_per_change(make_client):
    """The brief is the last thing a scan does. The model failing at its lines, or at its article, costs a
    warning and rule-written lines, or an issue without an article, not the scan."""
    from app.base.llm.base import LLMError

    def collect(messages):
        picked = {"item_id": _first_item_id(messages), "why": "新的记忆做法"}
        return LLMResponse(content=json.dumps({"highlights": [picked], "proposals": [], "gaps": "无"}))

    def answer(messages):
        prompt = messages[-1]["content"]
        if "上一期之后知识树上的变化：\n" in prompt or "这一期的简报材料：\n" in prompt:
            raise LLMError("模型服务超时")
        if "判断以下材料：\n" in prompt:
            return _intake_step(messages)
        if "待分析信息：\n" in prompt:
            return _analysis_step(messages)
        if "\n一手文章：\n" in prompt:
            from tests.test_kb import _concept

            concept = _concept("情景记忆", parent="build.context.memory")
            return LLMResponse(content=json.dumps({"concepts": [concept], "practice": None}, ensure_ascii=False))
        raise AssertionError(f"a call the test did not expect: {prompt[:40]}")

    model = ScriptedLLM([tool_step("search_papers", "c1", query="agent memory"), collect, *[answer] * 9])
    model.script_extraction = True
    model.script_article = True
    with make_client(model) as (client, _):
        run = start_scan(client, scope="industry", question=QUESTION, time_range="week")
        assert wait_run(client, run["id"])["status"] == "completed"
        detail = client.get(f"/api/runs/{run['id']}").json()

    (line,) = detail["result"]["brief"]["lines"]
    assert line["kind"] == "card_new" and line["text"].startswith("新卡「情景记忆」：让评审比较两份输出。 [")
    assert detail["result"]["brief"]["article"] is None
    assert any("结论没有写成" in event["message"] for event in detail["events"])
    assert any("正文没有写成" in event["message"] for event in detail["events"])

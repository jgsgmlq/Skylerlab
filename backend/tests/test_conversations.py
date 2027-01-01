"""Conversations with no article to read along with: over the whole library, or over one card. The model is a
scripted double that reads the real prompt, so the test checks what the prompt held before the model answered."""

from __future__ import annotations

import re

from sqlalchemy import select

from app.base.llm.base import LLMResponse
from app.models import KbDoc, KbDocSection, KbNode, Run
from app.pipeline.seed import seed
from tests.fixtures import ScriptedLLM, tool_step
from tests.test_kb import _judging


def _judging_card(session) -> KbNode:
    return session.execute(select(KbNode).where(KbNode.name == "LLM-as-judge")).scalar_one()


def test_a_conversation_over_the_library_in_demo_mode_is_labelled(client):
    assert client.get("/api/conversations/current").json() == {"conversation": None, "messages": []}
    made = client.post("/api/conversations", json={}).json()["conversation"]
    assert made["context_type"] is None and made["title"] == ""
    chat = client.post(f"/api/conversations/{made['id']}/messages", json={"content": "Agent 评测怎么做？"}).json()
    assert chat["conversation_id"] == made["id"]
    assert chat["message"]["role"] == "assistant" and "演示模式" in chat["message"]["content"]
    assert chat["message"]["meta"]["mode"] == "demo"
    assert client.get("/api/conversations/current").json()["conversation"]["title"] == "Agent 评测怎么做？"
    # opening the column again is where it left off
    current = client.get("/api/conversations/current").json()
    assert current["conversation"]["id"] == made["id"]
    assert [message["role"] for message in current["messages"]] == ["user", "assistant"]
    listed = client.get(f"/api/conversations/{made['id']}/messages").json()
    assert [message["content"] for message in listed["messages"]][0] == "Agent 评测怎么做？"
    # a new conversation is empty and is the current one
    fresh = client.post("/api/conversations", json={}).json()["conversation"]
    assert client.get("/api/conversations/current").json()["conversation"]["id"] == fresh["id"]
    assert client.get("/api/conversations/current").json()["messages"] == []
    # what the route refuses
    assert client.post(f"/api/conversations/{made['id']}/messages", json={"content": "  "}).status_code == 400
    assert client.post("/api/conversations/no-such-one/messages", json={"content": "问"}).status_code == 404
    assert client.get("/api/conversations/no-such-one/messages").status_code == 404
    assert client.post("/api/conversations", json={"context_type": "planet", "context_id": "x"}).status_code == 400
    for kind in ("card", "topic", "report", "doc"):
        assert client.post("/api/conversations", json={"context_type": kind, "context_id": "nope"}).status_code == 404
    assert client.post("/api/conversations", json={"context_type": "card"}).status_code == 400


def test_a_conversation_over_one_card_in_demo_mode(client):
    session = client.app.state.services.db.session()
    seed(session)
    _judging(session)
    session.commit()
    card = _judging_card(session)
    body = {"context_type": "card", "context_id": card.id}
    assert client.post("/api/conversations", json={"context_type": "card", "context_id": "nope"}).status_code == 404
    made = client.post("/api/conversations", json=body).json()["conversation"]
    assert made["context_type"] == "card" and made["context_id"] == card.id
    current = client.get("/api/conversations/current", params=body).json()
    assert current["conversation"]["id"] == made["id"] and current["messages"] == []
    chat = client.post(f"/api/conversations/{made['id']}/messages", json={"content": "别的资料怎么说？"}).json()
    assert "演示模式" in chat["message"]["content"] and chat["message"]["meta"]["context_type"] == "card"
    # the library's conversation is another one
    assert client.get("/api/conversations/current").json()["conversation"] is None
    assert client.get("/api/conversations/current", params=body).json()["messages"][0]["content"] == "别的资料怎么说？"


def test_the_library_conversation_is_answered_from_what_the_tree_and_the_items_hold(make_client):
    state = {}

    def last_user(messages):
        return next(m["content"] for m in reversed(messages) if m["role"] == "user")

    def answer(messages):
        prompt = state["prompt"] = last_user(messages)
        number = re.search(r"\[(\d+)\] 让评审比较两份输出。", prompt).group(1)
        return LLMResponse(content=f"让评审比较两份输出，而不是只给一个总分 [{number}]。模型知识补充：成本更高。")

    def by_title(messages):
        state["items"] = last_user(messages)
        return LLMResponse(content="另一篇说多个评审取多数更稳。")

    model = ScriptedLLM([tool_step("search_knowledge_base", "c1", query="LLM-as-judge"), answer, by_title])
    with make_client(model) as (client, _):
        session = client.app.state.services.db.session()
        seed(session)
        first, _second = _judging(session)
        session.commit()
        made = client.post("/api/conversations", json={}).json()["conversation"]
        chat = client.post(
            f"/api/conversations/{made['id']}/messages", json={"content": "LLM-as-judge 的原理是什么？"}
        ).json()
        assert chat["message"]["meta"]["mode"] == "live"
        assert "参考来源：" in chat["message"]["content"]
        assert model.calls[1]["tools"] is True  # the same reading tools the tutor has
        # the prompt: the statements on the tree that match, each with its article, then the question
        prompt = state["prompt"]
        where = re.escape("测评 › 方法 › 离线测评 › 判分方式 › LLM-as-judge")
        assert prompt.startswith("知识树里和问题相关的知识点（[编号] 是它出自的那篇资料）：\n")
        own = re.search(r"- \[(\d+)\] 让评审比较两份输出。（原理；" + where + r"）\n", prompt)
        other = re.search(r"- \[(\d+)\] 多个评审取多数更稳。（原理；" + where + r"）\n", prompt)
        assert own and other and own.group(1) != other.group(1)
        assert prompt.endswith("\n\n用户的问题：LLM-as-judge 的原理是什么？")
        # the number in the answer opens the article the statement comes from
        assert {row["n"]: row["item_id"] for row in chat["message"]["citations"]} == {int(own.group(1)): first.id}
        # a question that matches items by their title gets those items, numbered, before the question
        client.post(f"/api/conversations/{made['id']}/messages", json={"content": "Another take on judging 讲了什么？"})
        items = state["items"]
        head = "资料库里和问题相关的条目：\n"
        assert items.startswith(head) and "Another take on judging — " in items
        assert items.endswith("\n\n用户的问题：Another take on judging 讲了什么？")
        # a follow-up carries the earlier exchange as history (the question just asked is not repeated in it)
        history = model.calls[2]["messages"]
        assert [message["role"] for message in history] == ["system", "user", "assistant", "user"]
        assert history[3]["content"].endswith("用户的问题：Another take on judging 讲了什么？")
        assert history[0]["content"].startswith("你是这位研究者讨论 AI 与 Agent 技术的对话伙伴。这次没有指定一篇资料")


def test_the_card_conversation_is_answered_from_the_card(make_client):
    state = {}

    def answer(messages):
        state["prompt"] = prompt = messages[-1]["content"]
        state["number"] = number = re.search(r"- \[(\d+)\] 多个评审取多数更稳。", prompt).group(1)
        return LLMResponse(content=f"有两篇资料谈判分方式 [{number}]。")

    model = ScriptedLLM([answer])
    with make_client(model) as (client, _):
        session = client.app.state.services.db.session()
        seed(session)
        _first, second = _judging(session)
        session.commit()
        card = _judging_card(session)
        made = client.post("/api/conversations", json={"context_type": "card", "context_id": card.id}).json()
        chat = client.post(
            f"/api/conversations/{made['conversation']['id']}/messages", json={"content": "别的资料怎么说？"}
        ).json()
        prompt = state["prompt"]
        head = "当前讨论的卡片：测评 › 方法 › 离线测评 › 判分方式 › LLM-as-judge（共 2 条知识点）\n"
        lines = prompt.removeprefix(head).split("\n\n用户的问题：")[0].split("\n")
        # both statements of the card, each with a number of its own
        assert prompt.startswith(head) and len(lines) == 2
        assert sorted(line.split("] ", 1)[1] for line in lines) == sorted(
            ["让评审比较两份输出。（原理）", "多个评审取多数更稳。（原理）"]
        )
        assert prompt.endswith("\n\n用户的问题：别的资料怎么说？")
        assert "资料库里和问题相关的条目" not in prompt
        # the number the answer cites opens the article that statement comes from
        assert {row["n"]: row["item_id"] for row in chat["message"]["citations"]} == {int(state["number"]): second.id}


def test_a_topic_a_report_and_a_document_can_each_be_asked_about(make_client):
    state = {}

    def answer(messages):
        state["prompt"] = prompt = next(m["content"] for m in reversed(messages) if m["role"] == "user")
        return LLMResponse(content=f"材料里说了 {len(prompt)} 个字。")

    model = ScriptedLLM([answer, answer, answer])
    with make_client(model) as (client, _):
        session = client.app.state.services.db.session()
        seed(session)
        _judging(session)
        session.commit()
        card = _judging_card(session)
        topic = client.post(
            "/api/research-topics", json={"question": "怎么评 Agent 的记忆？", "why": "想选一套方法"}
        ).json()["topic"]
        topic_id = topic["id"]
        client.post(f"/api/research-topics/{topic_id}/cards", json={"node_id": card.id})
        report = Run(
            type="research",
            question="记忆评测有哪些方法？",
            depth="quick",
            status="done",
            report_md="# 报告\n\n三种方法。",
        )
        session.add(report)
        doc = KbDoc(title="Agent 评测手册", edition="第二版")
        session.add(doc)
        session.flush()
        session.add(KbDocSection(doc_id=doc.id, number="1", title="总览", text="评测先定能力清单。", sort_order=0))
        session.commit()

        # the topic: its question and why, the card it is linked to with its path, and that there is no 研究现状 yet
        made = client.post("/api/conversations", json={"context_type": "topic", "context_id": topic_id}).json()
        assert made["conversation"]["context_label"] == "怎么评 Agent 的记忆？"
        client.post(f"/api/conversations/{made['conversation']['id']}/messages", json={"content": "还缺什么？"})
        head = (
            "当前讨论的课题：怎么评 Agent 的记忆？\n为什么追它：想选一套方法\n研究现状：还没有写过。\n"
            "关联的卡片：测评 › 方法 › 离线测评 › 判分方式 › LLM-as-judge"
        )
        assert state["prompt"].startswith(head) and state["prompt"].endswith("\n\n用户的问题：还缺什么？")
        assert (
            client.get("/api/conversations/current", params={"context_type": "topic", "context_id": topic_id}).json()[
                "conversation"
            ]["context_label"]
            == "怎么评 Agent 的记忆？"
        )
        # a report: its question with how deep it was, then its text
        made = client.post("/api/conversations", json={"context_type": "report", "context_id": report.id}).json()
        client.post(f"/api/conversations/{made['conversation']['id']}/messages", json={"content": "还缺什么？"})
        day = report.created_at.isoformat()[:10]
        assert state["prompt"].startswith(
            f"当前讨论的报告，问的是：记忆评测有哪些方法？（快速研究，{day}）\n\n# 报告\n\n三种方法。"
        )
        assert state["prompt"].endswith("\n\n用户的问题：还缺什么？")
        # a document: its title and edition, its outline, then the sections with their headings
        made = client.post("/api/conversations", json={"context_type": "doc", "context_id": doc.id}).json()
        client.post(f"/api/conversations/{made['conversation']['id']}/messages", json={"content": "还缺什么？"})
        assert state["prompt"].startswith(
            "当前讨论的成稿：《Agent 评测手册》（第二版）\n目录：1 总览\n"
            "\n## 1 总览\n评测先定能力清单。\n\n用户的问题："
        )
        # 「我的」 lists the three with their names; the one nobody talked in is not there
        client.post("/api/conversations", json={"context_type": "doc", "context_id": doc.id})
        listed = client.get("/api/conversations").json()["conversations"]
        assert {(c["context_type"], c["context_label"], c["n"]) for c in listed} == {
            ("topic", "怎么评 Agent 的记忆？", 2),
            ("report", "记忆评测有哪些方法？", 2),
            ("doc", "Agent 评测手册", 2),
        }
        assert all(c["title"] == "还缺什么？" for c in listed)

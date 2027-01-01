from __future__ import annotations

import json

import httpx
import pytest

from app.base.agent import (
    AgentRunner,
    Cancelled,
    SourceRegistry,
    ToolInputError,
    ToolSpec,
    citation_numbers,
    sources_section,
    unregistered_urls,
    validate_citations,
)
from app.base.llm.base import LLMResponse
from app.base.llm.json_utils import extract_json
from app.base.llm.openai_compat import OpenAICompatibleLLM
from app.base.utils import utcnow


class _Ref:
    """Stands in for an Item in registry tests."""

    def __init__(self, item_id: str, url: str, snippet: str = ""):
        self.id, self.url, self.snippet = item_id, url, snippet
        self.title, self.source_name, self.source_type = f"title {item_id}", "src", "web"
        self.published_at = utcnow()


def test_registry_numbers_once_and_upgrades_depth():
    registry = SourceRegistry()
    item = _Ref("a", "https://x.example.com/1")
    assert registry.register(item) == 1 and registry.register(item, "fulltext") == 1
    assert registry.get(1).read_depth == "fulltext" and registry.get(2) is None
    assert registry.register(_Ref("b", "https://y.example.com/2")) == 2
    item.title = "renamed"
    registry.register(item, "snippet")
    assert registry.get(1).title == "renamed" and registry.get(1).read_depth == "fulltext"


def test_citation_numbers_expand_ranges_and_lists():
    assert citation_numbers("see [1], [2-4] and [6, 8]") == [1, 2, 3, 4, 6, 8]
    assert citation_numbers("[2026](https://x)") == []


def test_validate_citations_marks_unknown_numbers():
    registry = SourceRegistry()
    registry.register(_Ref("a", "https://x.example.com/1"))
    registry.register(_Ref("b", "https://y.example.com/2"))
    cleaned, valid, unknown = validate_citations("Fact [1]. Claim [2]. Invented [98], also [99-100].", registry)
    assert cleaned == "Fact [1]. Claim [2]. Invented [未核实], also [未核实]."
    assert valid == [1, 2] and unknown == [98, 99, 100]
    assert sources_section([1, 2], registry).startswith("## 参考来源\n\n1. title a")


def test_unregistered_urls_tolerates_links_quoted_from_a_source():
    registry = SourceRegistry()
    registry.register(_Ref("a", "https://x.example.com/1", snippet="Read more at https://quoted.example.com/paper"))
    registry.register(_Ref("b", "https://y.example.com/2?utm_source=rss"))
    report = "Links: https://x.example.com/1, https://y.example.com/2, https://quoted.example.com/paper, https://alien.example.com/zzz."
    assert unregistered_urls(report, registry) == ["https://alien.example.com/zzz"]


def _echo_tool(calls: list[str]) -> ToolSpec:
    def handler(text: str = "", **_) -> dict:
        calls.append(text)
        return {"echo": text, "len": len(text)}

    return ToolSpec("echo", "echo", {"type": "object", "properties": {"text": {"type": "string"}}}, handler)


class _Model:
    def __init__(self, responses):
        self.responses, self.sent = list(responses), []

    def chat(self, messages, *, tools=None, **_):
        import copy

        self.sent.append({"messages": copy.deepcopy(messages), "tools": tools})
        return self.responses.pop(0)

    def describe(self):
        return {"model": "test"}


def _call(call_id: str, name: str, arguments: dict | None = None):
    from app.base.llm.base import ToolCall

    return LLMResponse(content=None, tool_calls=[ToolCall(id=call_id, name=name, arguments=arguments or {})])


def test_runner_executes_tools_then_returns_the_final_answer():
    calls: list[str] = []
    tools = [_echo_tool(calls), ToolSpec("add", "add", {}, lambda a=0, b=0, **_: a + b)]
    model = _Model(
        [
            _call("c1", "echo", {"text": "hi"}),
            _call("c2", "add", {"a": 2, "b": 3}),
            LLMResponse(content="done [1]", usage={"prompt_tokens": 10, "completion_tokens": 5}),
        ]
    )
    outcome = AgentRunner(model, max_steps=5).run("system", "question", tools)
    assert outcome.final == "done [1]" and outcome.steps == 2 and outcome.tool_calls == 2
    assert calls == ["hi"]
    assert outcome.usage == {"prompt_tokens": 10, "completion_tokens": 5}
    tool_messages = [m for m in model.sent[-1]["messages"] if m["role"] == "tool"]
    assert [m["tool_call_id"] for m in tool_messages] == ["c1", "c2"]
    assert model.sent[0]["messages"][0] == {"role": "system", "content": "system"}
    assert model.sent[0]["messages"][1] == {"role": "user", "content": "question"}


def test_runner_reports_bad_calls_back_to_the_model_instead_of_crashing():
    def strict(text: str = "", **_) -> dict:
        if not text.strip():
            raise ToolInputError("参数 text 不能为空")
        return {"echo": text}

    tools = [ToolSpec("echo", "echo", {}, strict)]
    model = _Model(
        [
            _call("c1", "nope"),
            _call("c2", "echo", {"text": "   "}),
            _call("c3", "echo", {"text": 5}),
            LLMResponse(content="recovered"),
        ]
    )
    outcome = AgentRunner(model, max_steps=5).run("s", "u", tools)
    assert outcome.final == "recovered"
    replies = [m["content"] for m in model.sent[-1]["messages"] if m["role"] == "tool"]
    assert "未知工具" in replies[0] and "不能为空" in replies[1]


def test_runner_stops_calling_tools_at_the_step_budget():
    tools = [_echo_tool([])]
    model = _Model(
        [_call("c1", "echo", {"text": "x"}), _call("c2", "echo", {"text": "y"}), LLMResponse(content="forced answer")]
    )
    outcome = AgentRunner(model, max_steps=2).run("s", "u", tools)
    assert outcome.forced_stop and outcome.final == "forced answer" and outcome.steps == 2
    assert model.sent[-1]["tools"] is None
    assert any("达到上限" in str(m.get("content")) for m in model.sent[-1]["messages"] if m["role"] == "user")


def test_runner_shortens_old_tool_results_in_long_runs():
    big = "x" * 3000
    tools = [ToolSpec("big", "big", {}, lambda **_: {"data": big})]
    model = _Model([_call(f"c{i}", "big") for i in range(6)] + [LLMResponse(content="ok")])
    AgentRunner(model, max_steps=10).run("s", "u", tools)
    tool_contents = [m["content"] for m in model.sent[-1]["messages"] if m["role"] == "tool"]
    assert len(tool_contents[0]) < 1300 and "已截断" in tool_contents[0]
    assert len(tool_contents[-1]) > 3000


def test_runner_history_and_cancellation():
    import threading

    event = threading.Event()
    event.set()
    tools = [_echo_tool([])]
    model = _Model([_call("c1", "echo", {"text": "x"})])
    with pytest.raises(Cancelled):
        AgentRunner(model, cancel_event=event).run("s", "u", tools)
    model = _Model([LLMResponse(content="answer")])
    AgentRunner(model).run(
        "s",
        "u now",
        tools,
        history=[{"role": "user", "content": "before"}, {"role": "assistant", "content": "earlier"}],
    )
    assert [m["content"] for m in model.sent[-1]["messages"]] == ["s", "before", "earlier", "u now"]


def test_tool_input_error_is_the_contract_for_bad_arguments():
    with pytest.raises(ToolInputError):
        raise ToolInputError("参数 url 不能为空")


def test_openai_client_sends_a_compliant_request_and_parses_tool_calls():
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "message": {
                            "role": "assistant",
                            "content": None,
                            "tool_calls": [
                                {
                                    "id": "call_1",
                                    "type": "function",
                                    "function": {"name": "search", "arguments": "{\"query\": \"x\"}"},
                                }
                            ],
                        },
                        "finish_reason": "tool_calls",
                    }
                ],
                "usage": {"prompt_tokens": 12, "completion_tokens": 4, "total_tokens": 16},
                "model": "glm-test",
            },
        )

    llm = OpenAICompatibleLLM(
        api_key="k",
        base_url="https://chat.mock/v1/",
        model="m",
        http=httpx.Client(transport=httpx.MockTransport(handler)),
    )
    tools = [{"type": "function", "function": {"name": "search", "parameters": {"type": "object"}}}]
    response = llm.chat([{"role": "user", "content": "hi"}], tools=tools)
    body = json.loads(seen[0].content)
    assert (
        str(seen[0].url) == "https://chat.mock/v1/chat/completions" and seen[0].headers["authorization"] == "Bearer k"
    )
    assert body["model"] == "m" and body["tools"] == tools and body["tool_choice"] == "auto"
    assert response.tool_calls[0].name == "search" and response.tool_calls[0].arguments == {"query": "x"}
    assert response.tool_calls[0].id == "call_1" and response.usage["total_tokens"] == 16
    assert response.message()["tool_calls"][0]["function"]["arguments"] == '{"query": "x"}'


def test_openai_client_retries_transient_failures_and_explains_permanent_ones(monkeypatch):
    from app.base.llm.base import LLMError

    monkeypatch.setattr("app.base.llm.openai_compat.time.sleep", lambda _: None)
    statuses = iter([429, 503, 200])
    bodies = iter([{"error": {"message": "busy"}}, {}, {"choices": [{"message": {"content": "ok"}}], "usage": {}}])

    def handler(request):
        status = next(statuses)
        return httpx.Response(status, json=next(bodies), headers={"Retry-After": "1"})

    llm = OpenAICompatibleLLM(
        api_key="k",
        base_url="https://chat.mock/v1",
        model="m",
        http=httpx.Client(transport=httpx.MockTransport(handler)),
    )
    assert llm.chat([{"role": "user", "content": "x"}]).content == "ok"

    def unauthorized(request):
        return httpx.Response(401, json={"error": {"code": "1002", "message": "invalid key"}})

    llm = OpenAICompatibleLLM(
        api_key="bad",
        base_url="https://chat.mock/v1",
        model="m",
        http=httpx.Client(transport=httpx.MockTransport(unauthorized)),
    )
    with pytest.raises(LLMError, match="API Key 无效.*invalid key"):
        llm.chat([{"role": "user", "content": "x"}])


def test_openai_client_drops_json_mode_and_repairs_unparseable_output():
    seen: list[dict] = []

    def handler(request):
        body = json.loads(request.content)
        seen.append(body)
        if "response_format" in body:
            return httpx.Response(400, json={"error": {"message": "response_format unsupported"}})
        if len(seen) == 2:
            return httpx.Response(200, json={"choices": [{"message": {"content": "Sure! Here is the JSON:"}}]})
        return httpx.Response(200, json={"choices": [{"message": {"content": "```json\n{\"ok\": true}\n```"}}]})

    llm = OpenAICompatibleLLM(
        api_key="k",
        base_url="https://chat.mock/v1",
        model="m",
        http=httpx.Client(transport=httpx.MockTransport(handler)),
    )
    assert llm.complete_json("s", "u") == {"ok": True}
    # each attempt first sends JSON mode, then retries without it when the server refuses
    assert "response_format" in seen[0] and "response_format" not in seen[1]
    assert "response_format" in seen[2] and "response_format" not in seen[3]
    assert "不是合法的 JSON" in seen[3]["messages"][-1]["content"]


def test_openai_client_requires_base_url_and_model():
    from app.base.llm.base import LLMError

    with pytest.raises(LLMError, match="LLM_MODEL"):
        OpenAICompatibleLLM(api_key="k", base_url="https://chat.mock/v1", model="")
    with pytest.raises(LLMError, match="LLM_BASE_URL"):
        OpenAICompatibleLLM(api_key="k", base_url="", model="m")


def test_extract_json_handles_curly_quotes_in_strings():
    assert extract_json('{"a": "he said “hi”"}') == {"a": "he said “hi”"}


def test_openai_client_gives_up_after_a_second_timeout_without_resending_json_mode(monkeypatch):
    from app.base.llm.base import LLMTimeout

    monkeypatch.setattr("app.base.llm.openai_compat.time.sleep", lambda _: None)
    bodies = []

    def handler(request):
        bodies.append(json.loads(request.content))
        raise httpx.ReadTimeout("still thinking", request=request)

    llm = OpenAICompatibleLLM(
        api_key="k",
        base_url="https://chat.mock/v1",
        model="m",
        http=httpx.Client(transport=httpx.MockTransport(handler)),
    )
    with pytest.raises(LLMTimeout, match="超时"):
        llm.complete_json("s", "u")
    # the abandoned request may still be running on the server, so one pause and one retry is all it gets
    assert len(bodies) == 2 and all("response_format" in body for body in bodies)


def test_openai_client_resends_once_when_the_connection_drops_and_gives_up_after_the_second(monkeypatch):
    from app.base.llm.base import LLMError

    monkeypatch.setattr("app.base.llm.openai_compat.time.sleep", lambda _: None)
    answer = {"choices": [{"message": {"content": "ok"}}], "usage": {}}
    drops = [
        # a connection pooled before a sleep is closed by the server; or the network is not up yet
        httpx.RemoteProtocolError("Server disconnected without sending a response."),
        httpx.ConnectError("[Errno 8] nodename nor servname provided, or not known"),
    ]
    for drop in drops:
        for drops_allowed in (1, 99):
            calls: list[httpx.Request] = []

            def handler(request, drop=drop, calls=calls, allowed=drops_allowed):
                calls.append(request)
                if len(calls) <= allowed:
                    raise type(drop)(str(drop), request=request)
                return httpx.Response(200, json=answer)

            http = httpx.Client(transport=httpx.MockTransport(handler))
            llm = OpenAICompatibleLLM(api_key="k", base_url="https://chat.mock/v1", model="m", http=http)
            if drops_allowed == 1:
                assert llm.chat([{"role": "user", "content": "x"}]).content == "ok"
            else:
                with pytest.raises(LLMError, match="无法连接模型服务"):
                    llm.chat([{"role": "user", "content": "x"}])
            assert len(calls) == 2  # the call, and one resend: a second drop is final


def test_search_tools_are_offered_only_with_a_usable_source(services):
    from app.base.agent import ToolContext, build_tools
    from app.base.preferences import get_preferences, save_preferences
    from app.collect.prompts import describe_sources


    def offered(session):
        ctx = ToolContext(
            services=services, session=session, run_id="run", emit=lambda *_, **__: None, registry=SourceRegistry()
        )
        return {tool.name for tool in build_tools(ctx)}

    def source_list(session):
        usable = services.search.usable_groups(get_preferences(session)["enabled_providers"])
        labels = {name: provider.label for name, provider in services.search.providers.items()}
        return describe_sources(usable, labels)

    with services.db.session() as session:
        names = offered(session)
        # no web search key here: the tool is withheld and the prompt says so instead of inviting the call
        assert "web_search" not in names
        assert {"search_papers", "search_models", "scan_feeds", "read_page"} <= names
        text = source_list(session)
        assert "web_search：本次不可用" in text and "search_models：Hugging Face 模型" in text

        # switched off in the preferences: the same again, although the source is still configured
        save_preferences(session, {"enabled_providers": ["arxiv", "github", "hackernews", "feeds"]})
        session.commit()
        names = offered(session)
        assert "search_models" not in names and "search_papers" in names
        text = source_list(session)
        arxiv = services.search.providers["arxiv"].label
        assert "search_models：本次不可用" in text
        assert f"search_papers：论文索引，检索词必须是英文（{arxiv}）" in text

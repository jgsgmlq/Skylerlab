"""Canned responses for every external service the backend talks to.

Dates are computed relative to now so that time-window filters behave the same whenever the
tests run. ``MockWeb`` routes requests by host and path and records what was sent.
"""

from __future__ import annotations

import json
from collections import deque
from datetime import UTC, timedelta
from email.utils import format_datetime
from typing import Any

import httpx

from app.base.llm.base import BaseLLM, LLMResponse
from app.base.utils import utcnow


def _d(days_ago: int, hour: int = 10) -> Any:
    return (utcnow() - timedelta(days=days_ago)).replace(hour=hour, minute=0, second=0, microsecond=0)


def _iso(value: Any) -> str:
    return value.strftime("%Y-%m-%dT%H:%M:%SZ")


def _rfc(value: Any) -> str:
    return format_datetime(value.replace(tzinfo=UTC))


def build() -> dict[str, Any]:
    paper_1, paper_2, paper_old = _d(3), _d(1, 14), _d(400)
    recent, pushed = _d(2, 8), _d(0, 9)
    arxiv = f"""<?xml version="1.0" encoding="UTF-8"?>
<feed xmlns="http://www.w3.org/2005/Atom" xmlns:arxiv="http://arxiv.org/schemas/atom">
<entry><id>http://arxiv.org/abs/2401.00001v1</id><title>Agent
   Memory with Episodic Recall</title>
<summary>We present an episodic memory architecture for LLM agents that stores, compresses and retrieves experience.</summary>
<published>{_iso(paper_1)}</published><updated>{_iso(paper_1)}</updated>
<author><name>A. Author</name></author><author><name>B. Author</name></author><author><name>C. Author</name></author><author><name>D. Author</name></author>
<category term="cs.AI"/><category term="cs.CL"/><arxiv:primary_category term="cs.AI"/><arxiv:comment>12 pages</arxiv:comment></entry>
<entry><id>http://arxiv.org/abs/2401.00002v1</id><title>A Benchmark for Long-Horizon Agents</title>
<summary>We introduce a benchmark measuring whether agents can finish long tasks.</summary>
<published>{_iso(paper_2)}</published><updated>{_iso(paper_2)}</updated>
<author><name>E. Author</name></author><category term="cs.CL"/><arxiv:primary_category term="cs.CL"/></entry>
<entry><id>http://arxiv.org/abs/2301.00003v2</id><title>Old Paper on Memory</title>
<summary>Outdated work.</summary>
<published>{_iso(paper_old)}</published><updated>{_iso(paper_old)}</updated>
<author><name>F. Author</name></author><category term="cs.AI"/></entry>
</feed>"""
    return {
        "paper_1_iso": _iso(paper_1),
        "arxiv": arxiv,
        "arxiv_abs_page": "<html><head><title>[2401.00001] Agent Memory with Episodic Recall</title></head><body><blockquote class='abstract'>We present an episodic memory architecture for LLM agents.</blockquote></body></html>",
        "github_search": json.dumps(
            {
                "total_count": 1,
                "incomplete_results": False,
                "items": [
                    {
                        "full_name": "acme/agent-memory",
                        "html_url": "https://github.com/acme/agent-memory",
                        "description": "Memory for agents",
                        "created_at": _iso(recent),
                        "pushed_at": _iso(pushed),
                        "stargazers_count": 1200,
                        "forks_count": 30,
                        "language": "Python",
                        "topics": ["agents", "memory"],
                        "license": {"spdx_id": "MIT"},
                        "owner": {"login": "acme"},
                        "open_issues_count": 4,
                    }
                ],
            }
        ),
        "github_repo": json.dumps(
            {
                "full_name": "acme/agent-memory",
                "html_url": "https://github.com/acme/agent-memory",
                "description": "Memory for agents",
                "created_at": _iso(recent),
                "pushed_at": _iso(pushed),
                "stargazers_count": 1200,
                "forks_count": 30,
                "language": "Python",
                "topics": ["agents", "memory"],
                "license": {"spdx_id": "MIT"},
            }
        ),
        "github_readme": "# agent-memory\n\nA memory layer for LLM agents.\n\n## Features\n\n"
        + "\n".join(f"- feature {i}: " + "episodic storage with compression before retrieval. " * 4 for i in range(14)),
        "hf_models": json.dumps(
            [
                {
                    "id": "acme/agent-mem",
                    "likes": 50,
                    "downloads": 1000,
                    "pipeline_tag": "text-generation",
                    "createdAt": _iso(recent),
                    "tags": ["transformers", "safetensors"],
                }
            ]
        ),
        "hf_model": json.dumps(
            {
                "id": "acme/agent-mem",
                "likes": 50,
                "downloads": 1000,
                "pipeline_tag": "text-generation",
                "createdAt": _iso(recent),
            }
        ),
        "hf_card": "---\nlibrary_name: transformers\n---\n\n# agent-mem\n\nA small model fine-tuned for agent memory recall. "
        + "It remembers. " * 80,
        "hf_papers": json.dumps(
            [
                {
                    "paper": {
                        "id": "2401.00001",
                        "title": "Agent Memory with Episodic Recall",
                        "summary": "We present an episodic memory architecture for LLM agents.",
                        "publishedAt": _iso(paper_1),
                        "upvotes": 40,
                        "authors": [{"name": "A. Author"}],
                    },
                    "numModels": 2,
                }
            ]
        ),
        "hn": json.dumps(
            {
                "hits": [
                    {
                        "title": "Agent memory that works",
                        "url": "https://blog.example.com/agent-memory?utm_source=hn",
                        "points": 300,
                        "num_comments": 80,
                        "created_at": _iso(paper_2),
                        "objectID": "42",
                        "author": "alice",
                    },
                    {
                        "title": "Ask HN: Best agent memory?",
                        "url": None,
                        "points": 12,
                        "num_comments": 5,
                        "created_at": _iso(paper_2),
                        "objectID": "43",
                        "story_text": "<p>Which memory?</p>",
                    },
                ],
                "nbHits": 2,
            }
        ),
        "rss": f"""<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0"><channel><title>Example AI Blog</title><link>https://blog.example.com</link>
<item><title>Introducing Example Model 3</title><link>https://blog.example.com/introducing-example-3?utm_source=rss</link>
<description><![CDATA[<p>We are releasing <b>Example Model 3</b>, our most capable model.</p>]]></description>
<pubDate>{_rfc(recent)}</pubDate><dc:creator xmlns:dc="http://purl.org/dc/elements/1.1/">Team</dc:creator></item>
<item><title>Old post</title><link>https://blog.example.com/old</link><description>old</description><pubDate>{_rfc(paper_old)}</pubDate></item>
</channel></rss>""",
        "article": f"""<!doctype html><html><head><title>Agent memory that works – Example Blog</title>
<meta property="article:published_time" content="{_iso(paper_2)}"><meta name="author" content="Bob Writer"></head>
<body><nav>Home About Contact</nav><header>Example Blog</header>
<article><h1>Agent memory that works</h1>
<p>{" ".join(["Agents need memory that survives across sessions."] * 30)}</p>
<script>track();</script>
<h2>Design</h2><p>{" ".join(["The store is episodic and compressed before retrieval."] * 30)}</p>
<pre>memory.write(event)</pre></article>
<footer>© Example</footer></body></html>""",
        "tavily": json.dumps(
            {
                "query": "agent memory",
                "results": [
                    {
                        "title": "Agent memory explained",
                        "url": "https://news.example.com/agent-memory-explained",
                        "content": "A reporter explains agent memory.",
                        "score": 0.9,
                        "published_date": _rfc(paper_1),
                    },
                    {
                        "title": "No date",
                        "url": "https://news.example.com/no-date",
                        "content": "x",
                        "score": 0.5,
                        "published_date": None,
                    },
                ],
                "response_time": 1.2,
            }
        ),
        "zhipu": json.dumps(
            {
                "id": "1",
                "created": 1,
                "request_id": "r",
                "search_result": [
                    {
                        "title": "智能体记忆实践",
                        "link": "https://zhuanlan.example.com/p/1",
                        "content": "介绍智能体记忆的实践。",
                        "media": "示例专栏",
                        "icon": "",
                        "refer": "ref_1",
                        "publish_date": paper_1.strftime("%Y-%m-%d %H:%M"),
                    },
                ],
            }
        ),
    }


def analysis_data(**fields: Any) -> dict[str, Any]:
    """An analysis as ``services.analysis.normalize_entry`` writes one: every field there, filled plainly. A
    test says what it is about with keyword arguments. (The item pages answer with the stored record as it is,
    so one written any other way is not what a page may read.)"""
    data: dict[str, Any] = {
        "title_zh": "",
        "summary": "",
        "kind": "blog",
        "source_nature": "community",
        "key_points": [],
        "evidence": {"facts": [], "opinions": [], "community": []},
        "popularity": {"level": 3, "evidence": ""},
        "technical": {"level": 3, "rationale": ""},
        "relevance": {"level": 3, "reason": ""},
        "ai_analysis": "",
        "flags": [],
        "follow_ups": [],
        "topics": [],
        "relations": [],
        "confidence": "medium",
    }
    data.update(fields)
    return data


class MockWeb:
    """Routes every outbound request to canned data and keeps a log of what was sent."""

    def __init__(self) -> None:
        self.data = build()
        self.requests: list[httpx.Request] = []
        self.chat: deque[tuple[int, dict[str, Any]]] = deque()
        self.chat_requests: list[dict[str, Any]] = []
        self.fail_hosts: set[str] = set()

    def client(self) -> httpx.Client:
        return httpx.Client(transport=httpx.MockTransport(self.handler), timeout=5)

    @staticmethod
    def resolver(host: str, _port: None) -> list:
        """Name lookup for the tests: public address for any name, loopback stays loopback."""
        import socket

        address = "127.0.0.1" if host == "localhost" else "93.184.216.34"
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (address, 443))]

    @staticmethod
    def _zhipu_mcp(request: httpx.Request, data: dict[str, Any]) -> httpx.Response:
        """The Coding Plan search service: an SSE reply to every POST, the rows as a JSON string in a string."""
        message = json.loads(request.content)
        stream = {"content-type": "text/event-stream;charset=UTF-8"}
        if request.headers.get("authorization") != "Bearer zp-key":
            return httpx.Response(401, text="unauthorized")
        if message["method"] == "initialize":
            body = {"jsonrpc": "2.0", "id": 1, "result": {"protocolVersion": "2024-11-05"}}
            return httpx.Response(
                200, text=f"data: {json.dumps(body)}\n\n", headers={**stream, "mcp-session-id": "s-1"}
            )
        if message["method"] == "notifications/initialized":
            return httpx.Response(202)
        if request.headers.get("mcp-session-id") != "s-1":
            return httpx.Response(404, text="session not found")
        if message["params"]["name"] != "web_search_prime":
            error = {"jsonrpc": "2.0", "id": 2, "error": {"code": -32603, "message": "Tool not found"}}
            return httpx.Response(200, text=f"data: {json.dumps(error)}\n\n", headers=stream)
        rows = json.loads(data["zhipu"])["search_result"]
        result = {
            "jsonrpc": "2.0",
            "id": 2,
            "result": {"content": [{"type": "text", "text": json.dumps(rows)}], "isError": False},
        }
        return httpx.Response(200, text=f"data: {json.dumps(result)}\n\n", headers=stream)

    def sent(self, host: str) -> list[httpx.Request]:
        return [request for request in self.requests if request.url.host == host]

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        host, path, data = request.url.host, request.url.path, self.data
        if host in self.fail_hosts:
            raise httpx.ConnectTimeout(f"blocked {host}", request=request)
        if host == "chat.mock":
            self.chat_requests.append(json.loads(request.content))
            if not self.chat:
                return httpx.Response(500, json={"error": {"message": "no scripted chat response"}})
            status, body = self.chat.popleft()
            return httpx.Response(status, json=body)
        if host == "api.openalex.org":
            # OpenAlex is asked by arXiv id: a test puts the papers it knows under ``openalex``
            arxiv = path.rsplit("/", 1)[-1].removeprefix("arXiv.")
            record = data.get("openalex", {}).get(arxiv)
            return httpx.Response(200, json=record) if record else httpx.Response(404, text="not found")
        if host == "export.arxiv.org" and path == "/api/query":
            return httpx.Response(200, content=data["arxiv"].encode(), headers={"content-type": "application/atom+xml"})
        if host == "arxiv.org" and path.startswith("/html/"):
            return httpx.Response(404, text="no HTML version")
        if host == "arxiv.org" and path.startswith("/abs/"):
            return httpx.Response(200, text=data["arxiv_abs_page"], headers={"content-type": "text/html"})
        if host == "api.github.com" and path == "/search/repositories":
            return httpx.Response(200, json=json.loads(data["github_search"]))
        if host == "api.github.com" and path == "/repos/acme/agent-memory":
            return httpx.Response(200, json=json.loads(data["github_repo"]))
        if host == "api.github.com" and path == "/repos/acme/agent-memory/readme":
            return httpx.Response(200, text=data["github_readme"])
        if host == "huggingface.co" and path == "/api/models":
            return httpx.Response(200, json=json.loads(data["hf_models"]))
        if host == "huggingface.co" and path == "/api/papers/search":
            return httpx.Response(200, text=data["hf_papers"], headers={"content-type": "application/json"})
        if host == "huggingface.co" and path == "/api/models/acme/agent-mem":
            return httpx.Response(200, text=data["hf_model"], headers={"content-type": "application/json"})
        if host == "huggingface.co" and path == "/acme/agent-mem/raw/main/README.md":
            return httpx.Response(200, text=data["hf_card"])
        if host == "huggingface.co" and path == "/blog/swarms":
            return httpx.Response(200, text=data["article"], headers={"content-type": "text/html"})
        if host == "hn.algolia.com":
            return httpx.Response(200, text=data["hn"], headers={"content-type": "application/json"})
        if host == "blog.example.com" and path == "/feed.xml":
            return httpx.Response(200, text=data["rss"], headers={"content-type": "application/rss+xml"})
        if host == "blog.example.com" and path == "/agent-memory":
            return httpx.Response(200, text=data["article"], headers={"content-type": "text/html; charset=utf-8"})
        if host == "blog.example.com" and path.startswith("/introducing-example-3"):
            body = (
                "<html><head><title>Introducing Example Model 3</title></head><body><article><h1>Introducing Example Model 3</h1><p>"
                + "Example Model 3 is our most capable model yet. " * 40
                + "</p></article></body></html>"
            )
            return httpx.Response(200, text=body, headers={"content-type": "text/html; charset=utf-8"})
        if host == "api.tavily.com" and path == "/search":
            if request.headers.get("authorization") == "Bearer tvly-spent":
                return httpx.Response(432, json={"detail": {"error": "usage limit exceeded"}})
            return httpx.Response(200, text=data["tavily"], headers={"content-type": "application/json"})
        if host == "open.bigmodel.cn" and path == "/api/mcp/web_search_prime/mcp":
            return self._zhipu_mcp(request, data)
        if host == "blocked.example.com":
            return httpx.Response(403, text="forbidden")
        if host == "pdf.example.com":
            return httpx.Response(200, content=b"%PDF-1.4", headers={"content-type": "application/pdf"})
        # A test puts a page it wants read under ``pages``, by host and path
        page = data.get("pages", {}).get(f"{host}{path}")
        if page is not None:
            return httpx.Response(200, text=page, headers={"content-type": "text/html; charset=utf-8"})
        return httpx.Response(404, text=f"not mocked: {host}{path}")


class ScriptedLLM(BaseLLM):
    """Replays prepared responses. A step may be a callable receiving the conversation so the
    fake can react to real tool output the way a model would."""

    def __init__(self, steps: list[Any]):
        self.steps = list(steps)
        self.calls: list[dict[str, Any]] = []
        # Whether an extraction prompt (knowledge/extract.py) takes a step like every other call. A test that is not
        # about the knowledge layer leaves this off: its runs extract from an unknown number of articles.
        self.script_extraction = False
        # The same for the round of tidying that follows every scan (filing, leads, split and cleanup proposals):
        # off, those prompts are answered with an empty result and take no step.
        self.script_tidy = False
        # The same for the 过时 check that follows an extraction (knowledge/stale.py, mark_stale).
        self.script_stale = False
        # The same for the article of the daily brief (pipeline/brief.py): off, an issue has no article, as when
        # the model could not write one.
        self.script_article = False

    # The user prompt of each call the round of tidying makes, by a line only it has, and the key of its answer
    TIDY_PROMPTS = {
        "要归位的卡片：\n": "cards",
        "要归位的实践案例：\n": "cases",
        "分类和它下面的卡片：\n": "leads",
        "卡片太多的分类：\n": "splits",
        "分类和它的子类：\n": "issues",
    }
    STALE_PROMPT = "已有的知识点（id：陈述）：\n"  # a line only the 过时 check has
    ARTICLE_PROMPT = "这一期的简报材料：\n"  # a line only the article of the daily brief has

    def chat(
        self, messages, *, tools=None, json_mode=False, temperature=None, max_tokens=None, extra_body=None
    ) -> LLMResponse:
        import copy

        # Such a call is not recorded either: a test counts the calls it scripted.
        prompt = messages[-1]["content"]
        if not self.script_tidy:
            for mark, key in self.TIDY_PROMPTS.items():
                if mark in prompt:
                    return LLMResponse(content=json.dumps({key: []}))
        if not self.script_stale and self.STALE_PROMPT in prompt:
            return LLMResponse(content='{"stale": []}')
        if not self.script_article and self.ARTICLE_PROMPT in prompt:
            return LLMResponse(content="{}")
        if not self.script_extraction and "\n一手文章：\n" in prompt:
            return self._nothing_to_keep(messages)
        self.calls.append({"messages": copy.deepcopy(messages), "tools": bool(tools), "json_mode": json_mode})
        if not self.steps:
            return self._nothing_to_keep(messages)
        step = self.steps.pop(0)
        return step(messages) if callable(step) else step

    @staticmethod
    def _nothing_to_keep(messages: list[dict[str, Any]]) -> LLMResponse:
        """Beyond its steps, the only call worth answering is the knowledge layer's extraction prompt
        (knowledge/extract.py): it gets an article with nothing worth keeping, so a test stays about its own steps."""
        prompt = messages[-1]["content"]
        if "\n一手文章：\n" in prompt:
            return LLMResponse(content='{"concepts": [], "practice": null}')
        return LLMResponse(content="[]")

    def describe(self) -> dict[str, Any]:
        return {"mode": "live", "provider": "scripted", "model": "scripted-model", "base_url": "https://chat.mock/v1"}


def tool_step(name: str, call_id: str, **arguments: Any) -> LLMResponse:
    from app.base.llm.base import ToolCall

    return LLMResponse(
        content=None,
        tool_calls=[ToolCall(id=call_id, name=name, arguments=arguments)],
        usage={"prompt_tokens": 100, "completion_tokens": 20},
    )


def tool_results(messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Parsed content of every tool message in the conversation."""
    return [json.loads(message["content"]) for message in messages if message.get("role") == "tool"]

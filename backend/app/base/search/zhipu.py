"""Zhipu Web Search through the MCP service that comes with a GLM Coding Plan.

A Coding Plan key has no balance on the pay-per-call search API (``/api/paas/v4/web_search`` answers
「无可用资源包」); its search is the plan's own MCP service, called here as JSON-RPC over HTTP.
The service answers an SSE stream even to a POST, names its tool ``web_search_prime`` (the documentation
says ``webSearchPrime``, which it rejects), and returns the result as a JSON string inside a JSON string.
It holds no dates, and it does not honour ``search_domain_filter``, so a caller that needs one site
checks the address of every result itself."""

from __future__ import annotations

import json
import threading
from typing import Any

import httpx

from app.base.search.base import ProviderError, SearchHit, SearchProvider, SearchQuery
from app.base.utils import host_of, squash_ws

_RECENCY = {"day": "oneDay", "week": "oneWeek", "month": "oneMonth", "year": "oneYear"}
_TOOL = "web_search_prime"
_HEADERS = {"Content-Type": "application/json", "Accept": "application/json, text/event-stream"}


def _last_event(response: httpx.Response) -> dict[str, Any] | None:
    """The JSON-RPC message of an SSE response: the last ``data:`` line, or the body when it is plain JSON."""
    lines = [line[5:].strip() for line in response.text.splitlines() if line.startswith("data:")]
    bodies = [line for line in lines if line] or [response.text.strip()]
    if not bodies or not bodies[-1]:
        return None
    try:
        data = json.loads(bodies[-1])
    except ValueError as exc:
        raise ProviderError("智谱 Web Search", "返回了无法解析的数据") from exc
    if not isinstance(data, dict):
        raise ProviderError("智谱 Web Search", "返回了无法识别的数据结构")
    return data


def _rows(message: dict[str, Any]) -> list[dict[str, Any]]:
    """The rows of a ``tools/call`` reply: the tool's text is a JSON array written as a JSON string."""
    error = message.get("error")
    if error:
        raise ProviderError("智谱 Web Search", str((error or {}).get("message") or "搜索服务返回错误"))
    result = message.get("result") or {}
    if result.get("isError"):
        raise ProviderError("智谱 Web Search", "搜索服务报告工具调用失败")
    blocks = [block for block in result.get("content") or [] if block.get("type") == "text"]
    try:
        rows = json.loads(blocks[0].get("text", "[]")) if blocks else []
        if isinstance(rows, str):
            rows = json.loads(rows)
    except ValueError as exc:
        raise ProviderError("智谱 Web Search", "返回了无法解析的搜索结果") from exc
    return [row for row in rows if isinstance(row, dict)] if isinstance(rows, list) else []


class ZhipuSearchProvider(SearchProvider):
    name = "zhipu_search"
    label = "智谱 Web Search"
    kind = "web"
    requires_key = True
    notes = "GLM 编程套餐自带的联网搜索，中文网页覆盖较好；不能按域名定向，结果不带日期"
    check_query = "人工智能"
    endpoint = "https://open.bigmodel.cn/api/mcp/web_search_prime/mcp"

    def __init__(self, http: httpx.Client, api_key: str | None, engine: str = ""):
        super().__init__(http)
        self.api_key = (api_key or "").strip()
        self.engine = engine  # kept for the configuration; the MCP service chooses its own
        self._session_id: str | None = None
        self._lock = threading.Lock()

    def is_configured(self) -> bool:
        return bool(self.api_key)

    # -- transport -----------------------------------------------------------------------
    def _post(self, message: dict[str, Any], *, session: bool = True) -> tuple[httpx.Response, dict[str, Any] | None]:
        headers = {**_HEADERS, "Authorization": f"Bearer {self.api_key}"}
        if session and self._session_id:
            headers["Mcp-Session-Id"] = self._session_id
        try:
            response = self.http.post(self.endpoint, json=message, headers=headers)
        except httpx.TimeoutException as exc:
            raise ProviderError(self.label, "请求超时") from exc
        except httpx.HTTPError as exc:
            raise ProviderError(self.label, f"无法连接（{exc.__class__.__name__}）") from exc
        hint = {
            401: "API Key 无效或未授权",
            403: "API Key 没有权限",
            429: "请求过于频繁，或套餐的联网搜索额度已用完",
        }.get(response.status_code)
        if hint:
            detail = (
                ((_last_event(response) or {}).get("error") or {}).get("message") if response.text.strip() else None
            )
            raise ProviderError(self.label, f"{hint}（{detail}）" if detail else hint)
        if response.status_code >= 400:
            raise ProviderError(self.label, f"返回 HTTP {response.status_code}")
        return response, _last_event(response) if response.text.strip() else None

    def _open_session(self) -> None:
        """One session per client. It is opened on first use and again when the server forgets it."""
        with self._lock:
            self._session_id = None
            message = {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {
                    "protocolVersion": "2024-11-05",
                    "capabilities": {},
                    "clientInfo": {"name": "hub", "version": "0.1"},
                },
            }
            response, reply = self._post(message, session=False)
            if reply is None or "result" not in reply:
                raise ProviderError(self.label, "搜索服务没有完成初始化")
            self._session_id = response.headers.get("mcp-session-id")
            self._post({"jsonrpc": "2.0", "method": "notifications/initialized"})

    def _call(self, name: str, arguments: dict[str, Any]) -> list[dict[str, Any]]:
        if not self._session_id:
            self._open_session()
        reply = None
        for attempt in (1, 2):
            _, reply = self._post(
                {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": name, "arguments": arguments}}
            )
            if reply is not None or attempt == 2:
                break
            self._open_session()  # an empty reply is a session the server no longer knows
        return _rows(reply or {})

    # -- search ----------------------------------------------------------------------------
    def search(self, query: SearchQuery) -> list[SearchHit]:
        arguments: dict[str, Any] = {
            "search_query": squash_ws(query.query)[:70],
            "search_recency_filter": _RECENCY.get(query.time_range or "", "noLimit"),
            "content_size": "medium",
        }
        if query.domains:
            arguments["search_domain_filter"] = query.domains[0]  # sent as documented; not relied on
        hits: list[SearchHit] = []
        for item in self._call(_TOOL, arguments)[: max(query.max_results, 10)]:
            url = item.get("link") or item.get("url") or ""
            if not url:
                continue
            hits.append(
                SearchHit(
                    title=squash_ws(item.get("title") or ""),
                    url=url,
                    snippet=squash_ws(item.get("content") or "")[:4000],
                    source_name=item.get("media") or host_of(url),
                    source_type="web",
                    provider=self.name,
                )
            )
        return hits

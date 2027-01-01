"""OpenAI-compatible chat client. Works with GLM and any provider exposing ``/chat/completions``."""

from __future__ import annotations

import json
import logging
import time
from typing import Any

import httpx

from app.base.llm.base import BaseLLM, LLMError, LLMResponse, LLMTimeout, ToolCall
from app.base.llm.json_utils import extract_json
from app.base.utils import new_id, truncate

logger = logging.getLogger(__name__)

_RETRYABLE = {429, 500, 502, 503, 504}
# How long to wait before the single retry after a timeout, so the abandoned request can finish server-side.
AFTER_TIMEOUT = 20.0
# What a dropped connection raises: one pooled before a sleep is dead after it, and a network interface that is
# coming up refuses to connect. Nothing came back, so a resend is safe. AFTER_DROP waits for the interface.
_DROPPED = (httpx.NetworkError, httpx.RemoteProtocolError, httpx.ProxyError)
AFTER_DROP = 1.5
_HINTS = {
    400: "请求被拒绝",
    401: "API Key 无效或未授权",
    403: "API Key 没有访问该模型或接口的权限",
    404: "接口地址或模型名称不正确",
    429: "请求过于频繁或额度不足",
}


def _detail(response: httpx.Response) -> str:
    try:
        body = response.json()
    except ValueError:
        return truncate(response.text, 300)
    error = body.get("error", body) if isinstance(body, dict) else body
    if isinstance(error, dict):
        return truncate(str(error.get("message") or error.get("msg") or error.get("detail") or ""), 300)
    return truncate(str(error), 300)


def _describe(response: httpx.Response) -> str:
    hint = _HINTS.get(response.status_code, f"模型服务返回 HTTP {response.status_code}")
    detail = _detail(response)
    return f"{hint}（{detail}）" if detail else hint


def _parse_arguments(raw: Any) -> dict[str, Any]:
    if isinstance(raw, dict):
        return raw
    if raw is None or raw == "":
        return {}
    try:
        value = json.loads(raw)
    except (ValueError, TypeError):
        value = extract_json(str(raw))
    if isinstance(value, dict):
        return value
    return {"__invalid__": truncate(str(raw), 300)}


def thinking_option(provider_key: str, on: bool) -> dict[str, Any]:
    """What asks GLM to think before answering, or not. Other providers get nothing they might refuse; it goes
    into a call as ``extra_body``."""
    if not provider_key.startswith("glm"):
        return {}
    return {"thinking": {"type": "enabled" if on else "disabled"}}


class OpenAICompatibleLLM(BaseLLM):
    def __init__(
        self,
        *,
        api_key: str | None,
        base_url: str,
        model: str,
        temperature: float = 0.6,
        timeout: float = 240.0,
        max_tokens: int | None = None,
        extra_body: dict[str, Any] | None = None,
        http: httpx.Client | None = None,
        provider: str = "custom",
    ):
        if not base_url:
            raise LLMError("缺少模型接口地址（LLM_BASE_URL）")
        if not model:
            raise LLMError("缺少模型名称（LLM_MODEL）")
        self.api_key = (api_key or "").strip()
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.temperature = temperature
        self.max_tokens = max_tokens
        self.extra_body = dict(extra_body or {})
        self.provider = provider
        self._owns_http = http is None
        self.http = http or httpx.Client(timeout=httpx.Timeout(timeout, connect=15.0))

    def close(self) -> None:
        if self._owns_http:
            self.http.close()

    def describe(self) -> dict[str, Any]:
        return {
            "mode": "live",
            "provider": self.provider,
            "model": self.model,
            "base_url": self.base_url,
        }

    def chat(
        self,
        messages: list[dict[str, Any]],
        *,
        tools: list[dict[str, Any]] | None = None,
        json_mode: bool = False,
        temperature: float | None = None,
        max_tokens: int | None = None,
        extra_body: dict[str, Any] | None = None,
    ) -> LLMResponse:
        payload: dict[str, Any] = {"model": self.model, "messages": messages}
        if temperature is None:
            temperature = self.temperature
        if temperature is not None:
            payload["temperature"] = temperature
        if max_tokens or self.max_tokens:
            payload["max_tokens"] = max_tokens or self.max_tokens
        if tools:
            payload["tools"] = tools
            payload["tool_choice"] = "auto"
        if json_mode:
            payload["response_format"] = {"type": "json_object"}
        payload.update(self.extra_body)
        payload.update(extra_body or {})  # what one call asks for on top of the client's own settings

        try:
            data = self._post(payload)
        except LLMTimeout:
            raise
        except LLMError:
            if json_mode and "response_format" in payload:
                # Some compatible servers reject JSON mode; the parser copes without it.
                payload.pop("response_format")
                data = self._post(payload)
            else:
                raise
        try:
            choice = data["choices"][0]
            message = choice.get("message") or {}
            tool_calls = [
                ToolCall(
                    id=call.get("id") or new_id(),
                    name=(call.get("function") or {}).get("name", ""),
                    arguments=_parse_arguments((call.get("function") or {}).get("arguments")),
                )
                for call in message.get("tool_calls") or []
            ]
        except (KeyError, IndexError, TypeError, AttributeError) as exc:
            raise LLMError(
                f"模型返回了无法识别的响应结构：{truncate(json.dumps(data, ensure_ascii=False), 200)}"
            ) from exc
        return LLMResponse(
            content=message.get("content"),
            tool_calls=tool_calls,
            usage=data.get("usage") or {},
            finish_reason=choice.get("finish_reason"),
            model=data.get("model") or self.model,
        )

    def _post(self, payload: dict[str, Any]) -> dict[str, Any]:
        headers = {"Authorization": f"Bearer {self.api_key}"} if self.api_key else {}
        last_error = "模型服务暂时不可用"
        for attempt in range(3):
            try:
                response = self.http.post(f"{self.base_url}/chat/completions", json=payload, headers=headers)
            except httpx.TimeoutException as exc:
                # The server may still be generating after the client gives up, and an immediate resend
                # competes with it for the account's concurrency. A timeout gets one pause and one retry.
                if attempt >= 1:
                    raise LLMTimeout("模型服务响应超时") from exc
                logger.warning("model call timed out, retrying once in %.0fs", AFTER_TIMEOUT)
                time.sleep(AFTER_TIMEOUT)
                continue
            except _DROPPED as exc:
                # Nothing came back, so the request is sent once more on a new connection.
                if attempt >= 1:
                    raise LLMError(f"无法连接模型服务：{exc}") from exc
                logger.warning("model connection dropped (%s), resending once", type(exc).__name__)
                time.sleep(AFTER_DROP)
                continue
            except httpx.HTTPError as exc:
                raise LLMError(f"无法连接模型服务：{exc}") from exc
            if response.status_code < 400:
                return response.json()
            last_error = _describe(response)
            if response.status_code not in _RETRYABLE:
                raise LLMError(last_error)
            retry_after = response.headers.get("Retry-After")
            delay = min(float(retry_after), 20.0) if retry_after and retry_after.isdigit() else 1.5 * (2**attempt)
            logger.warning("model call failed (%s), retry %d/2 in %.1fs", last_error, attempt + 1, delay)
            time.sleep(delay)
        raise LLMError(last_error)

    def check(self) -> dict[str, Any]:
        """Minimal round trip used by the "test connection" action."""
        started = time.time()
        try:
            response = self.chat(
                [{"role": "user", "content": "只回复两个字母：OK"}],
                max_tokens=512,
                temperature=0,
            )
        except LLMError as exc:
            return {"ok": False, "error": str(exc)}
        return {
            "ok": True,
            "latency_ms": int((time.time() - started) * 1000),
            "reply": truncate((response.content or "").strip(), 40),
            "model": response.model,
        }

    def list_models(self) -> list[str]:
        headers = {"Authorization": f"Bearer {self.api_key}"} if self.api_key else {}
        try:
            response = self.http.get(f"{self.base_url}/models", headers=headers)
        except httpx.HTTPError as exc:
            raise LLMError(f"无法连接模型服务：{exc}") from exc
        if response.status_code >= 400:
            raise LLMError(_describe(response))
        try:
            return [m.get("id", "") for m in response.json().get("data", []) if m.get("id")]
        except (ValueError, AttributeError):
            return []


class DemoLLM(BaseLLM):
    """Stands in when no key is configured. It has no language ability, so services take their
    explicitly labelled demo path instead of calling it."""

    is_demo = True

    def chat(
        self, messages, *, tools=None, json_mode=False, temperature=None, max_tokens=None, extra_body=None
    ) -> LLMResponse:
        raise LLMError("演示模式：未配置模型 API Key")

    def describe(self) -> dict[str, Any]:
        return {"mode": "demo", "provider": "demo", "model": None, "base_url": None}

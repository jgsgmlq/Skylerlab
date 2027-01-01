"""Provider-neutral chat interface used by every service."""

from __future__ import annotations

import json
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any

from app.base.llm.json_utils import extract_json


@dataclass
class ToolCall:
    id: str
    name: str
    arguments: dict


@dataclass
class LLMResponse:
    content: str | None
    tool_calls: list[ToolCall] = field(default_factory=list)
    usage: dict = field(default_factory=dict)
    finish_reason: str | None = None
    model: str | None = None

    def message(self) -> dict[str, Any]:
        """The response as an assistant message that can be appended to the conversation."""
        message: dict[str, Any] = {"role": "assistant", "content": self.content or ""}
        if self.tool_calls:
            message["tool_calls"] = [
                {
                    "id": call.id,
                    "type": "function",
                    "function": {
                        "name": call.name,
                        "arguments": json.dumps(call.arguments, ensure_ascii=False),
                    },
                }
                for call in self.tool_calls
            ]
        return message


class LLMError(Exception):
    """The model could not be reached, or returned something no caller can use."""


class LLMTimeout(LLMError):
    """The model did not answer within the configured wait. The server may still be generating."""


class BaseLLM(ABC):
    is_demo = False

    def close(self) -> None:  # noqa: B027 -- optional hook: the default holds nothing to release
        """Release what the client holds. Overriding it is optional."""

    @abstractmethod
    def chat(
        self,
        messages: list[dict[str, Any]],
        *,
        tools: list[dict[str, Any]] | None = None,
        json_mode: bool = False,
        temperature: float | None = None,
        max_tokens: int | None = None,
    ) -> LLMResponse: ...

    @abstractmethod
    def describe(self) -> dict[str, Any]: ...

    def complete_text(self, system: str, user: str, **kwargs: Any) -> str:
        response = self.chat([{"role": "system", "content": system}, {"role": "user", "content": user}], **kwargs)
        return (response.content or "").strip()

    def complete_json(self, system: str, user: str, **kwargs: Any) -> Any:
        """Ask for JSON; if the reply is not parseable, give the model one chance to fix it."""
        messages: list[dict[str, Any]] = [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ]
        response = self.chat(messages, json_mode=True, **kwargs)
        value = extract_json(response.content)
        if value is None and response.finish_reason == "length" and not (response.content or "").strip():
            # cut off by the output limit: asking the same way again would cost the same again
            raise LLMError("模型的回答被输出上限截断了，没有给出 JSON")
        if value is None:
            messages.append(response.message())
            messages.append(
                {
                    "role": "user",
                    "content": "上面的输出不是合法的 JSON。只输出一个合法的 JSON 对象，不要加说明或代码围栏。",
                }
            )
            response = self.chat(messages, json_mode=True, **kwargs)
            value = extract_json(response.content)
        if value is None:
            raise LLMError("模型没有返回可解析的 JSON")
        return value

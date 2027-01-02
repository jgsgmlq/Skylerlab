"""The agent runtime: a tool-calling loop with citations whose sources are registered, and the context the tools
get. The tools themselves are not here: they read the library and the tree, so the research domain defines them
(``app/research/tools.py``) and ``build_tools`` hands them out through the ``AGENT_TOOLS`` registry (ADR 0014).

The loop only decides *when to stop* (final answer, step budget, time budget, cancellation).
Which tools are called, in what order and how often is left to the model. Every document the
model sees is registered with a stable citation number, so citations in the final text can be
checked against what was actually retrieved.
"""

from __future__ import annotations

import json
import logging
import re
import time
from collections import defaultdict
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.base.llm import LLMError
from app.base.registry import AGENT_TOOLS
from app.base.utils import iso, normalize_url, truncate
from app.models import Item

logger = logging.getLogger(__name__)

_DEPTH_RANK = {"snippet": 0, "kb": 1, "fulltext": 2}
_DEPTH_LABEL = {"snippet": "仅搜索摘要", "kb": "知识库条目", "fulltext": "已读全文"}
_CITE = re.compile(r"\[(\d{1,3}(?:\s*[-–,，、]\s*\d{1,3})*)\]")
_URL = re.compile(r"https?://[^\s)<>\]\"'，。；、]+")


class ToolInputError(Exception):
    """The model called a tool with unusable arguments; the message goes back to the model."""


@dataclass
class ToolSpec:
    name: str
    description: str
    parameters: dict[str, Any]
    handler: Callable[..., Any]

    def to_openai(self) -> dict[str, Any]:
        return {
            "type": "function",
            "function": {"name": self.name, "description": self.description, "parameters": self.parameters},
        }


# -- citations -------------------------------------------------------------------
@dataclass
class SourceRef:
    n: int
    item_id: str
    title: str
    url: str
    source_name: str
    source_type: str
    published_at: str | None
    snippet: str
    read_depth: str = "snippet"

    def to_dict(self) -> dict[str, Any]:
        return {
            "n": self.n,
            "item_id": self.item_id,
            "title": self.title,
            "url": self.url,
            "source_name": self.source_name,
            "source_type": self.source_type,
            "published_at": self.published_at,
            "snippet": self.snippet,
            "read_depth": self.read_depth,
        }


class SourceRegistry:
    """One numbered list per run of every document shown to the model."""

    def __init__(self) -> None:
        self._refs: list[SourceRef] = []
        self._index: dict[str, int] = {}

    def register(self, item: Item, read_depth: str = "snippet") -> int:
        number = self._index.get(item.id)
        if number is None:
            number = len(self._refs) + 1
            self._refs.append(
                SourceRef(
                    n=number,
                    item_id=item.id,
                    title=item.title,
                    url=item.url,
                    source_name=item.source_name,
                    source_type=item.source_type,
                    published_at=iso(item.published_at),
                    snippet=truncate(item.snippet, 300),
                    read_depth=read_depth,
                )
            )
            self._index[item.id] = number
        else:
            ref = self._refs[number - 1]
            ref.title, ref.url = item.title, item.url  # may have been upgraded to a first-hand address
            if _DEPTH_RANK.get(read_depth, 0) > _DEPTH_RANK.get(ref.read_depth, 0):
                ref.read_depth = read_depth
        return number

    @classmethod
    def restored(cls, rows: list[dict[str, Any]]) -> SourceRegistry:
        """The registry as a finished run stored its ``sources``, so a call made for that run later hands out
        the numbers it had, and new ones only after them."""
        registry = cls()
        for row in rows:
            item_id = str(row.get("item_id") or "")
            registry._index[item_id] = len(registry._refs) + 1
            registry._refs.append(
                SourceRef(
                    n=len(registry._refs) + 1,
                    item_id=item_id,
                    title=str(row.get("title") or ""),
                    url=str(row.get("url") or ""),
                    source_name=str(row.get("source_name") or ""),
                    source_type=str(row.get("source_type") or ""),
                    published_at=row.get("published_at"),
                    snippet=str(row.get("snippet") or ""),
                    read_depth=row.get("read_depth") or "snippet",
                )
            )
        return registry

    def get(self, number: int) -> SourceRef | None:
        return self._refs[number - 1] if 0 < number <= len(self._refs) else None

    @property
    def refs(self) -> list[SourceRef]:
        return list(self._refs)

    def to_list(self) -> list[dict[str, Any]]:
        return [ref.to_dict() for ref in self._refs]

    def describe(self, session: Session) -> list[dict[str, Any]]:
        """The same list with each item's numeric signals attached, for output ordered by attention."""
        ids = [ref.item_id for ref in self._refs]
        signals = (
            {
                item.id: {key: value for key, value in (item.extra or {}).items() if isinstance(value, (int, float))}
                for item in session.execute(select(Item).where(Item.id.in_(ids))).scalars()
            }
            if ids
            else {}
        )
        return [{**ref.to_dict(), "signals": signals.get(ref.item_id, {})} for ref in self._refs]


def citation_numbers(text: str) -> list[int]:
    """All citation numbers in order of appearance, with ranges such as ``[3-5]`` expanded."""
    numbers: list[int] = []
    for match in _CITE.finditer(text or ""):
        for part in re.split(r"\s*[,，、]\s*", match.group(1)):
            if re.search(r"\s*[-–]\s*", part):
                start, end = re.split(r"\s*[-–]\s*", part)
                numbers.extend(range(int(start), int(end) + 1))
            else:
                numbers.append(int(part))
    return numbers


def validate_citations(text: str, registry: SourceRegistry) -> tuple[str, list[int], list[int]]:
    """Return ``(text, valid numbers in order, unknown numbers)``.

    A citation whose number was never handed out is replaced by a visible marker instead of
    silently pointing at nothing.
    """
    unknown: list[int] = []

    def replace(match: re.Match[str]) -> str:
        numbers = citation_numbers(match.group(0))
        if all(registry.get(number) for number in numbers):
            return match.group(0)
        unknown.extend(number for number in numbers if not registry.get(number))
        return "[未核实]"

    cleaned = _CITE.sub(replace, text or "")
    valid = list(dict.fromkeys(number for number in citation_numbers(text or "") if registry.get(number)))
    return cleaned, valid, sorted(set(unknown))


def sources_section(numbers: list[int], registry: SourceRegistry) -> str:
    rows = ["## 参考来源", ""]
    for number in numbers:
        ref = registry.get(number)
        if ref is not None:
            rows.append(
                f"{number}. {ref.title} — {ref.source_name or ref.source_type}"
                f" · {_DEPTH_LABEL.get(ref.read_depth, '仅搜索摘要')} · {ref.url}"
            )
    return "\n".join(rows)


def unregistered_urls(text: str, registry: SourceRegistry) -> list[str]:
    """Links written in the report that never appeared in a tool result."""
    known: set[str] = set()
    for ref in registry.refs:
        # Links quoted from a source's own snippet belong to that source.
        for url in [ref.url, *_URL.findall(ref.snippet or "")]:
            normalized = normalize_url(url.rstrip(".,;:"))
            if normalized:
                known.add(normalized[1])
    found = []
    for url in _URL.findall(text or ""):
        url = url.rstrip(".,;:")
        normalized = normalize_url(url)
        if normalized and normalized[1] not in known and url not in found:
            found.append(url)
    return found


# -- tools -----------------------------------------------------------------------
@dataclass
class ToolContext:
    services: Any  # the assembled services; the base may not name the container's type
    session: Session
    run_id: str
    emit: Callable[..., None]
    registry: SourceRegistry
    scope: str = "industry"
    insights: list[str] = field(default_factory=list)
    proposals: list[dict[str, str]] = field(default_factory=list)
    saved: list[str] = field(default_factory=list)
    searches: int = 0
    reads: int = 0
    fulltext_reads: int = 0
    providers_used: set[str] = field(default_factory=set)
    provider_status: dict[str, dict[str, Any]] = field(default_factory=dict)
    reported: set[str] = field(default_factory=set)  # items the issue before this scan wrote about

    def stats(self) -> dict[str, Any]:
        return {
            "searches": self.searches,
            "reads": self.reads,
            "fulltext_reads": self.fulltext_reads,
            "providers_used": sorted(self.providers_used),
            "provider_status": self.provider_status,
            "insights": len(self.insights),
            "proposals": len(self.proposals),
            "saved": self.saved,
        }


def build_tools(ctx: ToolContext, names: Iterable[str] | None = None) -> list[ToolSpec]:
    """The tools the agent is given for this context, all of them or the ones named. A search tool without a
    usable source is left out. The tools are not the base's: the registration puts the research domain's set
    under ``AGENT_TOOLS`` (``app/research/tools.py``), because they read the library and the tree."""
    return AGENT_TOOLS.require("default")(ctx, names)


# -- the loop -----------------------------------------------------------------------
@dataclass
class AgentOutcome:
    final: str
    steps: int = 0
    tool_calls: int = 0
    usage: dict[str, int] = field(default_factory=dict)
    forced_stop: bool = False


class Cancelled(Exception):
    pass


class AgentRunner:
    def __init__(
        self,
        llm: Any,
        *,
        emit: Callable[..., None] | None = None,
        max_steps: int = 12,
        cancel_event: Any = None,
        time_budget_s: float | None = None,
        max_tool_result_chars: int = 24000,
    ):
        self.llm = llm
        self.emit = emit or (lambda *args, **kwargs: None)
        self.max_steps = max_steps
        self.cancel_event = cancel_event
        self.time_budget_s = time_budget_s
        self.max_tool_result_chars = max_tool_result_chars

    def _check_stop(self, steps: int) -> bool:
        if self.cancel_event is not None and self.cancel_event.is_set():
            raise Cancelled()
        return self.time_budget_s is not None and steps >= 1 and time.monotonic() - self._started > self.time_budget_s

    def run(
        self, system: str, user: str, tools: list[ToolSpec], history: list[dict[str, Any]] | None = None
    ) -> AgentOutcome:
        self._started = time.monotonic()
        messages: list[dict[str, Any]] = [
            {"role": "system", "content": system},
            *(history or []),
            {"role": "user", "content": user},
        ]
        specs = {tool.name: tool for tool in tools}
        openai_tools = [tool.to_openai() for tool in tools]
        usage: dict[str, int] = defaultdict(int)
        steps = calls = 0
        forced = False

        while True:
            if self._check_stop(steps):
                forced = True
            response = self.llm.chat(messages, tools=None if forced else openai_tools)
            for key, value in (response.usage or {}).items():
                if isinstance(value, int):
                    usage[key] += value
            messages.append(response.message())
            if not response.tool_calls or forced:
                return AgentOutcome(response.content or "", steps, calls, dict(usage), forced)

            for call in response.tool_calls:
                if self.cancel_event is not None and self.cancel_event.is_set():
                    raise Cancelled()
                calls += 1
                spec = specs.get(call.name)
                if spec is None:
                    payload: Any = {"error": f"未知工具：{call.name}。可用工具：{'、'.join(specs)}"}
                else:
                    try:
                        payload = spec.handler(**call.arguments)
                    except ToolInputError as exc:
                        payload = {"error": str(exc)}
                    except TypeError as exc:
                        payload = {"error": f"参数不正确：{exc}"}
                    except LLMError as exc:
                        payload = {"error": f"模型服务错误：{exc}"}
                    except Exception as exc:  # a failing source is reported to the model, which can route around it
                        logger.exception("tool %s failed", call.name)
                        payload = {"error": f"工具执行失败（{exc.__class__.__name__}）"}
                        self.emit("warn", f"工具 {call.name} 执行失败（{exc.__class__.__name__}）")
                serialized = json.dumps(payload, ensure_ascii=False, default=str)
                if len(serialized) > self.max_tool_result_chars:
                    serialized = serialized[: self.max_tool_result_chars] + ' …{"truncated": true}'
                messages.append({"role": "tool", "tool_call_id": call.id, "content": serialized})

            steps += 1
            self._compact(messages)
            if steps >= self.max_steps and not forced:
                forced = True
                messages.append(
                    {
                        "role": "user",
                        "content": "工具调用的轮数已达到上限。请不要再调用工具，直接基于已有资料输出最终结果。",
                    }
                )

    def _compact(self, messages: list[dict[str, Any]]) -> None:
        """Shorten older tool results so a long run stays inside the context window."""
        keep = 8  # most recent messages are left intact
        for message in messages[:-keep]:
            content = message.get("content")
            if message.get("role") == "tool" and isinstance(content, str) and len(content) > 1600:
                message["content"] = content[:1100] + " …[较早的结果已截断；需要完整内容请重新调用工具]"


__all__ = [
    "AgentOutcome",
    "AgentRunner",
    "Cancelled",
    "SourceRegistry",
    "ToolContext",
    "ToolInputError",
    "ToolSpec",
    "build_tools",
    "citation_numbers",
    "sources_section",
    "unregistered_urls",
    "validate_citations",
]

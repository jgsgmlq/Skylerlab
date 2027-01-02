"""The seed for the contract tests: a frozen clock, numbered ids and one journey through the API.

The journey puts every kind of object into the database, each in the states the pages meet: entries never
opened, opened, starred with a note, fetched in full; a knowledge tree with branches, the four kinds of
card, statements (one starred, one 过时), a case; two research topics with 研究现状 versions, one with a
report; runs of every kind, one failed, one cancelled; a deck with two slides; a brief; trails; conversations.

It only talks to the API, as the pages do. Behind the scenes two things are pinned so that two runs give the
same bytes: the clock (``app.base.utils.utcnow``, and ``datetime.now`` where the backup file name reads it) and the
id generator (``app.base.utils.new_id``). Both are swapped on the function object itself, so modules that copied
the name at import, the ORM column defaults and modules imported later all see the pinned one.
"""

from __future__ import annotations

import json
import os
import re
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import CodeType
from typing import Any

from fastapi.testclient import TestClient

import app.base.utils as utils
from app.api import data as api_data
from app.base import backups
from app.base.llm.base import LLMError, LLMResponse
from app.collect.prompts import (
    COLLECT_SYSTEM,
    RADAR_SYSTEM,
)
from app.knowledge.prompts import DOC_SYSTEM
from app.pipeline.prompts import (
    ARTICLE_SYSTEM,
    TITLE_SYSTEM,
)
from app.research.prompts import RESEARCH_SYSTEM, TOPIC_SYNTHESIS_SYSTEM
from tests.conftest import start_scan
from tests.fixtures import ScriptedLLM, tool_step
from tests.test_analysis import _analysis_step
from tests.test_docs import ANSWER as DOC_READINGS
from tests.test_docs import TEXT as DOC_TEXT
from tests.test_docs import URL as DOC_URL
from tests.test_slides import sample_template

EPOCH = datetime(2027, 1, 1, 12, 0, 0)

# The reads the pages make, as [name, path, query]; ``{x}`` is filled with what the journey created. The same
# list as tools/contract-check.mjs, which records it on a running instance.
READS: list[tuple[str, str, str]] = [
    ("status", "/system/status", ""),
    ("models", "/system/models", ""),
    ("usage", "/usage", "?days=30&tz=480"),
    ("backups", "/backups", ""),
    ("runs", "/runs", "?type=research&limit=100"),
    ("run", "/runs/{run}", ""),
    ("run-events", "/runs/{run}/events", ""),
    ("items", "/items", "?unopened=1&page_size=14&days=30&sort=attention"),
    ("item", "/items/{item}", ""),
    ("item-content", "/items/{item}/content", ""),
    ("item-related", "/items/{item}/related", ""),
    ("radar-runs", "/radar/runs", "?scope=industry&limit=100"),
    ("presets", "/radar/presets", ""),
    ("questions", "/agent-questions", ""),
    ("leads", "/leads", ""),
    ("feeds", "/feeds", ""),
    ("topics", "/topics", ""),
    ("tree", "/kb/tree", ""),
    ("cases", "/kb/cases", "?limit=12"),
    ("authors", "/kb/authors", "?days=30"),
    ("node", "/kb/nodes/{card}", ""),
    ("points", "/kb/points", ""),
    ("proposals", "/kb/proposals", "?status=applied&limit=6"),
    ("research-topics", "/research-topics", ""),
    ("research-topic", "/research-topics/{topic}", ""),
    ("topic-card-search", "/research-topics/{topic}/card-search", "?q=agent"),
    ("topic-diff", "/research-topics/{topic}/diff", "?from=1&to=2"),
    ("topic-estimate", "/research-topics/{topic}/estimate", ""),
    ("topic-version", "/research-topics/{topic}/versions/{n}", ""),
    ("research-list", "/research", ""),
    ("docs", "/kb/docs", ""),
    ("decks", "/slides/decks", ""),
    ("deck", "/slides/decks/{deck}", ""),
    ("slide", "/slides/{slide}", ""),
    ("deck-plan", "/slides/decks/plan/{run}", ""),
    ("reviews", "/reviews", ""),
    ("review-material", "/reviews/material", "?days=30"),
    ("dashboard", "/dashboard", "?days=7"),
    ("trails", "/trails", ""),
    ("conversations", "/conversations", ""),
    ("conversation-current", "/conversations/current", ""),
    ("conversation-messages", "/conversations/{conversation}/messages", ""),
    ("explainer", "/items/{paper}/explainer", ""),
    ("tutor-messages", "/items/{paper}/tutor/messages", ""),
    ("preferences", "/preferences", ""),
    ("briefs", "/briefs", "?scope=industry&limit=100&full=1"),
]
FILE_READS: list[tuple[str, str]] = [
    ("deck-download", "/slides/decks/{deck}/download"),
    ("deck-asset", "/slides/decks/{deck}/assets/{asset}"),  # screenshots need Chrome, so this one is missing
]

_MINUTE = timedelta(minutes=1)
USAGE_THREAD = "hub-usage"  # the name ``services/usage.py`` gives its writer thread


def _ulid(value: int) -> str:
    out = []
    for _ in range(26):
        value, rem = divmod(value, 32)
        out.append(utils._CROCKFORD[rem])
    return "".join(reversed(out))


class Clock:
    """Stays on one minute until ``tick`` moves it to the next. Ids count up and carry that minute."""

    def __init__(self) -> None:
        self.at = EPOCH
        self.seq: dict[int, int] = {}  # ids handed out so far, by lane (see ``_frozen_new_id``)
        self.tag = ""  # what the journey is doing (set by ``Seed``); only read when hunting a stray id
        self.lock = threading.Lock()

    def now(self) -> datetime:
        return self.at

    def tick(self) -> datetime:
        self.at = self.at.replace(second=0, microsecond=0) + _MINUTE
        return self.at


class _FrozenDatetime(datetime):
    """What ``backups.py`` and ``api/data.py`` see as ``datetime``: the only two places that read the local
    clock for a name. (Only these: a class swapped everywhere would break ``isinstance`` checks elsewhere.)"""

    @classmethod
    def now(cls, tz: Any = None) -> datetime:
        value = utils._CONTRACT_CLOCK.now()
        return value.replace(tzinfo=tz) if tz else value


@contextmanager
def frozen_clock() -> Iterator[Clock]:
    """Swap the clock and the id generator in place until the block ends.

    pytest's monkeypatch refuses dunder names, so the code objects are swapped and put back by hand.
    """
    clock = Clock()
    swapped: list[tuple[Callable[[], Any], CodeType]] = []
    utils._CONTRACT_CLOCK = clock  # type: ignore[attr-defined]
    utils._CONTRACT_USAGE_THREAD = USAGE_THREAD  # type: ignore[attr-defined]
    for name, replacement in (("utcnow", _frozen_utcnow), ("new_id", _frozen_new_id)):
        target: Callable[[], Any] = getattr(utils, name)
        swapped.append((target, target.__code__))
        target.__code__ = replacement.__code__
    own_datetimes = [(module, module.datetime) for module in (backups, api_data)]
    for module, _ in own_datetimes:
        module.datetime = _FrozenDatetime
    try:
        yield clock
    finally:
        for target, code in swapped:
            target.__code__ = code
        for module, own in own_datetimes:
            module.datetime = own
        delattr(utils, "_CONTRACT_CLOCK")
        delattr(utils, "_CONTRACT_USAGE_THREAD")


# The two bodies below are given to ``app.base.utils.utcnow`` and ``app.base.utils.new_id`` and then run with
# that module's globals (a swapped function keeps its own): ``_CROCKFORD`` and ``UTC`` are its own, the two
# ``_CONTRACT_*`` names are what ``frozen_clock`` leaves there while it holds the clock.


def _frozen_utcnow() -> datetime:
    return _CONTRACT_CLOCK.now()  # noqa: F821


def _frozen_new_id() -> str:
    """``utils.new_id`` with its random bits replaced by counters, so ids are repeatable and still ordered.

    Several threads hand out ids at once: a run's own thread (``hub-job-N``), the usage ledger's writer
    (``hub-usage``) and the thread answering the journey's calls. Whichever gets there first must not shift
    another's numbers, so each kind counts in a lane of its own: the callers of the journey share lane 0, and
    a lane is marked by one high bit pattern above the counter. Within a lane ids still count up, so they
    still sort by creation; across lanes the order is by lane, which nothing in an answer depends on.
    """
    import threading

    clock = _CONTRACT_CLOCK  # noqa: F821
    name = threading.current_thread().name
    if name == _CONTRACT_USAGE_THREAD:  # noqa: F821
        lane = 1
    elif name.startswith("hub-job_"):
        lane = 2 + int(name.rsplit("_", 1)[1])
    else:
        lane = 0
    with clock.lock:
        lane_seq = clock.seq.setdefault(lane, 0) + 1
        clock.seq[lane] = lane_seq
        value = lane_seq | (lane << 64)
    stamp = int(clock.now().replace(tzinfo=UTC).timestamp() * 1000)  # noqa: F821
    value = (stamp << 80) | value
    out = []
    for _ in range(26):
        value, rem = divmod(value, 32)
        out.append(_CROCKFORD[rem])  # noqa: F821
    return "".join(reversed(out))


# -- the model -------------------------------------------------------------------------------
#
# The journey has one scripted model. Every call is answered in one place, by what the prompt asks for: the
# four things a scan does with a model (judge what was collected, analyse it, take cards and cases out of
# first-hand articles, then tidy the tree and check for 过时 statements), the agents (one search, then the
# report or the plan), the 研究现状 of a topic. Anything else fails, which is how a failed run is made.

JUDGE_MARK, ANALYSIS_MARK, EXTRACT_MARK, STALE_MARK = (
    "判断以下材料：\n",
    "待分析信息：\n",
    "\n一手文章：\n",
    "已有的知识点（id：陈述）：\n",
)
SEARCH = tool_step("search_papers", "c1", query="agent memory")


def _after(prompt: str, mark: str) -> Any:
    """The JSON a prompt carries after its marker line."""
    return json.loads(prompt.split(mark, 1)[1])


def _say(value: Any) -> LLMResponse:
    return LLMResponse(content=json.dumps(value, ensure_ascii=False))


def _point(facet: str, text: str) -> dict[str, Any]:
    return {"facet": facet, "text": text, "quote": "原文"}


def _card(name: str, kind: str, parent: str, *points: tuple[str, str]) -> dict[str, Any]:
    return {
        "name": name,
        "kind": kind,
        "subject": True,
        "parent": parent,  # the key of a category of the tree
        "points": [_point(facet, text) for facet, text in points],
    }


REPORT = LLMResponse(
    content=(
        "# 多 Agent 协作与记忆机制\n\n## 结论\n\n记忆放在 agent 之外的一层更稳 [1]。\n\n## 做法\n\n### 分层\n\n"
        "短期记忆放上下文，长期记忆放库 [1]。\n\n### 压缩\n\n写入时先压缩，读的时候按需取 [1]。\n\n"
        "## 证据\n\n只有一篇来源 [1]，单一来源。\n"
    )
)
DIGEST = _say(
    {
        "digest": (
            "新的记忆做法成了一条线 [1]。\n\n### 记忆\n\n"
            "- **agent-memory 把记忆放在 agent 之外 [1]。** 它比把记忆塞进提示词变了做法；"
            "做 agent 的人会受影响；单一来源。"
        ),
        "highlights": [],
        "proposals": [{"type": "question", "title": "记忆的淘汰策略", "reason": "还没有人比较。"}],
        "gaps": "无",
    }
)
GRADING_WAYS = (
    "成对比较",
    "单一评分",
    "Likert 量表",
    "排序比较",
    "参考答案匹配",
    "评分细则",
    "二分通过",
    "置信区间",
    "评审一致性",
    "多数投票",
    "强弱排序",
    "留一法复核",
)
REPORTED_IN = ("美团用成对比较",)  # the first-hand articles a practice case is reported in
COLLECTED = _say(
    {
        "highlights": [],
        "proposals": [{"type": "question", "title": "记忆的淘汰策略", "reason": "还没有人比较。"}],
        "gaps": "无",
    }
)


def _searched(messages: list[dict[str, Any]]) -> bool:
    return any(message.get("role") == "tool" for message in messages)


class SeedModel(ScriptedLLM):
    """The journey's model; see the note above the constants.

    ``is_demo`` says whether the app believes a model is configured: on, the services take their demo paths
    and never call. ``down`` makes every call fail. ``hold`` parks the next judgement until ``release`` is
    set, which is how a run gets cancelled while it runs.
    """

    # what the model decides about a collected entry: a fragment of its title -> (focus, first hand)
    JUDGED = {
        "agent-memory": ("build", True),
        "memory that works": ("build", True),
        "美团用成对比较": ("eval", True),
        "A Benchmark for Long-Horizon": ("eval", True),
        "Example Model 3": ("industry", False),
    }
    # what the model takes from a first-hand article: a fragment of its title -> its cards
    TAKEN = {
        "agent-memory": [
            _card("Memory layer", "architecture", "build.arch.single", ("原理", "把记忆放在 agent 之外的一层。")),
            _card("agent-memory", "tool", "build.context.skill", ("用途", "给 agent 一个跨会话的记忆。")),
        ],
        "memory that works, again": [
            _card("Memory bank", "architecture", "build.arch.single", ("原理", "记忆按情景存放，读之前先压缩。")),
        ],
        "memory that works": [
            _card("Memory bank", "architecture", "build.arch.single", ("原理", "记忆按情景存放。")),
        ],
        # a crowded category (SPLIT_AT + 1 cards): the round of tidying proposes to split it
        "美团用成对比较": [
            _card(
                "Pairwise grading",
                "method",
                "eval.method.offline.grading",
                ("原理", "让评审比较两份输出。"),
                ("步骤", "先定评测维度。"),
            ),
            _card(
                "Grading with reasons", "method", "eval.method.offline.grading", ("步骤", "让评审先各写理由再打分。")
            ),
            *[
                _card(name, "method", "eval.method.offline.grading", ("原理", "按名字登记的一种判分方式。"))
                for name in GRADING_WAYS
            ],
        ],
    }
    SPLIT_WHY = "比较类和打分类是两件事。"
    CASE = {
        "title": "美团用成对比较评测客服 agent",
        "team": "",
        "category": "eval.case.chat",
        "scenario": ["客服 agent 上线前要判断回答是否可靠。"],
        "approach": ["让评审比较新旧两版回答。"],
        "results": ["一致率 0.81"],
        "limits": ["只测了一个场景"],
        "used": ["Pairwise grading", "没有登记的东西"],
    }

    def __init__(self) -> None:
        super().__init__([])
        self.pages: dict[str, str] = {}  # pages the mocked web serves, by ``host/path`` (``Seed`` wires it in)
        self.asked: list[
            str
        ] = []  # the start of every system prompt it was asked with; ``calls`` has the whole exchange
        self.unanswered: list[str] = []  # every prompt it has no answer for, when one comes
        self.down = False
        self.hold: threading.Event | None = None
        self.release = threading.Event()

    def list_models(self) -> list[str]:
        return ["scripted-model", "scripted-model-mini"]

    def chat(self, messages, *, tools=None, **options: Any) -> LLMResponse:
        system = messages[0].get("content", "") if messages and messages[0].get("role") == "system" else ""
        prompt = messages[-1]["content"]
        self.calls.append({"messages": messages})
        self.asked.append(system[:16])
        if self.hold is not None:  # parked here until the journey has cancelled the run this call belongs to
            self.hold.set()
            self.release.wait(30)
        if self.down:
            raise LLMError("模型调用失败")
        if JUDGE_MARK in prompt:
            answers = []
            for row in _after(prompt, JUDGE_MARK):
                focus, first_hand = self._looked_up(self.JUDGED, row["title"], ("background", False))
                answers.append({"id": row["id"], "focus": focus, "first_hand": first_hand})
            return _say({"items": answers})
        if ANALYSIS_MARK in prompt:
            return _analysis_step(messages)
        if EXTRACT_MARK in prompt:
            return self._take(prompt)
        if STALE_MARK in prompt:
            return self._stale(prompt)
        for mark, step in self.TIDY_PROMPTS.items():
            if mark in prompt:
                return self._tidy(step, _after(prompt, mark))
        if system == RESEARCH_SYSTEM:
            return REPORT if _searched(messages) else SEARCH
        if system == RADAR_SYSTEM:
            return DIGEST if _searched(messages) else SEARCH
        if system == COLLECT_SYSTEM:
            return COLLECTED if _searched(messages) else SEARCH
        if system == TOPIC_SYNTHESIS_SYSTEM:
            return self._synthesis(prompt)
        if system == DOC_SYSTEM:
            return _say(DOC_READINGS)
        if system in (ARTICLE_SYSTEM, TITLE_SYSTEM):
            return _say({})
        self.unanswered.append(f"{system[:24]} | {prompt[:100]}")
        raise LLMError("模型调用失败")

    @staticmethod
    def _looked_up(table: dict[str, Any], title: str, fallback: Any) -> Any:
        for fragment, value in table.items():
            if fragment in title:
                return value
        return fallback

    def _take(self, prompt: str) -> LLMResponse:
        """What the model takes from a first-hand article: its cards, and from one article a practice case."""
        article = _after(prompt, EXTRACT_MARK)
        concepts = self._looked_up(self.TAKEN, article["title"], None)
        if concepts is None:
            return self._nothing_to_keep([{"content": prompt}])
        reported = any(fragment in article["title"] for fragment in REPORTED_IN)
        return _say({"concepts": concepts, "practice": self.CASE if reported else None})

    def _tidy(self, step: str, rows: Any) -> LLMResponse:
        """The round of tidying: the 导语 of each branch, a split of a crowded category, filing, the 过时 check."""
        if step == "leads":
            return _say({"leads": [{"key": row["key"], "lead": "下面有原理和用法，先看原理。"} for row in rows]})
        if step == "splits":
            plans = []
            for row in rows:
                names = [card["name"] for card in row["cards"] if not card["reader_placed"]]
                half = len(names) // 2
                plans.append(
                    {
                        "key": row["key"],
                        "why": self.SPLIT_WHY,
                        "groups": [
                            {"name": "先比再定", "definition": "把两份输出放在一起比。", "cards": names[:half]},
                            {"name": "直接打分", "definition": "按标准给一份输出打分。", "cards": names[half:]},
                        ],
                    }
                )
            return _say({"splits": plans})
        if step == "cards":
            return _say({"cards": [{"id": row["id"], "key": row["branch"]} for row in rows]})
        if step == "cases":
            return _say({"cases": [{"id": row["id"], "branch": "eval.case.chat"} for row in rows]})
        return _say({step: []})

    def _stale(self, prompt: str) -> LLMResponse:
        """The 过时 check. The statements come as ``- id：text`` lines; the one the new article supersedes
        (anything beginning with what the first article said of the memory bank) is marked."""
        listed = re.findall(r"^- (\w+)：(.+)$", prompt.split(STALE_MARK, 1)[1], flags=re.MULTILINE)
        marked = [
            {"id": key, "quote": "记忆按情景存放", "why": "新版在写入时先压缩。"}
            for key, text in listed
            if text.startswith("记忆按情景存放。")
        ]
        return _say({"stale": marked})

    def _synthesis(self, prompt: str) -> LLMResponse:
        """The 研究现状: one statement on the first version, a second disposition of it after material came."""
        claim = {
            "text": "记忆放在 agent 之外的一层更稳。",
            "nature": "fact",
            "evidence_state": "single",
            "why": "有出处",
            "evidence": [1],
            "of_previous": None,
        }
        if "of_previous" in prompt or "上一版" in prompt:
            claim["of_previous"] = {"disposition": "kept", "claim_id": "c1", "reason": "证据仍然支持"}
        body = {
            "summary": "记忆的做法有了新的一手报道。",
            "claims": [claim],
            "disputes": [],
            "open": ["多评审的成本", "谁复现过"],
        }
        body["support"] = [{"n": 1, "quote": "原文", "supported": True}]
        return _say(body)


def unwrap(body: dict[str, Any]) -> dict[str, Any]:
    """The object a write gives back: answers are ``{"item": {...}}``, ``{"run": {...}}`` and so on."""
    for key in WRAPPED:
        if isinstance(body.get(key), dict):
            return body[key]
    return body


WRAPPED = (
    "item",
    "run",
    "topic",
    "lead",
    "question",
    "preset",
    "feed",
    "conversation",
    "chat",
    "deck",
    "slide",
    "trail",
    "backup",
    "node",
    "point",
    "case",
    "explainer",
    "tutor",
    "review",
    "doc",
    "claim",
    "opened",
    "page",
)


class Seed:
    """The journey's hands: every call checks it was accepted, and ``step`` moves the clock between phases."""

    def __init__(self, client: TestClient, model: SeedModel, clock: Clock, tmp: Path, web: Any) -> None:
        self.client = client
        self.model = model
        self.clock = clock
        self.tmp = tmp
        self.data_dir = tmp / "data"  # where the app keeps its files under test (see conftest: settings.data_dir)
        model.pages = web.data.setdefault("pages", {})  # the journey drops pages into the mocked web as it goes
        self.raw: dict[str, Any] = {}
        self.ids: dict[str, Any] = {}

    def step(self, **ids: Any) -> None:
        """End a phase: the next one happens a minute later, so what lists order by time follows the journey."""
        self.clock.tick()
        self.ids.update(ids)

    @staticmethod
    def _expect(method: str, path: str, response: Any, status: int | None) -> None:
        """A call is accepted with any 2xx, or with the one status named."""
        wanted = response.status_code < 300 if status is None else response.status_code == status
        assert wanted, f"{method} {path}: {response.status_code} {response.text[:300]}"

    def _keep(self, path: str, body: Any) -> Any:
        self.raw[f"{len(self.raw):03d} {path}"] = body
        return body

    def post(
        self, path: str, status: int | None = None, json: dict[str, Any] | None = None, **kwargs: Any
    ) -> dict[str, Any]:
        self.clock.tag = f"POST {path}"
        response = self.client.post(path, json=json, **kwargs)
        self._expect("POST", path, response, status)
        if response.status_code == 204 or not response.content:
            return {}
        return self._keep(path, response.json())

    def patch(self, path: str, body: dict[str, Any], status: int | None = None) -> dict[str, Any]:
        self.clock.tag = f"PATCH {path}"
        response = self.client.patch(path, json=body)
        self._expect("PATCH", path, response, status)
        if response.status_code == 204 or not response.content:
            return {}
        return self._keep(path, response.json())

    def put(self, path: str, body: dict[str, Any], status: int | None = None) -> dict[str, Any]:
        self.clock.tag = f"PUT {path}"
        response = self.client.put(path, json=body)
        self._expect("PUT", path, response, status)
        return self._keep(path, response.json())

    def get(self, path: str, status: int | None = None) -> dict[str, Any]:
        self.clock.tag = f"GET {path}"
        response = self.client.get(path)
        self._expect("GET", path, response, status)
        return response.json()

    def model_on(self, configured: bool) -> None:
        """Whether the app believes a model is configured from here on."""
        self.model.is_demo = not configured

    def run_of(self, body: dict[str, Any], key: str = "run") -> str:
        run = body[key] if key in body else unwrap(body)
        assert run.get("id") and "status" in run, body
        return str(run["id"])

    def scan(self, **body: Any) -> str:
        """A scan the way the scheduler starts one (ADR 0009: no route starts one by hand), run to its end."""
        self.clock.tag = f"scan {body.get('scope')}"
        run = start_scan(self.client, **body)
        events = self.wait(run["id"])
        self._keep(f"scan {body.get('scope')} ended {events['status']}", [e["message"] for e in events["events"]])
        return str(run["id"])

    def wait(self, run_id: str) -> dict[str, Any]:
        """The run's event list, once the run has ended."""
        deadline = time.time() + 60
        while time.time() < deadline:
            events = self.get(f"/api/runs/{run_id}/events")
            if events["status"] not in ("queued", "running"):
                return events
            time.sleep(0.05)
        raise AssertionError(f"run {run_id} did not end")

    def settle(self) -> None:
        """Wait until no run is queued or running: a finished run may have started another one."""
        deadline = time.time() + 60
        while time.time() < deadline:
            if not self.get("/api/system/status")["active_runs"]:
                return
            time.sleep(0.05)
        raise AssertionError("runs did not settle")

    def titles(self) -> dict[str, str]:
        return {row["title"]: row["id"] for row in self.get("/api/items?page_size=100")["items"]}


def fill(path: str, ids: dict[str, Any]) -> str:
    return path.format(**ids)


def read_all(client: TestClient, ids: dict[str, Any], data_dir: Path) -> dict[str, Any]:
    """Every read once: the status, and the parsed JSON or, for a file, its type and size (not its bytes: a
    file's contract is that it is a file of that type; what is in it is the studio's own tests).

    A path under ``data_dir`` (a report's file, for one) is written relative to it: the folder is the test's own.
    """
    out: dict[str, Any] = {}
    for name, path, query in READS:
        response = client.get(f"/api{fill(path, ids)}{query}")
        assert response.status_code == 200, f"GET {path}: {response.status_code} {response.text[:200]}"
        body = json.dumps(response.json(), ensure_ascii=False).replace(str(data_dir), "<data>")
        out[name] = {"path": f"{fill(path, ids)}{query}", "status": response.status_code, "json": json.loads(body)}
    for name, path in FILE_READS:
        response = client.get(f"/api{fill(path, ids)}")
        out[name] = {
            "path": fill(path, ids),
            "status": response.status_code,
            "type": response.headers.get("content-type"),
            "bytes": len(response.content),
            "head": "" if response.status_code == 200 else response.text[:60],  # the bytes themselves are a file's
        }
    return out


MEITUAN_PAGE = (
    "<html><head><title>美团用成对比较评测客服 agent</title>"
    '<meta property="article:published_time" content="2026-12-30T10:00:00Z"></head>'
    "<body><nav>首页 登录</nav><article><h1>美团用成对比较评测客服 agent</h1>"
    "<p>客服 agent 上线前要判断回答是否可靠。我们让评审比较新旧两版回答，一共比了 400 轮对话，一致率 0.81。"
    "一开始只测了一个场景，后来加了工单和退款。</p>"
    "<h2>做法</h2><p>让评审先各写理由再打分，成对比较更稳。它用到 LLM-as-judge。</p>"
    "</article><footer>关于我们</footer></body></html>"
)
ARTICLE_URLS = (
    "https://blog.example.com/agent-memory",  # served by the mocked web
    "https://blog.example.com/agent-memory-again",
    "https://tech.meituan.com/eval",
)
AGAIN_PAGE = (
    "<html><head><title>Agent memory that works, again</title>"
    '<meta property="article:published_time" content="2027-01-01T10:00:00Z"></head>'
    "<body><article><h1>Agent memory that works, again</h1>"
    "<p>一年之后再看：记忆仍按情景存放，但现在在写入时先压缩，读的时候按需取回。</p>"
    "</article></body></html>"
)


def journey(
    s: Seed,
) -> dict[str, Any]:
    """Everything a long day of using the Hub leaves behind, in the order the pages would do it."""
    ids, post, patch, put, get = s.ids, s.post, s.patch, s.put, s.get
    model = s.model

    # 1. no model configured: the demo entries, then the day's scan on the demo paths
    s.model_on(False)
    post("/api/system/demo-data")
    demo = s.titles()
    paper, benchmark = demo["Agent Memory with Episodic Recall"], demo["A Benchmark for Long-Horizon Agents"]
    ids.update(paper=paper, benchmark=benchmark)
    post("/api/items/analyze-pending", json={"limit": 10})
    ids["demo_scan"] = s.scan(scope="industry", question="AI 行业技术雷达", time_range="week")
    found = s.titles()
    item, article = found["acme/agent-memory"], found["Introducing Example Model 3"]
    ids.update(item=item, article=article)

    # 2. reading: opened, starred with a note and a rating, fetched in full, saved by address, linked
    s.step()
    post(f"/api/items/{article}/open")
    patch(f"/api/items/{benchmark}", {"starred": True, "rating": 1, "user_note": "成对比较的例子。"})
    patch(f"/api/items/{item}", {"kind": "repo", "title": "acme/agent-memory"})
    patch(f"/api/items/{found['Old Paper on Memory']}", {"status": "ignored"})
    post(f"/api/items/{paper}/fetch")
    saved = post("/api/items/from-url", 201, {"url": "https://blog.example.com/introducing-example-3?ref=mail"})
    ids["saved"] = unwrap(saved)["id"]
    post(f"/api/items/{ids['saved']}/open")
    post(f"/api/items/{item}/relations", 201, {"target_id": article, "reason": "同一个话题"})

    # 3. what is followed: topics of the library, feeds, presets, questions and leads
    s.step()
    root = unwrap(
        post(
            "/api/topics",
            201,
            {
                "name": "记忆工程",
                "name_en": "Memory Engineering",
                "description": "怎么给 agent 记忆。",
                "aliases": ["记忆"],
            },
        )
    )
    child = unwrap(
        post("/api/topics", 201, {"name": "长期记忆", "name_en": "Long-term Memory", "parent_id": root["id"]})
    )
    ids["domain"] = root["id"]
    patch(f"/api/topics/{child['id']}", {"description": "跨会话的记忆。"})
    post(f"/api/items/{item}/topics", None, {"add": [root["id"]]})
    post(f"/api/items/{article}/topics", None, {"add": [child["id"]]})
    ids["feed"] = unwrap(post("/api/feeds", 201, {"url": "https://blog.example.com/feed.xml?x=1", "name": "Second"}))[
        "id"
    ]
    patch(f"/api/feeds/{ids['feed']}", {"name": "Second blog", "enabled": False})
    ids["preset"] = unwrap(
        post(
            "/api/radar/presets",
            201,
            {
                "scope": "agent",
                "label": "记忆",
                "question": "Agent Memory 有哪些新方法？",
                "queries_hint": ["agent memory"],
            },
        )
    )["id"]
    question = unwrap(post("/api/agent-questions", 201, {"question": "Agent 记忆的遗忘机制", "rationale": "评测缺失"}))
    ids["question"] = question["id"]
    patch(f"/api/agent-questions/{ids['question']}", {"rationale": "还没有人评测。"})
    lead = unwrap(post("/api/leads", 201, {"title": "Agent 记忆的遗忘机制", "reason": "评测缺失"}))
    refused = unwrap(post("/api/leads", 201, {"title": "无关方向", "reason": ""}))
    ids["lead"], ids["lead_dismissed"] = lead["id"], refused["id"]
    patch(f"/api/leads/{refused['id']}", {"status": "dismissed"})
    ids["tracked"] = unwrap(post(f"/api/leads/{lead['id']}/track", 201)).get("target_id", "")
    put("/api/preferences", {"repo_min_stars": 300, "paper_min_citations": 20})

    # 4. with a model: research reports from a question and from a lead
    s.step()
    s.model_on(True)
    ids["run"] = s.run_of(post("/api/research", 202, {"question": "多 Agent 协作与记忆机制", "depth": "quick"}))
    s.wait(ids["run"])
    ids["lead_run"] = s.run_of(post(f"/api/leads/{lead['id']}/research", 202, {"depth": "deep"}))
    s.wait(ids["lead_run"])

    # 5. research topics: one gets a 研究现状 and a report, one comes from a lead and is dug
    s.step()
    topic = unwrap(post("/api/research-topics", 201, {"question": "怎么评 Agent 的记忆？", "why": "要先定评测维度"}))
    ids["topic"] = topic["id"]
    from_lead = unwrap(
        post(
            "/api/research-topics",
            201,
            {"question": "记忆的淘汰策略怎么评测？", "why": "线索要求的", "lead_id": lead["id"]},
        )
    )
    ids["lead_topic"] = from_lead["id"]
    # a report on the topic is the first material; when it ends, the topic's first 研究现状 is written by itself
    ids["topic_report"] = s.run_of(post(f"/api/research-topics/{topic['id']}/report", 202, {"depth": "standard"}))
    s.wait(ids["topic_report"])
    s.settle()
    post(f"/api/research-topics/{topic['id']}/notes", 201, {"text": "先看工具选择"})
    ids["note"] = post(f"/api/research-topics/{topic['id']}/notes", 201, {"text": "再看参数"})["notes"][-1]["id"]
    ids["open"] = post(f"/api/research-topics/{topic['id']}/open", 201, {"text": "存多久？"})["open"][-1]["id"]
    patch(f"/api/research-topics/{topic['id']}/open/{ids['open']}", {"done": True})
    ids["question_run"] = s.run_of(
        post(f"/api/agent-questions/{ids['question']}/dig", 202, {"time_range": "week", "depth": "quick"})
    )
    s.wait(ids["question_run"])
    s.settle()
    ids["dig_run"] = s.run_of(
        post(f"/api/research-topics/{ids['lead_topic']}/dig", 202, {"time_range": "month", "depth": "deep"})
    )
    s.wait(ids["dig_run"])
    s.settle()
    patch(f"/api/research-topics/{ids['lead_topic']}", {"status": "archived", "why": "先放一放"})
    # asked for by hand: the second version, which says of each earlier statement whether it still stands
    ids["synthesis_run"] = s.run_of(post(f"/api/research-topics/{topic['id']}/synthesize", 202))
    s.wait(ids["synthesis_run"])

    # 6. with a model: articles to extract from, a scan that judges, analyses, extracts and tidies
    s.step()
    model.pages["blog.example.com/agent-memory-again"] = AGAIN_PAGE
    model.pages["tech.meituan.com/eval"] = MEITUAN_PAGE
    saved = [
        unwrap(post("/api/items/from-url", 201, {"url": url, "analyze": False, "fetch": True})) for url in ARTICLE_URLS
    ]
    ids["first"], ids["again"], ids["case_article"] = (row["id"] for row in saved)
    post(f"/api/items/{ids['again']}/open")
    s.model_on(True)
    for row in saved:  # asked for one by one: judged, analysed, and what is first hand is taken into cards
        post(f"/api/items/{row['id']}/analyze")
    post(f"/api/items/{item}/analyze")  # the repo again, this time by the model: a tool card comes out of it
    ids["import_run"] = s.run_of(post("/api/kb/docs", 202, {"markdown": DOC_TEXT, "url": DOC_URL, "edition": "第二版"}))
    s.wait(ids["import_run"])
    ids["live_scan"] = s.scan(scope="agent", question="Agent Memory 新方法", time_range="week")
    model.down = True
    ids["failed_run"] = s.run_of(post("/api/research", 202, {"question": "这次会失败的问题", "depth": "quick"}))
    assert s.wait(ids["failed_run"])["status"] == "failed"
    ids["failed_synth"] = s.run_of(post(f"/api/research-topics/{topic['id']}/synthesize", 202))
    ended = s.wait(ids["failed_synth"])
    assert ended["status"] == "failed", [event["message"] for event in ended["events"]][-4:]
    model.down = False

    # 7. no model again: the reading layer (an explainer with a question, two conversations, two trails)
    s.step()
    s.model_on(False)
    ids["retried"] = s.run_of(post(f"/api/runs/{ids['failed_run']}/retry", 202))
    s.wait(ids["retried"])
    explainer = unwrap(post(f"/api/items/{paper}/explainer", None, {"force": False}))
    ids["explainer"] = explainer["id"]
    post(f"/api/items/{paper}/tutor/messages", 201, {"content": "它和 MemGPT 有什么区别？"})
    conversation = unwrap(post("/api/conversations", 201, {}))
    ids["conversation"] = conversation["id"]
    post(f"/api/conversations/{ids['conversation']}/messages", None, {"content": "Agent 评测怎么做？"})
    about = unwrap(post("/api/conversations", 201, {"context_type": "topic", "context_id": topic["id"]}))
    ids["conversation_about"] = about["id"]
    post(f"/api/conversations/{ids['conversation_about']}/messages", None, {"content": "评测维度怎么定？"})
    on_report = unwrap(post("/api/conversations", 201, {"context_type": "report", "context_id": ids["run"]}))
    ids["conversation_report"] = on_report["id"]
    ids["conversation_about"] = about["id"]
    steps = [
        {"kind": "item", "label": "acme/agent-memory", "ref": {"id": item}},
        {"kind": "item", "label": "Introducing Example Model 3", "ref": {"id": article}},
        {"kind": "topic", "label": "怎么评 Agent 的记忆？", "ref": {"id": topic["id"]}},
    ]
    trail = unwrap(post("/api/trails", 201, {"steps": steps}))
    ids["trail"] = trail["id"]
    patch(f"/api/trails/{ids['trail']}", {"saved": True, "name": "记忆这条线"})
    text_trail = unwrap(post("/api/trails", 201, {"steps": steps[:2], "page": "text"}))
    ids["text_trail"] = text_trail["id"]

    # 8. the studio: a template with two slides made from it, a deck from the report, a 成稿, a 回顾, a backup
    s.step()
    upload = sample_template(s.tmp / "template.pptx")
    kind = "application/vnd.openxmlformats-officedocument.presentationml.presentation"
    deck = unwrap(post("/api/slides/decks", 201, files={"file": ("模板.pptx", upload, kind)}))
    ids["deck"] = deck["id"]
    patch(f"/api/slides/decks/{ids['deck']}", {"keep_template_slides": False, "title": "评测培训"})
    for body in ({"question": "Agent 评测有哪些做法？"}, {"question": "成对比较怎么用？", "instruction": "举一个例子"}):
        s.wait(s.run_of(post(f"/api/slides/decks/{ids['deck']}/slides", 202, body)))
    slides = get(f"/api/slides/decks/{ids['deck']}")["slides"]
    if len(slides) > 1:
        patch(f"/api/slides/{slides[-1]['id']}", {"position": 1})
    ids["slide"] = slides[-1]["id"]
    revised = post(f"/api/slides/{ids['slide']}/revise", 202, {"instruction": "只留两条"})
    s.wait(s.run_of(revised))
    plan = get(f"/api/slides/decks/plan/{ids['run']}")["pages"]
    form = {
        "report_id": ids["run"],
        "pages": json.dumps(plan[:1], ensure_ascii=False),
        "template_deck_id": ids["deck"],
        "title": "给演讲的",
    }
    from_report = unwrap(post("/api/slides/decks/from-report", 202, data=form))
    ids["from_report"] = from_report["id"]
    for run in from_report.get("runs", []):
        s.wait(run["id"])
    review = post("/api/reviews", 202, {"days": 7})
    ids["review_run"] = s.run_of(review)
    s.wait(ids["review_run"])
    s.settle()
    backup = unwrap(post("/api/backups", 201))
    ids["backup"] = backup.get("name", "")
    for copy in (s.tmp / "data" / "backups").glob("*.db"):  # the list is ordered and dated by the file's own time
        os.utime(copy, (EPOCH.timestamp(), EPOCH.timestamp()))

    # 9. the tree by hand around what the model made
    s.step()
    machine = [card for root in get("/api/kb/tree")["roots"] for card in _cards_under(root)]
    assert machine, "the model's round left no card"
    chosen = next(
        (node for node in machine if node["points"] and node["stale"]), next(node for node in machine if node["points"])
    )
    ids["card"], ids["stale_card"] = chosen["id"], chosen["id"]
    ids["branch"] = chosen["parent_id"]
    hand = unwrap(post("/api/kb/nodes", 201, {"parent_id": ids["branch"], "kind": "branch", "name": "手工分支"}))
    ids["hand_branch"] = hand["id"]
    bench = unwrap(
        post(
            "/api/kb/nodes",
            201,
            {
                "parent_id": ids["hand_branch"],
                "kind": "card",
                "card_kind": "benchmark",
                "name": "AgentBench",
                "name_en": "AgentBench",
            },
        )
    )
    ids["benchmark_card"] = bench["id"]
    patch(f"/api/kb/nodes/{ids['card']}", {"starred": True})
    patch(f"/api/kb/nodes/{ids['hand_branch']}", {"name": "手工分支（改过）"})
    point = unwrap(
        post(
            "/api/kb/points",
            201,
            {"text": "让评审先各写理由再打分。", "card_id": ids["card"], "item_id": benchmark, "quote": "成对比较"},
        )
    )
    ids["point"] = point["id"]
    patch(f"/api/kb/points/{ids['point']}", {"starred": True, "facet": "limit"})
    fresh = post(
        "/api/kb/points",
        201,
        {
            "text": "先各写理由再打分，比较才稳。",
            "new_card": {"parent_id": ids["hand_branch"], "card_kind": "method", "name": "先写理由"},
            "facet": "steps",
            "item_id": benchmark,
            "quote": "成对比较",
        },
    )
    ids["fresh_card"] = fresh["card"]["id"]
    cases = get("/api/kb/cases?limit=12")
    for index, row in enumerate(cases["cases"][:2]):
        patch(f"/api/kb/cases/{row['id']}", {"starred": True} if index == 0 else {"status": "rejected"})
    if cases["cases"]:
        ids["case"] = cases["cases"][0]["id"]
    post(f"/api/kb/nodes/{ids['fresh_card']}/open")
    post(f"/api/research-topics/{ids['topic']}/cards", 201, {"node_id": ids["card"]})
    post(f"/api/research-topics/{ids['lead_topic']}/cards", 201, {"node_id": ids["fresh_card"]})
    detail = get(f"/api/research-topics/{ids['topic']}")
    claims = detail.get("claims") or detail["topic"].get("claims") or []
    if claims:
        ids["claim"] = claims[0]["id"]
        patch(f"/api/research-topics/claims/{ids['claim']}", {"state": "confirmed"})
    proposals = get("/api/kb/proposals")["proposals"]
    for index, proposal in enumerate(proposals[:2]):
        post(f"/api/kb/proposals/{proposal['id']}/{'apply' if index == 0 else 'dismiss'}")
    s.step()

    # 10. a run cancelled while it runs: the model holds its first call until the cancel has landed
    s.step()
    s.model_on(True)
    model.hold = threading.Event()
    cancelled = s.run_of(post("/api/research", 202, {"question": "写到一半会被取消的问题", "depth": "quick"}))
    deadline = time.time() + 10
    while not model.hold.is_set() and time.time() < deadline:
        time.sleep(0.02)
    assert model.hold.is_set()
    post(f"/api/runs/{cancelled}/cancel", 200)
    model.release.set()
    ended = s.wait(cancelled)
    assert ended["status"] == "cancelled", ended["status"]
    model.hold = None
    ids["cancelled"] = cancelled
    s.model_on(True)  # as the day really ends: a model configured
    return {**ids, "n": "1", "asset": "none.png"}


def _cards_under(node: dict[str, Any]) -> list[dict[str, Any]]:
    """The cards in a branch of the tree, as the tree draws them, in reading order."""
    mine = [node] if node["kind"] == "card" else []
    return mine + [card for child in node["children"] for card in _cards_under(child)]


def seed(client: TestClient, model: SeedModel, clock: Clock, tmp: Path, web: Any) -> tuple[dict[str, Any], Seed]:
    s = Seed(client, model, clock, tmp, web)
    try:
        return journey(s), s
    except AssertionError:
        if os.environ.get("CONTRACT_DUMP"):  # what came back before the journey broke
            _dump(
                os.environ["CONTRACT_DUMP"],
                {"ids": s.ids, "raw": s.raw, "asked": model.asked, "unanswered": model.unanswered},
            )
        raise


def _dump(path: str, what: dict[str, Any]) -> None:
    Path(path).write_text(json.dumps(what, ensure_ascii=False, indent=1, default=str), encoding="utf-8")

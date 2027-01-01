"""The knowledge layer: a tree of branches and cards, the points on them and the practice cases.

Two steps turn a collected item into knowledge. The intake judgement says whether an item is about 搭建, about
测评 or about neither, and whether its author did the work. The signal then says whether a paper or a repository
is worth a model call at all (``services/signal.py``). Only what passes is analysed, which happens in
``services/analysis.py``. The extraction then takes the statements of a first-hand article as points onto cards,
and records the article as a practice case when it reports what a team did. The tree above the cards is a
taxonomy (``app/taxonomy.py``): the model files each card by the definitions, and after every scan one round
of tidying keeps the tree readable (``tidy``): proposals for the reader, and a 导语 for each branch.
"""

from __future__ import annotations

import contextvars
import json
import logging
import math
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import timedelta
from typing import Any

from sqlalchemy import and_, delete, func, or_, select, update
from sqlalchemy.orm import Session

from app import taxonomy
from app.base.llm import LLMError
from app.base.preferences import get_preferences
from app.base.search.base import relevance_terms
from app.base.utils import iso, name_key, similarity, squash_ws, truncate, utcnow
from app.models import (
    Item,
    ItemContent,
    KbCase,
    KbDoc,
    KbDocPlace,
    KbDocRef,
    KbDocSection,
    KbExtraction,
    KbNode,
    KbPoint,
    KbProposal,
    KbSighting,
    kb_case_cards,
    kb_node_items,
    kb_node_tags,
)
from app.prompts import (
    CASE_FILING_SYSTEM,
    CASE_JUDGE_SYSTEM,
    CHECK_SYSTEM,
    EXTRACT_SYSTEM,
    FILING_SYSTEM,
    INTAKE_SYSTEM,
    LEAD_SYSTEM,
    SPLIT_SYSTEM,
    STALE_SYSTEM,
)
from app.publishers import PUBLISHERS, publisher_name
from app.services import signal
from app.services.knowledge import contains_any, match_parts

logger = logging.getLogger(__name__)

FOCUS = ("build", "eval")
FOCUS_LABEL = {"build": "搭建", "eval": "测评", "background": "背景"}
FIRST_HAND_TYPES = ("paper", "repo", "model")
JUDGE_BATCH = 20
# What a page has to give before an article is taken from it rather than from its search snippet
TEXT_MIN_CHARS = 2000
# How long a page that would not come is left alone before it is asked for again
FETCH_RETRY = timedelta(days=7)
# How many articles are asked about at one time; the tree is read again between batches
EXTRACT_CHUNK = 12

CARD_KINDS = {"architecture": "架构卡", "method": "方法卡", "tool": "工具卡", "benchmark": "基准卡"}
# The facets of each kind of card, in the order they are read. 相关文章与仓库 and 使用案例 are lists, not text.
FACETS = {
    "architecture": ("principle", "scenario", "limit"),
    "method": ("principle", "steps", "strength", "limit"),
    "tool": ("principle", "capability", "setup", "license", "limit"),
    "benchmark": ("principle", "composition", "scores", "issues", "limit"),
}
FACET_LABEL = {
    "principle": "原理",
    "capability": "能做什么",  # 能测什么 on a tool that evaluates, see facet_label
    "scenario": "适用场景",
    "limit": "局限",
    "steps": "步骤",
    "strength": "优点",
    "setup": "怎么接入",
    "license": "开源还是收费",
    "composition": "构成与指标",
    "scores": "当前成绩",
    "issues": "已知问题",
}
# What the model calls a facet, to the key it is stored under
FACET_KEYS = {
    "原理": "principle",
    "适用场景": "scenario",
    "场景": "scenario",
    "场景与问题": "scenario",
    "局限": "limit",
    "局限性": "limit",
    "步骤": "steps",
    "优点": "strength",
    "优势": "strength",
    "能做什么": "capability",
    "能测什么": "capability",
    "怎么接入": "setup",
    "接入方式": "setup",
    "开源还是收费": "license",
    "开源与收费": "license",
    "构成与指标": "composition",
    "当前成绩": "scores",
    "成绩": "scores",
    "已知问题": "issues",
    "思路": "approach",
    "结果与数字": "results",
    "自己说的局限": "limits",
}
CASE_FACETS = (("scenario", "场景与问题"), ("approach", "思路"), ("results", "结果与数字"), ("limits", "自己说的局限"))
CASE_FACET_KEYS = tuple(key for key, _ in CASE_FACETS)
STATE_LABEL = {"single": "单一来源", "cross": "已交叉验证", "unverified": "未证实"}
# What a card's sources are, hardest evidence first: a card with a paper among its sources is a paper's card
SOURCE_LABEL = {"hand": "一手", "paper": "论文", "repo": "开源"}
# How many cards a sub-category may hold before the model is asked for a split (ADR 0002, rule 3)
SPLIT_AT = 12
# 具体案例 under both roots: cases hang there, and nothing else
CASE_KEYS = tuple(f"{focus}.case" for focus in FOCUS)

_EVAL_WORDS = (
    "eval",
    "benchmark",
    "judge",
    "评测",
    "测评",
    "评估",
    "基准",
    "swe-bench",
    "pass@",
    "observability",
    "可观测",
    "leaderboard",
    "榜单",
)
_BUILD_WORDS = (
    "agent",
    "智能体",
    "架构",
    "搭建",
    "构建",
    "framework",
    "框架",
    "mcp",
    "tool",
    "工具调用",
    "memory",
    "记忆",
    "context",
    "上下文",
    "harness",
    "workflow",
    "多智能体",
    "rag",
    "coding",
)


# -- names and places ----------------------------------------------------------------
def facet_label(key: str, node: KbNode | None = None) -> str:
    if key == "capability" and node is not None and node.focus == "eval":
        return "能测什么"
    return FACET_LABEL.get(key, key)


def is_card(node: KbNode) -> bool:
    return node.kind == "card"


def is_fresh(node: KbNode) -> bool:
    """A card the machine made that the reader has not opened yet: 待整理."""
    return node.kind == "card" and node.origin == "ai" and node.opened_at is None


def is_new(node: KbNode) -> bool:
    """A branch the machine grew that the reader has not opened yet: marked 新增 until then."""
    return node.kind == "branch" and node.origin == "ai" and node.opened_at is None


def is_grown(node: KbNode) -> bool:
    """A branch that is not in the designed taxonomy: the machine grew it, or the reader made it."""
    return node.kind == "branch" and node.key not in taxonomy.SLOTS and not taxonomy.is_unsorted(node)


def active_nodes(session: Session) -> list[KbNode]:
    return list(
        session.execute(
            select(KbNode).where(KbNode.status == "active").order_by(KbNode.sort_order, KbNode.created_at)
        ).scalars()
    )


def _child_map(nodes: list[KbNode]) -> dict[str, list[KbNode]]:
    known = {node.id for node in nodes}
    roots = {node.focus: node.id for node in nodes if node.parent_id is None}
    children: dict[str, list[KbNode]] = {}
    # branches before cards, so that a category is read above the cards beside it
    for node in sorted(nodes, key=lambda row: (row.kind != "branch", row.sort_order, row.created_at)):
        parent = node.parent_id if node.parent_id in known else roots.get(node.focus)
        if parent and parent != node.id:
            children.setdefault(parent, []).append(node)
    return children


def root(session: Session, focus: str) -> KbNode | None:
    stmt = select(KbNode).where(KbNode.parent_id.is_(None), KbNode.status == "active")
    if focus in FOCUS:
        stmt = stmt.where(KbNode.focus == focus)
    return session.execute(stmt.order_by(KbNode.sort_order)).scalars().first()


def find_card(session: Session, name: str | None, *, include_archived: bool = True) -> KbNode | None:
    """The card a name stands for, by name, English name or alias. A branch is never the answer."""
    wanted = name_key(name)
    if not wanted:
        return None
    stmt = select(KbNode).where(KbNode.kind == "card")
    if not include_archived:
        stmt = stmt.where(KbNode.status == "active")
    nodes = list(session.execute(stmt).scalars())
    for node in nodes:  # the name itself before an alias, so a name is not taken by a looser match
        if name_key(node.name) == wanted:
            return node
    for node in nodes:
        if wanted in {name_key(label) for label in (node.name_en, *(node.aliases or []))}:
            return node
    return None


def find_parent(session: Session, name: str | None) -> KbNode | None:
    """The active branch or card a name stands for, to hang something under.

    A name is taken as it is first. Then a branch whose name is part of what was said is taken (``harness
    工程`` for the branch ``harness``), the longest such name first, so that a card lands in its branch rather
    than at the root for want of the exact word."""
    wanted = name_key(name)
    if not wanted:
        return None
    nodes = active_nodes(session)
    for node in nodes:
        if name_key(node.name) == wanted:
            return node
    for node in nodes:
        if wanted in {name_key(label) for label in (node.name_en, *(node.aliases or []))}:
            return node
    contained = [
        node
        for node in nodes
        if node.kind == "branch" and len(name_key(node.name)) >= 3 and name_key(node.name) in wanted
    ]
    return max(contained, key=lambda node: len(name_key(node.name))) if contained else None


def load_node(session: Session, node_id: str) -> KbNode:
    node = session.get(KbNode, node_id)
    if node is None or node.status != "active":
        raise LookupError("卡片不存在")
    return node


def descendants(session: Session, node_ids: list[str]) -> set[str]:
    parents = dict(session.execute(select(KbNode.id, KbNode.parent_id)).all())
    children: dict[str, list[str]] = {}
    for child, parent in parents.items():
        if parent:
            children.setdefault(parent, []).append(child)
    found: set[str] = set()
    stack = list(node_ids)
    while stack:
        for child in children.get(stack.pop(), []):
            if child not in found:
                found.add(child)
                stack.append(child)
    return found


def _path_of(by_id: dict[str, KbNode], node: KbNode) -> list[str]:
    path: list[str] = []
    seen = {node.id}
    current = by_id.get(node.parent_id) if node.parent_id else None
    while current is not None and current.id not in seen:
        path.append(current.name)
        seen.add(current.id)
        current = by_id.get(current.parent_id) if current.parent_id else None
    return path[::-1]


def node_path(session: Session, node: KbNode) -> list[str]:
    """The names of the node's ancestors from the root down to its parent."""
    by_id = {row.id: row for row in session.execute(select(KbNode)).scalars()}
    return _path_of(by_id, node)


def seed_tree(session: Session) -> bool:
    """Create the two roots and, on a fresh database, every designed category. On a database that already has a
    tree, give the branches that exist their key, definition and order (``taxonomy.sync``). Returns whether the
    tree was made now."""
    fresh = not session.execute(select(func.count()).select_from(KbNode)).scalar_one()
    taxonomy.sync(session)
    if fresh:
        for key in taxonomy.SLOTS:
            taxonomy.ensure(session, key)
        session.flush()
    return fresh


def outline(session: Session) -> str:
    """The categories a card may be filed under, each with its key and definition, for the model to choose by.
    具体案例 is left out: cases hang there, not cards."""
    return taxonomy.outline(session, skip=CASE_KEYS)


# -- intake judgement ----------------------------------------------------------------
@dataclass
class JudgeOutcome:
    judged: int = 0
    focus: dict[str, int] = field(default_factory=dict)


def rule_judge(item: Item) -> tuple[str, bool, str]:
    """The judgement by keywords, for demo mode and for a model that cannot be reached."""
    text = f"{item.title} {item.snippet}".lower()
    if any(word in text for word in _EVAL_WORDS):
        focus = "eval"
    elif any(word in text for word in _BUILD_WORDS):
        focus = "build"
    else:
        focus = "background"
    return focus, item.source_type in FIRST_HAND_TYPES or bool(item.publisher), "按关键词判断"


def _needs_judgement(item: Item, demo: bool) -> bool:
    """Not judged yet, or judged by the rules only and there is a model now."""
    if not item.focus:
        return True
    return not demo and ((item.extra or {}).get("intake") or {}).get("by") == "rule"


def judge_by_rules(session: Session, items: list[Item]) -> int:
    """Mark items that were never judged by the keywords, so that every item carries a judgement.

    The model judges one of them when it comes up for analysis: a judgement by the rules is asked again."""
    count = 0
    for item in items:
        if item.focus:
            continue
        focus, first_hand, reason = rule_judge(item)
        _write_judgement(item, focus, first_hand, "rule", reason)
        count += 1
    session.flush()
    return count


def _write_judgement(item: Item, focus: str, first_hand: bool, by: str, reason: str) -> None:
    item.focus, item.first_hand, item.judged_at = focus, first_hand, utcnow()
    extra = dict(item.extra or {})
    extra["intake"] = {"by": by, "reason": truncate(squash_ws(reason), 80)}
    item.extra = extra


def _thinking(services: Any, on: bool) -> dict[str, Any]:
    """What asks GLM to think before answering, or not. Other providers get nothing they might refuse."""
    if not str(getattr(services.settings, "provider_key", "")).startswith("glm"):
        return {}
    return {"thinking": {"type": "enabled" if on else "disabled"}}


def _judge_prompt(batch: list[Item]) -> str:
    payload = [
        {
            "id": item.id,
            "title": item.title,
            "source": f"{item.source_name}（{item.source_type}）",
            "author": (item.author or "").split(",")[0].strip() or publisher_name(item.publisher),
            "published_at": iso(item.published_at),
            "snippet": truncate(item.snippet, 180),
        }
        for item in batch
    ]
    return "判断以下材料：\n" + json.dumps(payload, ensure_ascii=False)


def judge_items(
    services: Any,
    session: Session,
    items: list[Item],
    *,
    emit: Callable[..., None] | None = None,
    run_id: str | None = None,
) -> JudgeOutcome:
    """Say of each item whether it is about 搭建, about 测评 or about neither, and whether its author did the work.

    One request covers twenty items, which keeps it cheap enough to judge everything that comes in. The
    requests go out at the same time and each answer is written as it comes back. An item the model left out
    or could not be asked about stays unjudged, and the next run asks again.
    """
    outcome = JudgeOutcome()
    todo = [item for item in items if _needs_judgement(item, services.is_demo)]
    if not todo:
        return outcome
    batches = [todo[start : start + JUDGE_BATCH] for start in range(0, len(todo), JUDGE_BATCH)]
    if emit:
        emit("status", f"判断 {len(todo)} 条属于搭建、测评还是背景")

    def ask(prompt: str | None, batch: list[Item]) -> Any:
        if prompt is None:
            return [
                {"id": item.id, **dict(zip(("focus", "first_hand", "reason"), rule_judge(item), strict=True))}
                for item in batch
            ]
        # A judgement needs no long reasoning: with it a batch costs twice as much and is no steadier.
        # A low temperature keeps the answer the same from one run to the next.
        return services.analysis_llm.complete_json(
            INTAKE_SYSTEM, prompt, temperature=0.2, extra_body=_thinking(services, False)
        )

    # Nothing is written while the model thinks: one connection holding its write keeps every other out.
    prompts = [None if services.is_demo else _judge_prompt(batch) for batch in batches]
    session.commit()
    workers = 1 if services.is_demo else min(services.settings.analysis_workers, len(batches))
    with (
        services.usage.scope("analysis", run_id),
        ThreadPoolExecutor(max_workers=workers, thread_name_prefix="hub-judge") as pool,
    ):
        # A pool thread starts with an empty context, so the scope is copied in for these calls to be booked.
        queued = [
            (batch, prompt, pool.submit(contextvars.copy_context().run, ask, prompt, batch))
            for batch, prompt in zip(batches, prompts, strict=True)
        ]
        for batch, prompt, future in queued:
            try:
                data = future.result()
            except LLMError as exc:
                logger.warning("intake judgement failed: %s", exc)
                if emit:
                    emit("warn", f"入库判断失败：{exc}")
                continue
            rows = data.get("items") if isinstance(data, dict) else data
            answers = {str(row.get("id")): row for row in (rows or []) if isinstance(row, dict)}
            for item in batch:
                row = answers.get(item.id)
                if row is None:
                    continue
                focus = squash_ws(str(row.get("focus") or "")).lower()
                focus = focus if focus in (*FOCUS, "background") else "background"
                # A paper, a repository and a model card describe their authors' own work whatever a summary says.
                first_hand = item.source_type in FIRST_HAND_TYPES or row.get("first_hand") is True
                by = "rule" if prompt is None else "model"
                _write_judgement(item, focus, first_hand, by, str(row.get("reason") or ""))
                outcome.judged += 1
                outcome.focus[focus] = outcome.focus.get(focus, 0) + 1
            session.commit()
    return outcome


UNJUDGED_CHUNK = JUDGE_BATCH * 2  # what one look of the scheduler takes


def unjudged_official(session: Session, *, limit: int = UNJUDGED_CHUNK) -> list[Item]:
    """Articles from an official source, of the half year the tree keeps, that the model has not judged yet,
    newest first. They are judged as they come in and do not wait for a scan (ADR 0006): one brought in by the
    poll on opening, by a backfill or by a scan that failed before its judgement would otherwise keep its
    judgement by the keywords for good."""
    since = utcnow() - signal.HALF_YEAR
    return list(
        session.execute(
            select(Item)
            .where(
                func.coalesce(Item.publisher, "") != "",
                func.coalesce(func.json_extract(Item.extra, "$.intake.by"), "") != "model",
                func.coalesce(Item.published_at, Item.created_at) >= since,
            )
            .order_by(func.coalesce(Item.published_at, Item.created_at).desc())
            .limit(limit)
        ).scalars()
    )


# -- extraction ----------------------------------------------------------------------
@dataclass
class ExtractOutcome:
    items: int = 0
    points: int = 0
    cards: list[str] = field(default_factory=list)
    cases: int = 0
    failed: list[str] = field(default_factory=list)
    stale: int = 0  # older statements the new articles showed to be 过时 (``mark_stale``)

    def summary(self) -> dict[str, Any]:
        return {"items": self.items, "points": self.points, "cards": self.cards, "cases": self.cases}


def extractable(item: Item) -> bool:
    """An analysed first-hand article on a 关注点 whose source the signal let through and that is not older
    than half a year: the only kind of item the knowledge layer is made of."""
    return item.analysis_status == "done" and item.focus in FOCUS and bool(item.first_hand) and signal.supports(item)


def has_text(session: Session, item: Item) -> bool:
    """Whether the article's own page was read with something to take: at least ``TEXT_MIN_CHARS`` characters
    and twice what the search snippet held. A paper's abstract alone is the snippet it came from."""
    content = session.get(ItemContent, item.id)
    if content is None or content.status not in ("ok", "partial"):
        return False
    return len(content.text) >= TEXT_MIN_CHARS and len(content.text) >= 2 * len(item.snippet or "")


def _taken_from_text(session: Session, item: Item, done: KbExtraction) -> bool:
    """Whether an extraction had the article's page. A record older than the rule does not say: then the page
    was there if it had been read before the tree asked."""
    stats = done.stats or {}
    if "from_text" in stats:
        return bool(stats["from_text"])
    content = session.get(ItemContent, item.id)
    return content is not None and content.fetched_at <= done.created_at and has_text(session, item)


def needs_extraction(session: Session, item: Item) -> bool:
    """An article is asked for its knowledge when it never was, or when it was asked from a search snippet and
    its page has been read since. One asked from its page is not asked again."""
    done = session.get(KbExtraction, item.id)
    if done is None:
        return True
    return not _taken_from_text(session, item, done) and has_text(session, item)


def to_extract(session: Session, items: list[Item]) -> list[Item]:
    """Among ``items``, the articles the tree asks for its knowledge."""
    return [item for item in items if extractable(item) and needs_extraction(session, item)]


def fetch_text(
    services: Any, session: Session, items: list[Item], *, emit: Callable[..., None] | None = None
) -> dict[str, int]:
    """Read the page of each article the tree is about to ask, when the article holds nothing but its search
    snippet: a point taken from a snippet rests on an abstract. Pages are read one after another, and one that
    does not come costs nothing but itself.

    Returns how many pages were read with something in them (``read``), how many gave too little (``thin``),
    how many did not come (``failed``), and how many were left alone because their page did not come this week
    (``skipped``)."""
    from app.services.ingest import store_content

    counts = {"read": 0, "thin": 0, "failed": 0, "skipped": 0}
    todo = []
    for item in items:
        if has_text(session, item):
            continue
        content = session.get(ItemContent, item.id)
        if item.content_status == "failed" and content is not None and content.fetched_at > utcnow() - FETCH_RETRY:
            counts["skipped"] += 1
            continue
        todo.append(item)
    if not todo:
        return counts
    if emit:
        emit("status", f"先取 {len(todo)} 篇文章的全文")
    for item in todo:
        page = services.fetcher.fetch(item.url, max_chars=60000)
        store_content(session, item, page)
        session.commit()
        if has_text(session, item):
            counts["read"] += 1
        elif page.status == "failed":
            counts["failed"] += 1
        else:
            counts["thin"] += 1
    if emit and (counts["read"] or counts["failed"]):
        emit("status", f"取到全文 {counts['read']} 篇" + (f"，{counts['failed']} 篇没取到" if counts["failed"] else ""))
    return counts


def _team(item: Item, practice: dict[str, Any] | None) -> str:
    named = squash_ws(str((practice or {}).get("team") or ""))
    first_author = (item.author or "").split(",")[0].strip()
    return truncate(named or publisher_name(item.publisher) or first_author or item.source_name or "未知团队", 128)


def _extract_prompt(session: Session, item: Item) -> str:
    from app.services.analysis import material_for  # here: analysis imports demo, which imports analysis

    content = session.get(ItemContent, item.id)
    basis, text = material_for(item, content, 6000)
    analysis = (item.analysis.data if item.analysis else None) or {}
    evidence = analysis.get("evidence") if isinstance(analysis.get("evidence"), dict) else {}
    payload = {
        "id": item.id,
        "title": item.title,
        "source": f"{item.source_name}（{item.source_type}）",
        "author": (item.author or "").split(",")[0].strip() or publisher_name(item.publisher),
        "published_at": iso(item.published_at),
        "material_basis": basis,
        "text": text,
        "summary": analysis.get("summary") or "",
        "key_points": analysis.get("key_points") or [],
        "facts": evidence.get("facts") or [],
    }
    return f"今天日期：{utcnow():%Y-%m-%d}\n\n现有分类：\n{outline(session)}\n\n一手文章：\n" + json.dumps(
        payload, ensure_ascii=False
    )


_ABOUT_MATERIAL = ("材料未", "材料里没有", "材料中没有", "材料中未见", "未经第三方验证", "未经核实", "材料缺")


def _is_about_material(text: str) -> bool:
    """A statement about the article (what it leaves out, what was not checked) is not a point about the thing."""
    return text.startswith("材料") or any(mark in text for mark in _ABOUT_MATERIAL)


def _rows(value: Any, limit: int) -> list[dict[str, Any]]:
    """The statements of one facet or field, as dictionaries whatever shape the model used."""
    entries = value if isinstance(value, list) else ([] if value is None else [value])
    rows: list[dict[str, Any]] = []
    for entry in entries:
        if isinstance(entry, dict) and squash_ws(str(entry.get("text") or "")):
            rows.append(entry)
        elif isinstance(entry, str) and squash_ws(entry):
            rows.append({"text": entry})
        if len(rows) >= limit:
            break
    return rows


def _facet_of(row: dict[str, Any], allowed: tuple[str, ...]) -> str:
    """The facet a statement belongs to: the one the model named if the owner has it, else the first."""
    named = FACET_KEYS.get(squash_ws(str(row.get("facet") or "")), "")
    return named if named in allowed else allowed[0]


def _write_points(
    session: Session,
    rows: list[dict[str, Any]],
    *,
    item: Item | None,
    node: KbNode | None = None,
    case: KbCase | None = None,
    facet: str = "",
) -> list[KbPoint]:
    """Append statements as the points of a card's facets or of a case's fields. One that is already there in
    the same words is not written twice."""
    if not rows or (node is None) == (case is None):
        return []
    allowed = CASE_FACET_KEYS if case is not None else FACETS[node.card_kind]
    column, owner_id = (KbPoint.node_id, node.id) if node is not None else (KbPoint.case_id, case.id)
    existing = {name_key(text) for (text,) in session.execute(select(KbPoint.text).where(column == owner_id))}
    written: list[KbPoint] = []
    per_facet: dict[str, int] = {}
    for row in rows:
        chosen = FACET_KEYS.get(squash_ws(str(row.get("facet") or "")), "")
        # the facet the statement names, else the one the caller is filling (a case's field), else the first
        point_facet = chosen if chosen in allowed else (facet if facet in allowed else allowed[0])
        text = truncate(squash_ws(str(row.get("text") or "")), 300)
        key = name_key(text)
        if not key or key in existing or per_facet.get(point_facet, 0) >= 6 or _is_about_material(text):
            continue
        point = KbPoint(
            node_id=node.id if node is not None else None,
            case_id=case.id if case is not None else None,
            facet=point_facet,
            text=text,
            quote=truncate(squash_ws(str(row.get("quote") or "")), 240),
            state="single",
            item_id=item.id if item is not None else None,
            sort_order=per_facet.get(point_facet, 0),
        )
        session.add(point)
        session.flush()
        per_facet[point_facet] = per_facet.get(point_facet, 0) + 1
        existing.add(key)
        written.append(point)
    return written


def _link(session: Session, table: Any, **values: str) -> None:
    conditions = [getattr(table.c, name) == value for name, value in values.items()]
    if session.execute(select(1).where(*conditions)).first() is None:
        session.execute(table.insert().values(**values))


def clear_extraction(session: Session, item_id: str) -> None:
    """Remove what an earlier extraction of this article wrote: its points, its case and its links."""
    session.execute(delete(KbPoint).where(KbPoint.item_id == item_id))
    session.execute(delete(KbSighting).where(KbSighting.item_id == item_id))
    session.execute(delete(KbCase).where(KbCase.item_id == item_id))
    session.execute(delete(kb_node_items).where(kb_node_items.c.item_id == item_id))
    session.execute(delete(KbExtraction).where(KbExtraction.item_id == item_id))
    session.flush()


def _hangable(session: Session, node: KbNode | None) -> KbNode | None:
    """Whether a card may hang under a node: under a sub-category or deeper, never directly under a root or a
    category of the first level, and not in 待归类 by the model's own choice."""
    if node is None or node.kind != "branch" or taxonomy.is_unsorted(node) or node.key.startswith(CASE_KEYS):
        return None
    return node if taxonomy.depth(session, node) >= 2 else None


def _grow_branch(session: Session, proposal: Any, *, min_depth: int = 2) -> KbNode | None:
    """A sub-category the model proposes because nothing fits, made under the category it names. That one must be
    at least a sub-category itself (``min_depth``), so the machine never adds a category of the first level. One
    the reader deleted is not made again."""
    if not isinstance(proposal, dict):
        return None
    name = truncate(squash_ws(str(proposal.get("name") or "")), 40)
    definition = truncate(squash_ws(str(proposal.get("definition") or "")), 160)
    if not name or not definition:
        return None
    under = taxonomy.by_key(session, str(proposal.get("under") or ""))
    if under is None or under.kind != "branch" or taxonomy.depth(session, under) < min_depth:
        return None
    key = name_key(name)
    rows = session.execute(select(KbNode).where(KbNode.parent_id == under.id, KbNode.kind == "branch")).scalars()
    for row in rows:
        if name_key(row.name) == key:
            return row if row.status == "active" else None
    node = KbNode(parent_id=under.id, focus=under.focus, kind="branch", name=name, definition=definition, origin="ai")
    session.add(node)
    session.flush()
    node.key = f"g-{node.id}"
    session.flush()
    return node


def _parent_for(session: Session, concept: dict[str, Any], item: Item | None, *, focus: str = "") -> KbNode | None:
    """Where a new card hangs: the category the model named by key, when a card may hang under it. A name that
    stands for a card means the category that card sits in. A category the model proposes is made. Else 待归类.
    A 成稿 names the 关注点 itself (``focus``), having no item (ADR 0010)."""
    top = root(session, focus or (item.focus if item is not None else "")) or root(session, FOCUS[0])
    if top is None:
        return None
    named = squash_ws(str(concept.get("parent") or ""))
    # a designed category that does not exist yet is made for the card; one the reader deleted gives None
    chosen = taxonomy.ensure(session, named)
    if chosen is None and named and "." not in named:  # a name, as older answers give it
        found = find_parent(session, named)
        if found is not None and is_card(found):
            found = session.get(KbNode, found.parent_id) if found.parent_id else None
        chosen = found
    chosen = _hangable(session, chosen)
    if chosen is None:
        chosen = _grow_branch(session, concept.get("new_branch"))
    return chosen if chosen is not None else taxonomy.unsorted(session, top.focus)


def _case_branch(session: Session, practice: dict[str, Any], focus: str) -> KbNode | None:
    """The kind of agent a practice case is about: a sub-category of 具体案例 the model named by key, or one it
    proposes when the kind is new. None when it gave neither: the case then waits for the filing of the same
    round (``file_cases``), which asks once more with the outline of 具体案例 in front of it."""
    case_key = f"{focus}.case" if focus in FOCUS else f"{FOCUS[0]}.case"
    taxonomy.ensure(session, case_key)
    named = taxonomy.by_key(session, str(practice.get("category") or ""))
    if named is not None and named.key.startswith(f"{case_key}."):
        return named
    new = practice.get("new_category")
    if isinstance(new, dict):
        made = _grow_branch(session, {"under": case_key, **new}, min_depth=1)
        if made is not None:
            return made
    return None


def _create_card(session: Session, name: str, concept: dict[str, Any], parent: KbNode) -> KbNode:
    kind = squash_ws(str(concept.get("kind") or "")).lower()
    node = KbNode(
        parent_id=parent.id,
        focus=parent.focus,
        kind="card",
        card_kind=kind if kind in CARD_KINDS else "method",
        name=truncate(squash_ws(name), 128),
        name_en=truncate(squash_ws(str(concept.get("name_en") or "")), 128),
        origin="ai",
        placed_by="ai",
    )
    session.add(node)
    session.flush()
    return node


def _promote(session: Session, key: str, concept: dict[str, Any], item: Item, team: str) -> KbNode | None:
    """Two teams have now used a thing nobody wrote about as a subject, this article's team being the second:
    it becomes a card, and the points recorded about it meanwhile move onto the card."""
    rows = list(
        session.execute(select(KbSighting).where(KbSighting.name_key == key).order_by(KbSighting.created_at)).scalars()
    )
    if team not in {row.team for row in rows} and len({row.team for row in rows}) < 1:
        return None  # the first team to use it
    node = _create_card(session, str(concept.get("name") or key), concept, _parent_for(session, concept, item))
    ids = [point_id for row in rows for point_id in (row.point_ids or [])]
    if ids:
        session.execute(update(KbPoint).where(KbPoint.id.in_(ids)).values(node_id=node.id, case_id=None))
    session.execute(delete(KbSighting).where(KbSighting.name_key == key))
    session.flush()
    return node


def _linked_cards(session: Session, item: Item) -> list[KbNode]:
    """The active cards an article is linked to, the reader's apart: when the article is asked again they are
    named again, named another way, or named no more."""
    return [
        node
        for node in session.execute(
            select(KbNode)
            .join(kb_node_items, kb_node_items.c.node_id == KbNode.id)
            .where(kb_node_items.c.item_id == item.id, KbNode.kind == "card", KbNode.status == "active")
        ).scalars()
        if not _protected(node)
    ]


def _alike(card: KbNode, name: str) -> float:
    """How near a card's names are to a name: the similarity of the nearest, and a name that is part of the
    other's counts as near enough (``OWN_ALIKE``): a repository named in full, then by what it is called."""
    labels = [card.name, card.name_en or "", *(card.aliases or [])]
    best = max((similarity(label, name) for label in labels), default=0.0)
    if best >= OWN_ALIKE:
        return best
    wanted = name_key(name)
    for label in labels:
        short, whole = sorted((wanted, name_key(label)), key=len)
        if len(short) >= 3 and short in whole:
            best = max(best, OWN_ALIKE)
    return best


def _take_own(linked: list[KbNode], concept: dict[str, Any], name: str) -> KbNode | None:
    """Among the cards the article was linked to, the one that stands for the thing it names now. An article is
    about one thing, so when one card is left, any overlap between the names says they are the same; when more
    are left, the one whose name comes nearest, if it is near enough. The name the model gives now becomes an
    alias of the card."""
    if not linked:
        return None
    best = max(linked, key=lambda card: _alike(card, name))
    near = _alike(best, name)
    if near <= 0 or (len(linked) > 1 and near < OWN_ALIKE):
        return None
    linked.remove(best)
    if name_key(best.name) != name_key(name) and name not in (best.aliases or []):
        best.aliases = [*(best.aliases or []), name]
    best.name_en = best.name_en or squash_ws(str(concept.get("name_en") or ""))
    return best


def apply_extraction(session: Session, item: Item, raw: Any) -> dict[str, Any]:
    """Write one article's concepts and its practice case. Returns how much was written and which cards are new.

    Raises ``ValueError`` when the answer is not the agreed shape, so that the article is asked again another time."""
    if not isinstance(raw, dict):
        raise ValueError("模型的回答不是约定的 JSON 对象")
    # What was said of the article's practice stands when the article is asked again: read before it is cleared.
    said = session.execute(
        select(KbCase.status, KbCase.review, KbCase.reviewed_at, KbCase.starred).where(KbCase.item_id == item.id)
    ).first()
    # The cards the article is linked to: named again under another name, they keep their name; named no more
    # and held up by nothing else, they are taken off the tree below.
    linked = _linked_cards(session, item)
    clear_extraction(session, item.id)
    stats: dict[str, Any] = {"points": 0, "cards": [], "case": 0}
    practice = raw.get("practice") if isinstance(raw.get("practice"), dict) else None
    team = _team(item, practice)
    concepts = [
        concept
        for concept in (raw.get("concepts") or [])
        if isinstance(concept, dict) and squash_ws(str(concept.get("name") or ""))
    ][:12]

    # 1. Where each concept stands: a card that exists, a card made now, or a thing only seen so far.
    placed: list[tuple[dict[str, Any], KbNode | None, bool]] = []
    for concept in concepts:
        name = squash_ws(str(concept.get("name")))
        node = find_card(session, name)
        if node is not None and node.status != "active":
            if node.retired_by not in (*MACHINE, EMPTY):
                continue  # the reader deleted this card; it is not made again
            # The signal, its age or an article that named it no more took it out, and an article names it now:
            # the card comes back.
            parent = session.get(KbNode, node.parent_id) if node.parent_id else None
            if parent is None or parent.status != "active":
                continue  # what it hung under is out of the tree too
            node.status, node.retired_by = "active", ""
        if node is None:
            if concept.get("subject") is True:
                node = _take_own(linked, concept, name)
                if node is None:
                    node = _create_card(session, name, concept, _parent_for(session, concept, item))
                    stats["cards"].append(node.name)
            else:
                node = _promote(session, name_key(name), concept, item, team)
                if node is None:
                    # A first sighting: its points go to the card it was mentioned in, and it is remembered.
                    mentioned_in = find_parent(session, str(concept.get("parent") or ""))
                    hung = mentioned_in if mentioned_in is not None and is_card(mentioned_in) else None
                    placed.append((concept, hung, True))
                    continue
        elif node in linked:
            linked.remove(node)  # named as it was: it is not left behind
        placed.append((concept, node, False))
    subject = next((node for concept, node, seen in placed if not seen and concept.get("subject") is True), None)

    # 2. The statements, as points
    for concept, node, seen in placed:
        rows = _rows(concept.get("points"), 24)
        if node is None and seen:
            node = subject
        points = _write_points(session, rows, node=node, item=item)
        stats["points"] += len(points)
        if seen:
            key = name_key(str(concept.get("name")))
            session.execute(delete(KbSighting).where(KbSighting.name_key == key, KbSighting.item_id == item.id))
            session.add(
                KbSighting(name_key=key, item_id=item.id, team=team, payload=concept, point_ids=[p.id for p in points])
            )
        else:
            _link(session, kb_node_items, node_id=node.id, item_id=item.id)
            if node.focus == "eval":
                for tag in (concept.get("dimensions") or [])[:6]:
                    if isinstance(tag, str) and squash_ws(tag):
                        _link(session, kb_node_tags, node_id=node.id, tag=truncate(squash_ws(tag), 32))
    session.flush()

    # 3. The practice case, when the article reports what the team did
    if practice is not None:
        branch = _case_branch(session, practice, item.focus)
        case = KbCase(
            team=team,
            title=truncate(squash_ws(str(practice.get("title") or "")) or item.title, 60),
            item_id=item.id,
            published_at=item.published_at,
            focus=item.focus,
            branch_id=branch.id if branch is not None else None,
        )
        session.add(case)
        session.flush()
        written = 0
        for key in CASE_FACET_KEYS:
            written += len(_write_points(session, _rows(practice.get(key), 3), case=case, item=item, facet=key))
        if written:
            stats["case"] = 1
            if said is not None:
                # a case that was turned down stays turned down, with its reason; a star stays on
                if said.status == "rejected":
                    case.status, case.review, case.reviewed_at = said.status, said.review, said.reviewed_at
                case.starred = said.starred
            for name in practice.get("used") or []:
                node = find_card(session, str(name), include_archived=False)
                if node is not None:
                    _link(session, kb_case_cards, case_id=case.id, node_id=node.id)
                    _link(session, kb_node_items, node_id=node.id, item_id=item.id)
        else:
            session.delete(case)

    # 4. A card the answer names no more, with nothing else on it and no card of the tree under it, is left with
    #    nothing: off the tree, and back when an article names it again.
    for card in linked:
        held = (
            session.execute(select(1).where(KbPoint.node_id == card.id)).first()
            or session.execute(select(1).where(kb_node_items.c.node_id == card.id)).first()
            or session.execute(select(1).where(KbNode.parent_id == card.id, KbNode.status == "active")).first()
        )
        if not held:
            card.status, card.retired_by = "archived", EMPTY
    session.add(
        KbExtraction(
            item_id=item.id, stats={**stats, "cards": len(stats["cards"]), "from_text": has_text(session, item)}
        )
    )
    session.flush()
    return stats


def extract_items(
    services: Any,
    session: Session,
    items: list[Item],
    *,
    emit: Callable[..., None] | None = None,
    run_id: str | None = None,
    force: bool = False,
) -> ExtractOutcome:
    """Take the points and the practice case out of first-hand articles that were analysed.

    One request per article. The requests go out at the same time; each answer is written on its own, so one
    article that fails costs nothing but itself. An article is asked once from its page (``needs_extraction``);
    with ``force`` every one is asked again. In demo mode there is no model and nothing is taken."""
    outcome = ExtractOutcome()
    if services.is_demo:
        return outcome
    todo = to_extract(session, items) if not force else [item for item in items if extractable(item)]
    if not todo:
        return outcome
    if emit:
        emit("status", f"从 {len(todo)} 篇一手文章抽取知识点")
    workers = max(1, min(services.settings.analysis_workers, len(todo), 4))

    def ask(prompt: str) -> Any:
        # Restating what an article says needs no long reasoning. Tried on 2026-12-22 with glm-5.4 on three
        # articles: without it an extraction cost a quarter and took a tenth of the time, and what it took
        # out was as true and as well placed.
        return services.analysis_llm.complete_json(EXTRACT_SYSTEM, prompt, extra_body=_thinking(services, False))

    with (
        services.usage.scope("analysis", run_id),
        ThreadPoolExecutor(max_workers=workers, thread_name_prefix="hub-extract") as pool,
    ):
        # A few articles at a time, and the tree is read again for each batch of prompts: a card made from one
        # article is then among the names the next ones are asked to place theirs beside.
        for start in range(0, len(todo), EXTRACT_CHUNK):
            chunk = todo[start : start + EXTRACT_CHUNK]
            prompts = [_extract_prompt(session, item) for item in chunk]
            session.commit()  # nothing is written while the model reads
            gave: list[Item] = []  # what this chunk's articles put on the cards
            queued = [
                (item, pool.submit(contextvars.copy_context().run, ask, prompt))
                for item, prompt in zip(chunk, prompts, strict=True)
            ]
            for item, future in queued:
                try:
                    stats = apply_extraction(session, item, future.result())
                except LLMError as exc:
                    logger.warning("extraction of %s failed: %s", item.id, exc)
                    outcome.failed.append(item.id)
                    continue
                except ValueError:
                    session.rollback()
                    logger.warning("extraction of %s: the answer was not the agreed shape", item.id)
                    outcome.failed.append(item.id)
                    continue
                except Exception:  # one article's failure must not fail the scan that collected it
                    session.rollback()
                    logger.exception("extraction of %s failed", item.id)
                    outcome.failed.append(item.id)
                    continue
                session.commit()
                outcome.items += 1
                outcome.points += stats["points"]
                outcome.cards.extend(stats["cards"])
                outcome.cases += stats["case"]
                if stats["points"]:
                    gave.append(item)
            # The new statements are on the tree: which older ones, on the same cards, do they show to be 过时?
            try:
                outcome.stale += mark_stale(services, session, gave, emit=emit, run_id=run_id).marked
            except Exception:  # a failed check must not cost the scan what it took out
                session.rollback()
                logger.exception("marking statements 过时 failed")
            if emit and len(todo) > EXTRACT_CHUNK:
                done = min(start + EXTRACT_CHUNK, len(todo))
                emit(
                    "status",
                    f"已抽 {done} / {len(todo)} 篇：{outcome.points} 条知识点，{len(outcome.cards)} 张新卡",
                )
    if emit and (outcome.points or outcome.failed):
        message = f"抽出 {outcome.points} 条知识点，新建 {len(outcome.cards)} 张卡，{outcome.cases} 个实践案例"
        message += f"；{len(outcome.failed)} 篇没有抽成" if outcome.failed else ""
        message += f"；{outcome.stale} 条旧知识点标为过时" if outcome.stale else ""
        emit("status", message)
    return outcome


# -- 过时 ------------------------------------------------------------------------------
STALE_CANDIDATES = 40  # older statements an article is compared with, on the cards it is linked to
STALE_FRESH = 30  # of the article's own statements


@dataclass
class StaleOutcome:
    asked: int = 0
    marked: int = 0
    failed: int = 0


def stale_candidates(session: Session, item: Item) -> list[KbPoint]:
    """The statements an article may show to be 过时: those on the active cards it is linked to, from other
    articles or from none and published no later than it, not marked and never kept by the reader. Oldest first,
    at most ``STALE_CANDIDATES``."""
    cards = (
        session.execute(
            select(KbNode.id)
            .join(kb_node_items, kb_node_items.c.node_id == KbNode.id)
            .where(kb_node_items.c.item_id == item.id, KbNode.kind == "card", KbNode.status == "active")
        )
        .scalars()
        .all()
    )
    if not cards:
        return []
    # When a statement of no article was written: the earliest 成稿 that says it (ADR 0010)
    doc_dated = (
        select(func.min(func.coalesce(KbDoc.dated_at, KbDoc.imported_at)))
        .join(KbDocPlace, KbDocPlace.doc_id == KbDoc.id)
        .where(KbDocPlace.point_id == KbPoint.id)
        .correlate(KbPoint)
        .scalar_subquery()
    )
    when = func.coalesce(item.published_at, item.created_at)
    return list(
        session.execute(
            select(KbPoint)
            .outerjoin(Item, Item.id == KbPoint.item_id)
            .where(
                KbPoint.node_id.in_(cards),
                or_(KbPoint.item_id.is_(None), KbPoint.item_id != item.id),
                # only what was published no later than the article can be 过时 by its word
                or_(
                    and_(Item.id.is_(None), or_(doc_dated.is_(None), doc_dated <= when)),
                    func.coalesce(Item.published_at, Item.created_at) <= when,
                ),
                KbPoint.stale_by.is_(None),
                KbPoint.stale_kept.is_(False),
            )
            .order_by(KbPoint.created_at)
            .limit(STALE_CANDIDATES)
        ).scalars()
    )


def _stale_prompt(item: Item, fresh: list[KbPoint], held: list[KbPoint]) -> str:
    source = publisher_name(item.publisher) or item.source_name
    return (
        f"新文章《{truncate(item.title, 90)}》（{source}，{(iso(item.published_at) or '')[:10] or '日期不详'}）"
        "刚贡献的知识点：\n"
        + "\n".join(f"- {truncate(point.text, 120)}" for point in fresh)
        + "\n\n已有的知识点（id：陈述）：\n"
        + "\n".join(f"- {point.id}：{truncate(point.text, 120)}" for point in held)
    )


def mark_stale(
    services: Any,
    session: Session,
    items: list[Item],
    *,
    emit: Callable[..., None] | None = None,
    run_id: str | None = None,
) -> StaleOutcome:
    """Say of each article whether it shows statements already on its cards to be 过时, and mark those.

    One request per article that has statements of its own and something on its cards to compare them with.
    A mark carries the article, the passage it says so in and why (ADR 0008). What is marked already, and what
    the reader once kept, is not asked about. The statements themselves are never changed."""
    outcome = StaleOutcome()
    if services.is_demo:
        return outcome
    todo: list[tuple[Item, list[KbPoint], list[KbPoint]]] = []
    for item in items:
        fresh = list(
            session.execute(
                select(KbPoint)
                .where(KbPoint.item_id == item.id, KbPoint.node_id.isnot(None))
                .order_by(KbPoint.created_at)
                .limit(STALE_FRESH)
            ).scalars()
        )
        held = stale_candidates(session, item)
        if fresh and held:
            todo.append((item, fresh, held))
    if not todo:
        return outcome
    if emit:
        emit("status", f"核对 {len(todo)} 篇新文章是否让树上的知识点过时")
    prompts = [_stale_prompt(*row) for row in todo]
    session.commit()  # nothing is written while the model reads

    def ask(prompt: str) -> Any:
        return services.analysis_llm.complete_json(
            STALE_SYSTEM, prompt, temperature=0.1, extra_body=_thinking(services, False)
        )

    workers = max(1, min(services.settings.analysis_workers, len(todo), 4))
    with (
        services.usage.scope("analysis", run_id),
        ThreadPoolExecutor(max_workers=workers, thread_name_prefix="hub-stale") as pool,
    ):
        queued = [
            (row, pool.submit(contextvars.copy_context().run, ask, prompt))
            for row, prompt in zip(todo, prompts, strict=True)
        ]
        for (item, _fresh, held), future in queued:
            try:
                data = future.result()
            except LLMError as exc:
                logger.warning("the 过时 check of %s failed: %s", item.id, exc)
                outcome.failed += 1
                continue
            rows = data.get("stale") if isinstance(data, dict) else data
            said = {str(row.get("id")): row for row in (rows or []) if isinstance(row, dict)}
            for point in held:
                row = said.get(point.id)
                # only what was asked about, and only what nobody marked or kept in the meantime
                if row is None or point.stale_by or point.stale_kept:
                    continue
                point.stale_by = item.id
                point.stale_quote = truncate(squash_ws(str(row.get("quote") or "")), 300)
                point.stale_why = truncate(squash_ws(str(row.get("why") or "")), 200)
                point.stale_at = utcnow()
                outcome.marked += 1
            session.commit()
            outcome.asked += 1
    if emit and outcome.marked:
        emit("status", f"{outcome.marked} 条知识点被新文章标为过时")
    return outcome


# -- which cases are practice ----------------------------------------------------------
CASE_JUDGE_BATCH = 8


def _case_material(session: Session, case: KbCase) -> dict[str, Any]:
    item = session.get(Item, case.item_id) if case.item_id else None
    analysis = (item.analysis.data if item is not None and item.analysis else None) or {}
    points = list(session.execute(select(KbPoint).where(KbPoint.case_id == case.id)).scalars())
    fields: dict[str, list[str]] = {}
    for point in points:
        fields.setdefault(point.facet, []).append(truncate(point.text, 80))
    return {
        "id": case.id,
        "title": item.title if item is not None else case.title,
        "authors": truncate((item.author or "") if item is not None else "", 80),
        "summary": truncate(squash_ws(str(analysis.get("summary") or (item.snippet if item is not None else ""))), 240),
        "key_points": [truncate(point, 60) for point in (analysis.get("key_points") or [])[:3]],
        "case": {"title": case.title, **{key: value[:2] for key, value in fields.items()}},
    }


def judge_cases(
    services: Any, session: Session, cases: list[KbCase], *, emit: Callable[..., None] | None = None
) -> dict[str, int]:
    """Have the model say of each case whether its article reports practice or only proposes something.

    The extraction makes a case of many a paper whose experiments look like practice. The reader can say so one
    case at a time; this says it of many at once. A case the reader already marked is left alone. What the
    model decides is written on the case with its reason, and the reader can still undo it."""
    counts = {"kept": 0, "rejected": 0, "failed": 0}
    if services.is_demo:
        return counts
    todo = [case for case in cases if case.status == "active" and case.reviewed_at is None]
    if not todo:
        return counts
    if emit:
        emit("status", f"判断 {len(todo)} 个实践案例的出处")
    batches = [todo[start : start + CASE_JUDGE_BATCH] for start in range(0, len(todo), CASE_JUDGE_BATCH)]
    prompts = [
        "论文与案例：\n" + json.dumps([_case_material(session, case) for case in batch], ensure_ascii=False)
        for batch in batches
    ]
    session.commit()
    workers = max(1, min(services.settings.analysis_workers, len(batches)))

    def ask(prompt: str) -> Any:
        return services.analysis_llm.complete_json(
            CASE_JUDGE_SYSTEM, prompt, temperature=0.2, extra_body=_thinking(services, False)
        )

    with (
        services.usage.scope("analysis"),
        ThreadPoolExecutor(max_workers=workers, thread_name_prefix="hub-case") as pool,
    ):
        queued = [
            (batch, pool.submit(contextvars.copy_context().run, ask, prompt))
            for batch, prompt in zip(batches, prompts, strict=True)
        ]
        for batch, future in queued:
            try:
                data = future.result()
            except LLMError as exc:
                logger.warning("case judgement failed: %s", exc)
                counts["failed"] += len(batch)
                continue
            rows = data.get("cases") if isinstance(data, dict) else data
            answers = {str(row.get("id")): row for row in (rows or []) if isinstance(row, dict)}
            for case in batch:
                row = answers.get(case.id)
                if row is None:
                    counts["failed"] += 1
                    continue
                practice = row.get("is_practice") is True
                case.status = "active" if practice else "rejected"
                case.reviewed_at = utcnow()
                case.review = truncate(squash_ws(str(row.get("reason") or "")), 80)
                counts["kept" if practice else "rejected"] += 1
            session.commit()
    if emit:
        emit(
            "status",
            f"留下 {counts['kept']} 个实践案例，{counts['rejected']} 个标为不是案例"
            + (f"，{counts['failed']} 个没有判断成" if counts["failed"] else ""),
        )
    return counts


# -- filing: where the cards and cases already on the tree belong ----------------------
FILE_BATCH = 40
LEAD_BATCH = 12


@dataclass
class FileOutcome:
    cards: int = 0
    moved: int = 0
    unsorted: int = 0
    grown: list[str] = field(default_factory=list)
    kept: int = 0
    failed: int = 0

    def summary(self) -> dict[str, Any]:
        return {
            "cards": self.cards,
            "moved": self.moved,
            "unsorted": self.unsorted,
            "grown": self.grown,
            "kept": self.kept,
            "failed": self.failed,
        }


def _units(session: Session) -> list[KbNode]:
    """The cards that hang directly under a branch, oldest first. Each is filed with whatever hangs under it."""
    branch_ids = set(
        session.execute(select(KbNode.id).where(KbNode.kind == "branch", KbNode.status == "active")).scalars()
    )
    rows = session.execute(select(KbNode).where(KbNode.kind == "card", KbNode.status == "active")).scalars()
    return sorted((node for node in rows if node.parent_id in branch_ids), key=lambda node: node.created_at)


def _first_point(session: Session, *, node_id: str | None = None, case_id: str | None = None) -> str:
    column = KbPoint.node_id if node_id is not None else KbPoint.case_id
    text = (
        session.execute(
            select(KbPoint.text).where(column == (node_id or case_id)).order_by(KbPoint.sort_order, KbPoint.created_at)
        )
        .scalars()
        .first()
    )
    return truncate(text, 90) if text else ""


def _card_origin(session: Session, node_id: str) -> str:
    """The title of the first article a card rests on: a repository's name alone says little about it."""
    title = (
        session.execute(
            select(Item.title)
            .join(kb_node_items, kb_node_items.c.item_id == Item.id)
            .where(kb_node_items.c.node_id == node_id)
            .order_by(Item.created_at)
        )
        .scalars()
        .first()
    )
    return truncate(title, 80) if title else ""


def _filed(session: Session, row: dict[str, Any]) -> tuple[KbNode | None, str]:
    """The branch a filing answer points at: a category by key (made when it was designed and not there yet), a
    sub-category proposed in the answer, or nothing. The second element says which of the three it was."""
    branch = _hangable(session, taxonomy.ensure(session, squash_ws(str(row.get("key") or ""))))
    if branch is not None:
        return branch, "key"
    proposal = row.get("new")
    if isinstance(proposal, dict):
        branch = _grow_branch(session, proposal)
        if branch is not None:
            return branch, "new"
    return None, "none"


def _hang(session: Session, node: KbNode, branch: KbNode) -> None:
    """Move a card, with what hangs under it, into a category. The 关注点 of the category is kept on each."""
    node.parent_id = branch.id
    node.placed_by = "ai"
    for other_id in [node.id, *descendants(session, [node.id])]:
        other = session.get(KbNode, other_id)
        if other is not None:
            other.focus = branch.focus


def file_cards(
    services: Any,
    session: Session,
    *,
    emit: Callable[..., None] | None = None,
    limit: int = 0,
    force: bool = False,
) -> FileOutcome:
    """Have the model put the cards that nobody placed yet into the deepest category whose definition fits.

    A card the reader placed is left where it is, and so is one the machine filed before, unless ``force``. A
    card with cards under it is filed as one. Nothing is written while the model reads. In demo mode there is
    no model and nothing moves."""
    outcome = FileOutcome()
    if services.is_demo:
        return outcome
    units = _units(session)
    outcome.kept = sum(1 for node in units if node.placed_by == "user")
    todo = [node for node in units if node.placed_by == "" or (force and node.placed_by == "ai")]
    if limit > 0:
        todo = todo[:limit]
    if not todo:
        return outcome
    if emit:
        emit("status", f"把 {len(todo)} 张卡归位" + (f"，读者放过的 {outcome.kept} 张不动" if outcome.kept else ""))
    sources = card_sources(session)
    before = {node.id: node.parent_id for node in todo}

    def ask(prompt: str) -> Any:
        return services.analysis_llm.complete_json(
            FILING_SYSTEM, prompt, temperature=0.1, extra_body=_thinking(services, False)
        )

    with services.usage.scope("analysis"):
        for start in range(0, len(todo), FILE_BATCH):
            batch = todo[start : start + FILE_BATCH]
            payload = [
                {
                    "id": node.id,
                    "name": node.name,
                    "kind": CARD_KINDS.get(node.card_kind, ""),
                    "about": _first_point(session, node_id=node.id),
                    "from": _card_origin(session, node.id),
                    "cards_under_it": len(descendants(session, [node.id])),
                    "source": SOURCE_LABEL.get(sources.get(node.id, ""), ""),
                }
                for node in batch
            ]
            prompt = f"现有分类：\n{taxonomy.outline(session)}\n\n要归位的卡片：\n" + json.dumps(
                payload, ensure_ascii=False
            )
            session.commit()  # nothing is written while the model reads
            try:
                data = ask(prompt)
            except LLMError as exc:
                logger.warning("filing failed: %s", exc)
                outcome.failed += len(batch)
                continue
            rows = data.get("cards") if isinstance(data, dict) else data
            answers = {str(row.get("id")): row for row in (rows or []) if isinstance(row, dict)}
            for node in batch:
                row = answers.get(node.id)
                if row is None:
                    outcome.failed += 1
                    continue
                branch, how = _filed(session, row)
                if branch is None:
                    branch = taxonomy.unsorted(session, node.focus)
                    outcome.unsorted += 1
                elif how == "new":
                    outcome.grown.append(branch.name)
                if branch is not None and node.placed_by == "" and taxonomy.is_unsorted(branch):
                    node.placed_by = "ai"  # the machine's own answer was 待归类: the next round does not ask again
                if branch is not None and branch.id != before[node.id]:
                    size = 1 + len(descendants(session, [node.id]))
                    _hang(session, node, branch)
                    outcome.cards += size
            session.commit()
            if emit and len(todo) > FILE_BATCH:
                done = min(start + FILE_BATCH, len(todo))
                emit("status", f"已归位 {done} / {len(todo)} 张，移动了 {outcome.cards} 张")
    outcome.moved = outcome.cards
    if emit:
        emit(
            "status",
            f"{len(todo)} 张卡各就各位：移动了 {outcome.moved} 张，{outcome.unsorted} 张进了待归类"
            + (f"，新建了 {'、'.join(outcome.grown)}" if outcome.grown else "")
            + (f"，{outcome.failed} 张没有归成" if outcome.failed else ""),
        )
    return outcome


def _case_outline(session: Session) -> str:
    """The kinds of agent a case may be about, under both roots, also the designed ones not there yet."""
    return taxonomy.outline(session, under=(f"{FOCUS[0]}.case", f"{FOCUS[1]}.case"))


def unfiled_cases(session: Session) -> list[KbCase]:
    """Active cases that hang nowhere yet: without a branch, or under one that is out of the tree. A case the
    model left under 具体案例 itself was asked once, and is not asked again every round."""
    rows: list[KbCase] = []
    for case in session.execute(select(KbCase).where(KbCase.status == "active")).scalars():
        branch = session.get(KbNode, case.branch_id) if case.branch_id else None
        if branch is None or branch.status != "active":
            rows.append(case)
    return rows


def file_cases(services: Any, session: Session, *, emit: Callable[..., None] | None = None) -> dict[str, int]:
    """Have the model say which kind of agent each practice case that has none yet is about. A case gets its kind
    when it is recorded; this is for those the kind was new for, or whose kind left the tree."""
    counts = {"cases": 0, "failed": 0, "grown": 0}
    if services.is_demo:
        return counts
    rows = unfiled_cases(session)
    if not rows:
        return counts
    if emit:
        emit("status", f"把 {len(rows)} 个实践案例归位")
    payload = [
        {
            "id": case.id,
            "title": case.title,
            "team": case.team,
            "about": _first_point(session, case_id=case.id),
            "belongs_to": FOCUS_LABEL.get(case.focus, ""),
        }
        for case in rows
    ]
    prompt = f"现有分类：\n{_case_outline(session)}\n\n要归位的实践案例：\n" + json.dumps(payload, ensure_ascii=False)
    session.commit()
    try:
        with services.usage.scope("analysis"):
            data = services.analysis_llm.complete_json(
                CASE_FILING_SYSTEM, prompt, temperature=0.1, extra_body=_thinking(services, False)
            )
    except LLMError as exc:
        logger.warning("filing of cases failed: %s", exc)
        counts["failed"] = len(rows)
        return counts
    rows_answered = data.get("cases") if isinstance(data, dict) else data
    answers = {str(row.get("id")): row for row in (rows_answered or []) if isinstance(row, dict)}
    for case in rows:
        row = answers.get(case.id)
        if row is None:
            counts["failed"] += 1
            continue
        prefix = f"{case.focus}.case."
        named = taxonomy.by_key(session, squash_ws(str(row.get("key") or "")))
        if named is None and "." in squash_ws(str(row.get("key") or "")):
            named = taxonomy.ensure(session, squash_ws(str(row.get("key") or "")))
        if named is not None and not named.key.startswith(prefix):
            named = None
        if named is None and isinstance(row.get("new"), dict):
            made = _grow_branch(session, {"under": f"{case.focus}.case", **row["new"]}, min_depth=1)
            if made is not None:
                named, counts["grown"] = made, counts["grown"] + 1
        if named is None:
            named = taxonomy.ensure(session, f"{case.focus}.case")
        if named is not None:
            case.branch_id = named.id
            counts["cases"] += 1
    session.commit()
    if emit:
        emit(
            "status",
            f"{counts['cases']} 个案例各就各位"
            + (f"，新建了 {counts['grown']} 个类型" if counts["grown"] else "")
            + (f"，{counts['failed']} 个没有归成" if counts["failed"] else ""),
        )
    return counts


def _card_names(children: dict[str, list[KbNode]], node: KbNode) -> list[str]:
    """The names of the cards under a node, its own first, then those under what hangs under it."""
    kids = children.get(node.id, [])
    names = [kid.name for kid in kids if kid.kind == "card"]
    for kid in kids:  # a sub-category, or a card the reader nested other cards under
        if kid.kind != "case":
            names.extend(_card_names(children, kid))
    return names


def _case_titles(session: Session) -> dict[str, list[str]]:
    titles: dict[str, list[str]] = {}
    for branch_id, title in session.execute(
        select(KbCase.branch_id, KbCase.title).where(KbCase.status == "active", KbCase.branch_id.is_not(None))
    ):
        titles.setdefault(branch_id, []).append(title)
    return titles


def _lead_material(
    session: Session, node: KbNode, children: dict[str, list[KbNode]], titles: list[str]
) -> dict[str, Any]:
    def names(branch: KbNode, limit: int) -> list[str]:
        return [kid.name for kid in children.get(branch.id, []) if kid.kind == "card"][:limit]

    return {
        "key": node.key,
        "path": " › ".join(taxonomy.path(session, node)),
        "definition": node.definition,
        "grown": is_grown(node),
        "cards": names(node, 25),
        "cases": titles[:6],
        "under": [
            {"name": kid.name, "cards": names(kid, 12)} for kid in children.get(node.id, []) if kid.kind == "branch"
        ],
    }


def write_leads(
    services: Any,
    session: Session,
    *,
    emit: Callable[..., None] | None = None,
    changed_only: bool = False,
    run_id: str | None = None,
) -> int:
    """Have the model write the 导语 of every branch that holds cards or cases: one sentence on what is under it
    now. With ``changed_only``, only a branch whose 导语 is missing or was written from something other than
    what hangs under it now is asked about; the others keep theirs. A branch left with nothing under it loses
    its 导语 without a call: a sentence about cards that are not there any more is false. Returns how many were
    written. On a branch the machine grew, the model may also bring its definition up to date. The designed
    definitions are not touched."""
    nodes = active_nodes(session)
    children = _child_map(nodes)
    titles = _case_titles(session)
    holders: list[tuple[KbNode, str]] = []
    for node in nodes:
        if node.kind != "branch" or node.parent_id is None:
            continue
        signature = "\n".join([*_card_names(children, node), *titles.get(node.id, [])])
        if not signature:
            node.lead, node.lead_signature = "", ""
            continue
        if changed_only and node.lead and node.lead_signature == signature:
            continue
        holders.append((node, signature))
    session.commit()
    if services.is_demo:
        return 0
    # read from the roots outwards, so that a category comes before the ones under it
    place = {
        node.id: index
        for top in nodes
        if top.parent_id is None
        for index, node in enumerate(taxonomy.walk(session, top))
    }
    holders.sort(key=lambda row: place.get(row[0].id, 0))
    if not holders:
        return 0
    if emit:
        emit("status", f"给 {len(holders)} 个分类写导语")
    written = 0
    with services.usage.scope("analysis", run_id):
        for start in range(0, len(holders), LEAD_BATCH):
            batch = holders[start : start + LEAD_BATCH]
            payload = [_lead_material(session, node, children, titles.get(node.id, [])) for node, _ in batch]
            prompt = "分类和它下面的卡片：\n" + json.dumps(payload, ensure_ascii=False)
            try:
                data = services.analysis_llm.complete_json(
                    LEAD_SYSTEM, prompt, temperature=0.3, extra_body=_thinking(services, False)
                )
            except LLMError as exc:
                logger.warning("leads failed: %s", exc)
                continue
            rows = data.get("leads") if isinstance(data, dict) else data
            by_key = {node.key: (node, signature) for node, signature in batch}
            for row in rows or []:
                if not isinstance(row, dict):
                    continue
                found = by_key.get(str(row.get("key") or ""))  # only what was asked about
                text = truncate(squash_ws(str(row.get("lead") or "")), 120)
                if found is None or not text:
                    continue
                node, signature = found
                node.lead = text
                node.lead_signature = signature
                written += 1
                definition = truncate(squash_ws(str(row.get("definition") or "")), 160)
                if definition and is_grown(node):
                    node.definition = definition
            session.commit()
    if emit:
        emit("status", f"写了 {written} 条导语")
    return written


# -- what stays on the tree: the signal and the half year ---------------------------------
SIGNAL_REVIEW = "来源的 star 或引用没到门槛"
STALE_REVIEW = "出处超过了半年"
MACHINE_REVIEWS = (SIGNAL_REVIEW, STALE_REVIEW)  # what the machine writes on a case it turns down
READER_KEPT = "读者确认保留"
MACHINE = ("signal", "stale")  # why the machine took a card off the tree; both are undone when a source is let in
# A card an article was linked to, named no more when the article was asked again, with nothing else on it
EMPTY = "empty"
# How near the names of two cards have to be, among several a re-read article could mean, for one to stand for the other
OWN_ALIKE = 0.35


def _protected(node: KbNode) -> bool:
    """A card the reader made, placed or starred is the reader's: the signal does not take it out."""
    return bool(node.starred or node.origin == "user" or node.placed_by == "user")


def _leaves(items: list[Item]) -> str:
    """Why nothing among a card's sources holds it up any more: ``signal`` when the signal refused them all,
    ``stale`` when those it took are all older than half a year. Empty while one still does."""
    passing = [item for item in items if signal.passes(item)]
    if not passing:
        return "signal"
    return "" if any(signal.fresh(item) is not False for item in passing) else "stale"


def settle_signal(session: Session) -> dict[str, int]:
    """Take off the tree what no source that passes and is recent holds up any more, and bring back what one
    does again.

    Nothing is asked from anyone: the verdict is read off each item, so it changes at once when the thresholds
    do, and a source grows stale on the day it passes half a year. A card goes when the signal refused every
    article it rests on, or when those it took are all too old, unless the reader made, placed or starred it.
    What hangs under a card that goes goes with it, unless an article of its own holds it up; and a card that
    holds a card which is on the tree and stays, stays. A card with nothing linked, nothing said on it and no
    card of the tree under it is taken off as ``empty``, and comes back when an article names it again. A case
    whose article was refused or grew stale is marked as no case, with the reason, and comes back when the
    article is let in again. A card that mixes refused and admitted sources stays whole."""
    counts = {"cards": 0, "cases": 0, "back": 0}
    cards = list(session.execute(select(KbNode).where(KbNode.kind == "card")).scalars())
    by_id = {node.id: node for node in cards}
    linked: dict[str, list[Item]] = {}
    for node_id, item in session.execute(
        select(kb_node_items.c.node_id, Item).join(Item, Item.id == kb_node_items.c.item_id)
    ):
        linked.setdefault(node_id, []).append(item)
    kids: dict[str, list[KbNode]] = {}
    for node in cards:
        if node.parent_id in by_id:
            kids.setdefault(node.parent_id, []).append(node)
    said_on = dict(session.execute(select(KbPoint.node_id, func.count()).group_by(KbPoint.node_id)).all())
    # A 成稿 says something on these cards: it holds them up whatever became of their articles (ADR 0010).
    doc_held = set(
        session.execute(
            select(KbPoint.node_id)
            .join(KbDocPlace, KbDocPlace.point_id == KbPoint.id)
            .where(KbPoint.node_id.isnot(None))
        ).scalars()
    )

    def gone(node: KbNode, seen: set[str]) -> str:
        """Why the node has to go by its own sources; by what it hangs under when it has none of its own."""
        if _protected(node) or node.id in doc_held:
            return ""
        items = linked.get(node.id) or []
        if items:
            return _leaves(items)
        parent = by_id.get(node.parent_id or "")
        if parent is not None and parent.id not in seen:
            why = gone(parent, seen | {node.id})
            if why:
                return why
        # The parent stays, or the card hangs under a branch: with nothing linked, nothing said on it and no
        # card of the tree under it, it is empty (an article asked again named it no more, or nothing came to it).
        if not said_on.get(node.id) and not any(kid.status == "active" for kid in kids.get(node.id, [])):
            return EMPTY
        return ""

    def depth(node: KbNode) -> int:
        count, current = 0, by_id.get(node.parent_id or "")
        while current is not None:
            count, current = count + 1, by_id.get(current.parent_id or "")
        return count

    verdict = {node.id: gone(node, {node.id}) for node in cards}
    for node in sorted(cards, key=depth, reverse=True):  # deepest first, so what holds a staying card is lifted last
        held_up = any(kid.status == "active" and not verdict[kid.id] for kid in kids.get(node.id, []))
        if verdict[node.id] and held_up:
            verdict[node.id] = ""
    # decided for all before anything is written: a card under a card that comes back is judged by where it
    # hangs afterwards
    status = {node.id: node.status for node in cards}
    retired = {node.id: node.retired_by for node in cards}
    for node in sorted(cards, key=depth):
        why = verdict[node.id]
        # ``empty`` takes a card off the tree and does not re-mark one that is already off for another reason
        if why and (why != EMPTY or status[node.id] == "active"):
            counts["cards"] += status[node.id] == "active"
            status[node.id], retired[node.id] = "archived", why
        elif status[node.id] == "archived" and retired[node.id] in MACHINE:
            parent = by_id.get(node.parent_id or "")
            if parent is None or status[parent.id] == "active":
                status[node.id], retired[node.id] = "active", ""
                counts["back"] += 1
    for node in cards:
        node.status, node.retired_by = status[node.id], retired[node.id]
    for case in session.execute(select(KbCase).where(KbCase.item_id.is_not(None))).scalars():
        item = session.get(Item, case.item_id) if case.item_id else None
        if item is None or case.starred or case.review.startswith(READER_KEPT):
            continue
        why = _leaves([item])
        marked = case.review.startswith(MACHINE_REVIEWS)
        if not why:
            if marked:
                case.status, case.review, case.reviewed_at = "active", "", None
                counts["back"] += 1
            continue
        if case.status == "active":
            if why == "stale":
                case.review = STALE_REVIEW
            else:
                reason = str(((item.extra or {}).get("signal") or {}).get("why") or "")
                case.review = f"{SIGNAL_REVIEW}（{reason}）" if reason else SIGNAL_REVIEW
            case.status = "rejected"
            case.reviewed_at = utcnow()
            counts["cases"] += 1
    session.flush()
    return counts


# -- the round of tidying after a scan ----------------------------------------------------
QUIET_AFTER = timedelta(days=30)  # how long a branch is left alone after the reader ignored a proposal about it
SPLIT_BATCH = 4
CHECK_BATCH = 8
MIN_SPLIT = 4  # cards a split has to move to be worth the reader's click


def proposal_dict(proposal: KbProposal, session: Session) -> dict[str, Any]:
    node = session.get(KbNode, proposal.node_id) if proposal.node_id else None
    standing = node is not None and node.status == "active"
    return {
        "id": proposal.id,
        "kind": proposal.kind,
        "node_id": proposal.node_id,
        "branch": node.name if standing else "",
        "path": taxonomy.path(session, node) if standing else [],
        "title": proposal.title,
        "why": proposal.why,
        "payload": proposal.payload,
        "status": proposal.status,
        "created_at": iso(proposal.created_at),
        "decided_at": iso(proposal.decided_at),
    }


def _proposal_history(session: Session) -> dict[str, list[KbProposal]]:
    history: dict[str, list[KbProposal]] = {}
    for row in session.execute(select(KbProposal).where(KbProposal.node_id.is_not(None))).scalars():
        history.setdefault(row.node_id or "", []).append(row)
    return history


def _quiet(history: dict[str, list[KbProposal]], node_id: str) -> bool:
    """Whether a branch is left alone: a proposal about it is open, was applied this week, or dismissed lately."""
    now = utcnow()
    for row in history.get(node_id, []):
        if row.status == "open":
            return True
        if row.status == "applied" and row.decided_at is not None and now - row.decided_at < timedelta(days=7):
            return True
        if row.status == "dismissed" and row.decided_at is not None and now - row.decided_at < QUIET_AFTER:
            return True
    return False


def _split_plan(cards: list[KbNode], row: Any) -> list[dict[str, Any]]:
    """The part of a split answer that holds: groups with a name and a definition, each with the cards that hang
    directly under the branch now and the machine placed. Fewer than two groups, or too few cards moving, and
    there is nothing to propose."""
    if not isinstance(row, dict):
        return []
    by_name = {name_key(card.name): card for card in cards if card.placed_by != "user"}
    taken: set[str] = set()
    groups: list[dict[str, Any]] = []
    for group in row.get("groups") or []:
        if not isinstance(group, dict):
            continue
        name = truncate(squash_ws(str(group.get("name") or "")), 40)
        definition = truncate(squash_ws(str(group.get("definition") or "")), 160)
        if not name or not definition:
            continue
        chosen: list[str] = []
        for label in group.get("cards") or []:
            card = by_name.get(name_key(str(label)))
            if card is not None and card.id not in taken:
                taken.add(card.id)
                chosen.append(card.id)
        if chosen:
            groups.append({"name": name, "definition": definition, "cards": chosen})
    moved = sum(len(group["cards"]) for group in groups)
    return groups if len(groups) >= 2 and moved >= MIN_SPLIT else []


def propose_splits(
    services: Any, session: Session, *, emit: Callable[..., None] | None = None, run_id: str | None = None
) -> int:
    """For each category with more cards directly under it than ``SPLIT_AT``, ask the model how to cut it into
    sub-categories. The answer waits in 待整理 as a proposal; nothing moves until the reader applies it."""
    if services.is_demo:
        return 0
    history = _proposal_history(session)
    nodes = active_nodes(session)
    children = _child_map(nodes)
    crowded = [
        (node, [kid for kid in children.get(node.id, []) if kid.kind == "card"])
        for node in nodes
        if node.kind == "branch"
        and node.parent_id is not None
        and not taxonomy.is_unsorted(node)
        and not node.key.startswith(CASE_KEYS)
        and sum(kid.kind == "card" for kid in children.get(node.id, [])) > SPLIT_AT
        and not _quiet(history, node.id)
    ]
    if not crowded:
        return 0
    if emit:
        emit("status", f"{len(crowded)} 个分类的卡片超过 {SPLIT_AT} 张，想怎么拆")
    sources = card_sources(session)
    made = 0
    with services.usage.scope("analysis", run_id):
        for start in range(0, len(crowded), SPLIT_BATCH):
            batch = crowded[start : start + SPLIT_BATCH]
            payload = [
                {
                    "key": node.key,
                    "path": " › ".join(taxonomy.path(session, node)),
                    "definition": node.definition,
                    "children": [
                        {"name": kid.name, "definition": kid.definition}
                        for kid in children.get(node.id, [])
                        if kid.kind == "branch"
                    ],
                    "cards": [
                        {
                            "id": card.id,
                            "name": card.name,
                            "about": _first_point(session, node_id=card.id)[:60],
                            "source": SOURCE_LABEL.get(sources.get(card.id, ""), ""),
                            "reader_placed": card.placed_by == "user",
                        }
                        for card in cards
                    ],
                }
                for node, cards in batch
            ]
            prompt = "卡片太多的分类：\n" + json.dumps(payload, ensure_ascii=False)
            session.commit()  # nothing is written while the model reads
            try:
                data = services.analysis_llm.complete_json(
                    SPLIT_SYSTEM, prompt, temperature=0.2, extra_body=_thinking(services, False)
                )
            except LLMError as exc:
                logger.warning("split proposal failed: %s", exc)
                continue
            rows = data.get("splits") if isinstance(data, dict) else data
            answers = {str(row.get("key") or ""): row for row in (rows or []) if isinstance(row, dict)}
            for node, cards in batch:
                groups = _split_plan(cards, answers.get(node.key))
                if not groups:
                    continue
                why = truncate(squash_ws(str((answers.get(node.key) or {}).get("why") or "")), 160)
                session.add(
                    KbProposal(
                        kind="split",
                        node_id=node.id,
                        title=truncate(f"把「{node.name}」拆成 {len(groups)} 类", 200),
                        why=why,
                        payload={
                            "groups": [
                                {
                                    "name": group["name"],
                                    "definition": group["definition"],
                                    # the names for the page, the ids for applying
                                    "cards": [session.get(KbNode, card_id).name for card_id in group["cards"]],
                                    "card_ids": group["cards"],
                                }
                                for group in groups
                            ]
                        },
                    )
                )
                made += 1
            session.commit()
    if emit and made:
        emit("status", f"提了 {made} 个拆分方案，在知识树页面上等你处理")
    return made


def _check_signature(children: dict[str, list[KbNode]], node: KbNode) -> str:
    return "\n".join(
        f"{kid.key}:{kid.name}:{sum(card.kind == 'card' for card in children.get(kid.id, []))}"
        for kid in children.get(node.id, [])
        if kid.kind == "branch" and not taxonomy.is_unsorted(kid)
    )


def propose_cleanup(
    services: Any, session: Session, *, emit: Callable[..., None] | None = None, run_id: str | None = None
) -> int:
    """Ask the model whether the sub-categories under a category overlap or no longer cover what is under them.
    Only a category whose sub-categories changed since the model last looked is asked about; its sub-categories
    about which the reader ignored a proposal lately are left out."""
    if services.is_demo:
        return 0
    history = _proposal_history(session)
    nodes = active_nodes(session)
    children = _child_map(nodes)
    todo: list[tuple[KbNode, list[KbNode], str]] = []
    for node in nodes:
        if node.kind != "branch" or node.parent_id is None:
            continue
        kids = [
            kid
            for kid in children.get(node.id, [])
            if kid.kind == "branch" and not taxonomy.is_unsorted(kid) and not _quiet(history, kid.id)
        ]
        if len(kids) < 2:
            continue
        signature = _check_signature(children, node)
        if node.check_signature != signature:
            todo.append((node, kids, signature))
    if not todo:
        return 0
    if emit:
        emit("status", f"检查 {len(todo)} 个分类的子类有没有重叠、名字合不合适")
    made = 0
    with services.usage.scope("analysis", run_id):
        for start in range(0, len(todo), CHECK_BATCH):
            batch = todo[start : start + CHECK_BATCH]
            payload = [
                {
                    "key": node.key,
                    "path": " › ".join(taxonomy.path(session, node)),
                    "definition": node.definition,
                    "own_cards": [kid.name for kid in children.get(node.id, []) if kid.kind == "card"][:10],
                    "children": [
                        {
                            "key": kid.key,
                            "name": kid.name,
                            "definition": kid.definition,
                            "designed": kid.key in taxonomy.SLOTS,
                            "cards": sum(card.kind == "card" for card in children.get(kid.id, [])),
                            "examples": [card.name for card in children.get(kid.id, []) if card.kind == "card"][:6],
                        }
                        for kid in kids
                    ],
                }
                for node, kids, _ in batch
            ]
            prompt = "分类和它的子类：\n" + json.dumps(payload, ensure_ascii=False)
            session.commit()  # nothing is written while the model reads
            try:
                data = services.analysis_llm.complete_json(
                    CHECK_SYSTEM, prompt, temperature=0.2, extra_body=_thinking(services, False)
                )
            except LLMError as exc:
                logger.warning("cleanup check failed: %s", exc)
                continue
            rows = data.get("issues") if isinstance(data, dict) else data
            issues = [row for row in (rows or []) if isinstance(row, dict)]
            for node, kids, signature in batch:
                by_key = {kid.key: kid for kid in kids}
                used: set[str] = set()
                for issue in issues:
                    child = by_key.get(str(issue.get("branch") or ""))
                    if child is None or child.id in used:
                        continue
                    kind = str(issue.get("kind") or "")
                    why = truncate(squash_ws(str(issue.get("why") or "")), 160)
                    if kind == "overlap":
                        target = by_key.get(str(issue.get("into") or ""))
                        if target is None or target.id == child.id or target.id in used:
                            continue
                        title, body = f"把「{child.name}」并进「{target.name}」", {"into_id": target.id}
                    elif kind == "rename" and child.key not in taxonomy.SLOTS:
                        name = truncate(squash_ws(str(issue.get("name") or "")), 40)
                        if not name or name_key(name) == name_key(child.name):
                            continue
                        title, body = f"把「{child.name}」改名为「{name}」", {"name": name}
                    else:
                        continue
                    used.update({child.id, str(body.get("into_id") or "")})
                    session.add(
                        KbProposal(
                            kind="merge" if kind == "overlap" else "rename",
                            node_id=child.id,
                            title=title,
                            why=why,
                            payload=body,
                        )
                    )
                    made += 1
                node.check_signature = signature  # asked about these sub-categories now, whatever came of it
            session.commit()
    return made


def propose_removals(session: Session) -> int:
    """A branch the machine grew thirty days ago that has held nothing since: propose to take it out."""
    nodes = active_nodes(session)
    children = _child_map(nodes)
    with_cases = set(
        session.execute(
            select(KbCase.branch_id).where(KbCase.status == "active", KbCase.branch_id.is_not(None))
        ).scalars()
    )
    history = _proposal_history(session)
    made = 0
    for node in nodes:
        if not is_grown(node) or node.origin != "ai" or node.parent_id is None:
            continue
        if utcnow() - node.created_at < QUIET_AFTER or node.id in with_cases:
            continue
        if any(
            kid.kind == "card" or (kid.kind == "branch" and _card_names(children, kid))
            for kid in children.get(node.id, [])
        ):
            continue
        if _quiet(history, node.id):
            continue
        session.add(
            KbProposal(
                kind="remove",
                node_id=node.id,
                title=truncate(f"删掉空了三十天的「{node.name}」", 200),
                why="机器长出这个分类之后，一直没有卡片放进来。",
            )
        )
        made += 1
    session.flush()
    return made


def _fold_branch(session: Session, source: KbNode, target: KbNode) -> None:
    """Fold one sub-category into another beside it: what hangs under it goes there. The name is kept, so the
    machine does not grow it again."""
    for child in session.execute(select(KbNode).where(KbNode.parent_id == source.id)).scalars():
        child.parent_id = target.id
    session.execute(update(KbCase).where(KbCase.branch_id == source.id).values(branch_id=target.id))
    source.status, source.retired_by = "archived", "reader"
    session.flush()


def load_proposal(session: Session, proposal_id: str) -> KbProposal:
    proposal = session.get(KbProposal, proposal_id)
    if proposal is None:
        raise LookupError("这条建议不存在")
    if proposal.status != "open":
        raise ValueError("这条建议已经处理过了")
    return proposal


def apply_proposal(session: Session, proposal: KbProposal) -> None:
    """Do what the proposal says. A card the reader placed since is left where it is, and what is gone is skipped."""
    node = session.get(KbNode, proposal.node_id) if proposal.node_id else None
    if node is None or node.status != "active":
        raise LookupError("这个分类已经不在树里")
    if proposal.kind == "split":
        for group in proposal.payload.get("groups") or []:
            target = _grow_branch(session, {"under": node.key, **group})
            if target is None:
                continue
            for card_id in group.get("card_ids") or []:
                card = session.get(KbNode, card_id)
                if card is None or card.status != "active" or card.parent_id != node.id:
                    continue
                card.parent_id = target.id  # placed by the machine under the reader's eye: no round files it again
                card.placed_by = "ai"
    elif proposal.kind == "merge":
        target = session.get(KbNode, str(proposal.payload.get("into_id") or ""))
        if target is None or target.status != "active" or target.parent_id != node.parent_id:
            raise ValueError("并进去的那个分类已经不在了")
        _fold_branch(session, node, target)
    elif proposal.kind == "rename":
        rename_node(session, node, str(proposal.payload.get("name") or node.name))
    elif proposal.kind == "remove":
        archive_node(session, node)
    else:
        raise ValueError("不认识这条建议")
    proposal.status, proposal.decided_at = "applied", utcnow()
    session.flush()


def dismiss_proposal(session: Session, proposal: KbProposal) -> None:
    proposal.status, proposal.decided_at = "dismissed", utcnow()
    session.flush()


def _ask_again(
    services: Any, session: Session, prefs: dict[str, Any], emit: Callable[..., None] | None
) -> dict[str, int]:
    """Read the numbers again of what the signal refused this month, then take off and bring back accordingly."""
    again = signal.refused(session)
    if again:
        signal.check(services, session, again, prefs, refresh=True, emit=emit)
    session.commit()
    settled = settle_signal(session)
    session.commit()
    return settled


def propose(
    services: Any, session: Session, *, emit: Callable[..., None] | None = None, run_id: str | None = None
) -> dict[str, int]:
    """The proposals of one round: close those about a branch that left the tree, ask how to split what is
    crowded, check the sub-categories for overlap and names, and find the branches that stayed empty."""
    standing = {node.id for node in active_nodes(session)}
    for proposal in session.execute(select(KbProposal).where(KbProposal.status == "open")).scalars():
        if proposal.node_id not in standing:
            proposal.status, proposal.decided_at = "dismissed", utcnow()
    session.flush()
    return {
        "splits": propose_splits(services, session, emit=emit, run_id=run_id),
        "cleanup": propose_cleanup(services, session, emit=emit, run_id=run_id),
        "removals": propose_removals(session),
    }


def tidy(
    services: Any, session: Session, *, emit: Callable[..., None] | None = None, run_id: str | None = None
) -> dict[str, Any]:
    """What follows a scan, by the five rules of ADR 0002: file what is new, ask again for what the signal
    refused, propose what should be split or cleaned up, and rewrite the 导语 of the branches that changed.
    Each step is on its own: one that fails costs a warning and the next still runs. On a day with nothing
    new no model is asked. Returns what each step did."""
    done: dict[str, Any] = {}
    if services.is_demo:
        return done
    prefs = get_preferences(session)
    steps: list[tuple[str, Callable[[], Any]]] = [
        (
            "filed",
            lambda: {
                **file_cards(services, session, emit=emit).summary(),
                "cases": file_cases(services, session, emit=emit)["cases"],
            },
        ),
        ("signal", lambda: _ask_again(services, session, prefs, emit)),
        ("proposals", lambda: propose(services, session, emit=emit, run_id=run_id)),
        ("leads", lambda: write_leads(services, session, emit=emit, changed_only=True, run_id=run_id)),
    ]
    for name, step in steps:
        try:
            done[name] = step()
        except Exception as exc:  # one step failing must not keep the next from running
            session.rollback()
            logger.exception("tidy: %s failed", name)
            if emit:
                emit("warn", f"整理知识树时「{name}」这一步没有做成：{exc}")
    return done


# -- what the pages read ---------------------------------------------------------------
def _item_ref(item: Item | None) -> dict[str, Any] | None:
    if item is None:
        return None
    return {
        "id": item.id,
        "title": item.title,
        "url": item.url,
        "source_name": item.source_name,
        "publisher_name": publisher_name(item.publisher),
        "source_type": item.source_type,
        "published_at": iso(item.published_at),
    }


def _items_by_id(session: Session, ids: list[str]) -> dict[str, Item]:
    return {item.id: item for item in session.execute(select(Item).where(Item.id.in_(ids))).scalars()}


def point_places(session: Session, point_ids: list[str]) -> dict[str, list[dict[str, Any]]]:
    """Where statements are written in a 成稿, by point (ADR 0010): the 成稿, its section, the sentence, and the
    reference the sentence cites, with the page of that reference when the library holds it."""
    if not point_ids:
        return {}
    rows = session.execute(
        select(KbDocPlace, KbDocSection, KbDoc, KbDocRef, Item)
        .join(KbDocSection, KbDocSection.id == KbDocPlace.section_id)
        .join(KbDoc, KbDoc.id == KbDocPlace.doc_id)
        .outerjoin(KbDocRef, and_(KbDocRef.doc_id == KbDoc.id, KbDocRef.n == KbDocPlace.ref))
        .outerjoin(Item, Item.id == KbDocRef.item_id)
        .where(KbDocPlace.point_id.in_(point_ids))
        .order_by(KbDoc.title, KbDocSection.sort_order)
    ).all()
    places: dict[str, list[dict[str, Any]]] = {}
    for place, section, doc, ref, page in rows:
        places.setdefault(place.point_id, []).append(
            {
                "doc": {"id": doc.id, "title": doc.title, "url": doc.url},
                "section": {"id": section.id, "number": section.number, "title": section.title},
                "quote": place.quote,
                "ref": (
                    {
                        "n": ref.n,
                        "title": ref.title,
                        "url": ref.url,
                        "note": ref.note,
                        "item_id": page.id if page else None,
                    }
                    if ref is not None
                    else None
                ),
            }
        )
    return places


def point_dict(
    point: KbPoint,
    item: Item | None = None,
    *,
    by: Item | None = None,
    places: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """A statement for the pages. ``by`` is the newer article that marked it 过时, when one did. ``places`` are
    where a 成稿 writes it (``point_places``), when one does."""
    return {
        "id": point.id,
        "facet": point.facet,
        "text": point.text,
        "quote": point.quote,
        "state": point.state,
        "state_label": STATE_LABEL.get(point.state, point.state),
        "starred": point.starred,
        "origin": point.origin or "",  # reader: the reader's own sentence, 「我确认的」
        "created_at": iso(point.created_at),
        "item": _item_ref(item),
        # where a 成稿 writes it: empty for a statement that comes from an article only
        "docs": places or [],
        "stale": (
            {"item": _item_ref(by), "quote": point.stale_quote, "why": point.stale_why, "at": iso(point.stale_at)}
            if point.stale_by
            else None
        ),
    }


def card_sources(session: Session) -> dict[str, str]:
    """For each card, where what it says comes from: paper when a paper is among its sources, else repo when a
    repository is, else hand (a team's own article). A card nothing is linked to has no entry."""
    found: dict[str, set[str]] = {}
    rows = session.execute(
        select(kb_node_items.c.node_id, Item.source_type)
        .join(Item, Item.id == kb_node_items.c.item_id)
        .join(KbNode, KbNode.id == kb_node_items.c.node_id)
        .where(KbNode.kind == "card")
    )
    for node_id, kind in rows:
        found.setdefault(node_id, set()).add(kind)
    return {
        node_id: "paper" if "paper" in kinds else "repo" if "repo" in kinds else "hand"
        for node_id, kinds in found.items()
    }


def node_dict(node: KbNode, source: str = "") -> dict[str, Any]:
    return {
        "id": node.id,
        "parent_id": node.parent_id,
        "kind": node.kind,
        "card_kind": node.card_kind or None,
        "card_kind_label": CARD_KINDS.get(node.card_kind, ""),
        "name": node.name,
        "name_en": node.name_en,
        "focus": node.focus,
        "key": node.key,
        "definition": node.definition,
        "origin": node.origin,
        "starred": node.starred,
        "fresh": is_fresh(node),
        # true on a branch the machine grew that the reader has not opened yet
        "new": is_new(node),
        "lead": node.lead,
        # hand | paper | repo on a card: where what it says comes from
        "source": source or None,
        # ai | user on a card: who put it where it hangs
        "placed_by": node.placed_by or None,
        "opened_at": iso(node.opened_at),
        "created_at": iso(node.created_at),
        "is_root": node.parent_id is None,
    }


def case_node(case: KbCase, parent_id: str) -> dict[str, Any]:
    """A practice case as a leaf of the tree, under the kind of agent it is about. Shaped like a node, so the
    page draws it in the same place."""
    return {
        "id": case.id,
        "parent_id": parent_id,
        "kind": "case",
        "card_kind": None,
        "card_kind_label": "",
        "name": case.title,
        "name_en": "",
        "focus": case.focus,
        "key": "",
        "definition": "",
        "origin": "case",
        "starred": case.starred,
        "fresh": False,
        "new": False,
        "lead": "",
        "source": None,
        "placed_by": None,
        "opened_at": None,
        "created_at": iso(case.created_at),
        "is_root": False,
        "team": case.team,
        "points": 0,
        "items": 0,
        "cases": 1,
        "cards": 0,
        "has_fresh": False,
        "has_new": False,
        "stale": 0,
        "publishers": {},
        "sources": dict.fromkeys(SOURCE_LABEL, 0),
        "children": [],
    }


def _case_cards(session: Session, case_id: str) -> list[KbNode]:
    # ordered by name: the link table has no order of its own
    return list(
        session.execute(
            select(KbNode)
            .join(kb_case_cards, kb_case_cards.c.node_id == KbNode.id)
            .where(kb_case_cards.c.case_id == case_id, KbNode.status == "active")
            .order_by(KbNode.name)
        ).scalars()
    )


def case_dict(session: Session, case: KbCase, item: Item | None = None, *, cards: bool = True) -> dict[str, Any]:
    # the 成稿 that records the case, when it is not one article's (ADR 0010)
    doc = session.get(KbDoc, case.doc_id) if case.doc_id else None
    return {
        "id": case.id,
        "team": case.team,
        "title": case.title,
        "focus": case.focus,
        "status": case.status,
        "starred": case.starred,
        "review": case.review,
        "reviewed_at": iso(case.reviewed_at),
        "published_at": iso(case.published_at),
        "created_at": iso(case.created_at),
        "item": _item_ref(item),
        "doc": {"id": doc.id, "title": doc.title, "url": doc.url} if doc is not None else None,
        "cards": [node_dict(node) for node in _case_cards(session, case.id)] if cards else [],
    }


def tree(session: Session) -> dict[str, Any]:
    """The whole tree with what stands under each node, for the knowledge page. Practice cases are leaves under
    the kind of agent they are about, and every branch counts its cards by where they come from."""
    nodes = active_nodes(session)
    points = dict(session.execute(select(KbPoint.node_id, func.count()).group_by(KbPoint.node_id)).all())
    items = dict(session.execute(select(kb_node_items.c.node_id, func.count()).group_by(kb_node_items.c.node_id)).all())
    cases = dict(
        session.execute(
            select(kb_case_cards.c.node_id, func.count(func.distinct(kb_case_cards.c.case_id)))
            .join(KbCase, KbCase.id == kb_case_cards.c.case_id)
            .where(KbCase.status == "active")
            .group_by(kb_case_cards.c.node_id)
        ).all()
    )
    sources = card_sources(session)
    # statements a newer first-hand article showed to be 过时, per card: what the 依据过时 lens of the map lights
    stale = dict(
        session.execute(
            select(KbPoint.node_id, func.count()).where(KbPoint.stale_by.isnot(None)).group_by(KbPoint.node_id)
        ).all()
    )
    # the official authors who published this month and how many of their articles stand under each card:
    # what the 官方作者这个月 lens lights (by published date, or the day the library took it in)
    month_ago = utcnow() - timedelta(days=30)
    publishers: dict[str, dict[str, int]] = {}
    for node_id, publisher, count in session.execute(
        select(kb_node_items.c.node_id, Item.publisher, func.count())
        .join(Item, Item.id == kb_node_items.c.item_id)
        .where(func.coalesce(Item.published_at, Item.fetched_at) >= month_ago, Item.publisher != "")
        .group_by(kb_node_items.c.node_id, Item.publisher)
    ):
        publishers.setdefault(node_id, {})[publisher] = count
    leaves: dict[str, list[KbCase]] = {}
    for case in session.execute(
        select(KbCase)
        .where(KbCase.status == "active", KbCase.branch_id.is_not(None))
        .order_by(KbCase.published_at.desc().nullslast(), KbCase.created_at.desc())
    ).scalars():
        leaves.setdefault(case.branch_id, []).append(case)
    children = _child_map(nodes)

    def build(node: KbNode) -> dict[str, Any]:
        kids = [build(child) for child in children.get(node.id, [])]
        if node.kind == "branch":
            kids.extend(case_node(case, node.id) for case in leaves.get(node.id, []))
        data = node_dict(node, sources.get(node.id, ""))
        data.update(
            points=points.get(node.id, 0),
            items=items.get(node.id, 0),
            cases=cases.get(node.id, 0),
            stale=stale.get(node.id, 0),
            publishers=dict(publishers.get(node.id, {})) if is_card(node) else {},
            children=kids,
        )
        data["cards"] = int(is_card(node)) + sum(kid["cards"] for kid in kids)
        data["cases"] = data["cases"] + sum(kid["cases"] for kid in kids)
        data["stale"] = data["stale"] + sum(kid["stale"] for kid in kids)
        for kid in kids:  # a branch's publishers are its cards' publishers, added
            for key, number in kid["publishers"].items():
                data["publishers"][key] = data["publishers"].get(key, 0) + number
        tally = dict.fromkeys(SOURCE_LABEL, 0)
        if is_card(node) and data["source"] in tally:
            tally[data["source"]] += 1
        for kid in kids:
            for key in tally:
                tally[key] += kid["sources"][key]
        data["sources"] = tally
        data["has_fresh"] = data["fresh"] or any(kid["has_fresh"] for kid in kids)
        data["has_new"] = data["new"] or any(kid["has_new"] for kid in kids)
        return data

    tops = [node for node in nodes if node.parent_id is None]
    roots = [build(node) for node in tops]
    # A proposal about a branch that left the tree is not shown; the next round of tidying closes it.
    standing = {node.id for node in nodes}
    waiting = [
        proposal_dict(proposal, session)
        for proposal in session.execute(
            select(KbProposal).where(KbProposal.status == "open").order_by(KbProposal.created_at)
        ).scalars()
        if proposal.node_id in standing
    ]
    return {
        "roots": roots,
        # what the machine proposes and the reader has not decided yet
        "proposals": waiting,
        "counts": {
            "branches": sum(1 for node in nodes if node.kind == "branch" and node.parent_id is not None),
            "cards": sum(root_["cards"] for root_ in roots),
            "points": sum(points.get(node.id, 0) for node in nodes),
            "cases": session.execute(
                select(func.count()).select_from(KbCase).where(KbCase.status == "active")
            ).scalar_one(),
            # statements a newer first-hand article showed to be 过时
            "stale": session.execute(
                select(func.count()).select_from(KbPoint).where(KbPoint.stale_by.isnot(None))
            ).scalar_one(),
            "fresh": sum(1 for node in nodes if is_fresh(node)),
            "new": sum(1 for node in nodes if is_new(node)),
            "sources": {key: sum(root_["sources"][key] for root_ in roots) for key in SOURCE_LABEL},
            # cards out of the tree: by the signal, and by the reader
            "retired": dict(
                session.execute(
                    select(KbNode.retired_by, func.count())
                    .where(KbNode.kind == "card", KbNode.status == "archived", KbNode.retired_by != "")
                    .group_by(KbNode.retired_by)
                ).all()
            ),
        },
    }


def card_docs(session: Session, node_id: str) -> list[dict[str, Any]]:
    """The 成稿 that write on a card, by their places on its statements."""
    return [
        {"id": doc.id, "title": doc.title, "url": doc.url}
        for doc in session.execute(
            select(KbDoc)
            .join(KbDocPlace, KbDocPlace.doc_id == KbDoc.id)
            .join(KbPoint, KbPoint.id == KbDocPlace.point_id)
            .where(KbPoint.node_id == node_id)
            .distinct()
            .order_by(KbDoc.title)
        ).scalars()
    ]


def card_detail(session: Session, node: KbNode) -> dict[str, Any]:
    if not is_card(node):
        raise LookupError("这个节点是分支，没有栏目")
    data = node_dict(node, card_sources(session).get(node.id, ""))
    data["path"] = node_path(session, node)
    data["aliases"] = list(node.aliases or [])
    points = list(
        session.execute(
            select(KbPoint).where(KbPoint.node_id == node.id).order_by(KbPoint.sort_order, KbPoint.created_at)
        ).scalars()
    )
    items = _items_by_id(
        session,
        [point.item_id for point in points if point.item_id] + [point.stale_by for point in points if point.stale_by],
    )
    places = point_places(session, [point.id for point in points])
    grouped: dict[str, list[dict[str, Any]]] = {}
    for point in points:
        grouped.setdefault(point.facet, []).append(
            point_dict(
                point,
                items.get(point.item_id),
                by=items.get(point.stale_by) if point.stale_by else None,
                places=places.get(point.id),
            )
        )
    ordered = [*FACETS[node.card_kind], *(key for key in grouped if key not in FACETS[node.card_kind])]
    data["facets"] = [
        {"key": key, "label": facet_label(key, node), "points": grouped[key]}
        for key in ordered
        if key in grouped  # a facet nothing was said about is not drawn
    ]
    data["facet_options"] = [{"value": key, "label": facet_label(key, node)} for key in FACETS[node.card_kind]]
    data["tags"] = (
        list(
            session.execute(
                select(kb_node_tags.c.tag).where(kb_node_tags.c.node_id == node.id).order_by(kb_node_tags.c.tag)
            ).scalars()
        )
        if node.focus == "eval"
        else []
    )
    linked = list(
        session.execute(
            select(Item)
            .join(kb_node_items, kb_node_items.c.item_id == Item.id)
            .where(kb_node_items.c.node_id == node.id)
        ).scalars()
    )
    linked.sort(key=lambda item: item.published_at or item.created_at, reverse=True)
    data["articles"] = [_item_ref(item) for item in linked]
    data["docs"] = card_docs(session, node.id)
    data["used_in"] = [
        case_dict(session, case, cards=False)
        for case in session.execute(
            select(KbCase)
            .join(kb_case_cards, kb_case_cards.c.case_id == KbCase.id)
            .where(kb_case_cards.c.node_id == node.id, KbCase.status == "active")
            .order_by(KbCase.published_at.desc().nullslast(), KbCase.created_at.desc())
        ).scalars()
    ]
    children = [child for child in active_nodes(session) if child.parent_id == node.id]
    data["children"] = [node_dict(child) for child in children]
    # Where the card may be moved to: every other active node that is not inside it. The tree is read once:
    # a path per node from a fresh query made this page take two seconds.
    inside = descendants(session, [node.id]) | {node.id}
    by_id = {row.id: row for row in session.execute(select(KbNode)).scalars()}
    places = [
        {"id": other.id, "name": other.name, "path": " › ".join([*_path_of(by_id, other), other.name])}
        for other in active_nodes(session)
        if other.id not in inside
    ]
    data["places"] = places
    return data


def case_detail(session: Session, case: KbCase) -> dict[str, Any]:
    points = list(
        session.execute(
            select(KbPoint).where(KbPoint.case_id == case.id).order_by(KbPoint.sort_order, KbPoint.created_at)
        ).scalars()
    )
    items = _items_by_id(
        session,
        [point.item_id for point in points if point.item_id] + [point.stale_by for point in points if point.stale_by],
    )
    places = point_places(session, [point.id for point in points])
    grouped: dict[str, list[dict[str, Any]]] = {}
    for point in points:
        grouped.setdefault(point.facet, []).append(
            point_dict(
                point,
                items.get(point.item_id),
                by=items.get(point.stale_by) if point.stale_by else None,
                places=places.get(point.id),
            )
        )
    data = case_dict(session, case, session.get(Item, case.item_id) if case.item_id else None)
    if data["doc"]:
        # the section the case is written in, for the page to open the 成稿 there
        data["doc"]["section"] = next(
            (spot["section"]["number"] for point in points for spot in places.get(point.id) or []), ""
        )
    data["fields"] = [
        {"key": key, "label": label, "points": grouped.get(key, [])} for key, label in CASE_FACETS if grouped.get(key)
    ]
    return data


def cases(session: Session, *, limit: int = 12, team: str = "") -> dict[str, Any]:
    """The practice cases, newest first."""
    stmt = select(KbCase).where(KbCase.status == "active")
    if team:
        stmt = stmt.where(KbCase.team == team)
    rows = list(
        session.execute(
            stmt.order_by(KbCase.published_at.desc().nullslast(), KbCase.created_at.desc()).limit(limit)
        ).scalars()
    )
    items = _items_by_id(session, [case.item_id for case in rows if case.item_id])
    teams = dict(
        session.execute(select(KbCase.team, func.count()).where(KbCase.status == "active").group_by(KbCase.team)).all()
    )
    return {
        "cases": [case_dict(session, case, items.get(case.item_id)) for case in rows],
        "total": session.execute(select(func.count()).select_from(stmt.order_by(None).subquery())).scalar_one(),
        "teams": sorted(teams.items(), key=lambda row: (-row[1], row[0])),
    }


# -- the tree seen from one item, or by a query ----------------------------------------------
_CASE_FACET_LABEL = dict(CASE_FACETS)


def item_knowledge(session: Session, item: Item) -> dict[str, Any]:
    """What the tree holds from one item, for its page: every card on the tree it is linked to, with the points
    the item gave each, and the practice case recorded from it. A case links its article to the cards it used,
    so a card can be listed without a point from this item."""
    cards = list(
        session.execute(
            select(KbNode)
            .join(kb_node_items, kb_node_items.c.node_id == KbNode.id)
            .where(kb_node_items.c.item_id == item.id, KbNode.status == "active", KbNode.kind == "card")
            .order_by(KbNode.focus, KbNode.name)
        ).scalars()
    )
    given: dict[str, list[KbPoint]] = {}
    counts: dict[str, int] = {}
    if cards:
        ids = [card.id for card in cards]
        for point in session.execute(
            select(KbPoint)
            .where(KbPoint.node_id.in_(ids), KbPoint.item_id == item.id, KbPoint.origin != "reader")
            .order_by(KbPoint.sort_order, KbPoint.created_at)
        ).scalars():
            given.setdefault(point.node_id or "", []).append(point)
        counts = dict(
            session.execute(
                select(KbPoint.node_id, func.count()).where(KbPoint.node_id.in_(ids)).group_by(KbPoint.node_id)
            ).all()
        )
    by_id = {row.id: row for row in session.execute(select(KbNode)).scalars()}
    sources = card_sources(session)
    case = (
        session.execute(
            select(KbCase)
            .where(KbCase.item_id == item.id, KbCase.status == "active")
            .order_by(KbCase.created_at.desc())
        )
        .scalars()
        .first()
    )
    return {
        "cards": [
            {
                **node_dict(card, sources.get(card.id, "")),
                "path": _path_of(by_id, card),
                # what the card says in all, from every source
                "point_count": counts.get(card.id, 0),
                # what this item gave it
                "points": [
                    {
                        "id": point.id,
                        "facet": point.facet,
                        "facet_label": facet_label(point.facet, card),
                        "text": point.text,
                        "state": point.state,
                        "state_label": STATE_LABEL.get(point.state, point.state),
                        "starred": point.starred,
                        "stale": point.stale_by is not None,
                    }
                    for point in given.get(card.id, [])
                ],
            }
            for card in cards
        ],
        "case": (
            {
                **case_dict(session, case, item, cards=False),
                "points": session.execute(
                    select(func.count()).select_from(KbPoint).where(KbPoint.case_id == case.id)
                ).scalar_one(),
            }
            if case is not None
            else None
        ),
    }


def card_statements(
    session: Session, node_id: str, *, limit: int = 6, without_item: str | None = None
) -> list[tuple[KbPoint, Item | None]]:
    """Points of one card with the article each comes from, starred and cross-validated first. Those from
    ``without_item`` are left out, as are the ones with no article to cite, and the reader's own (``origin``)."""
    stmt = select(KbPoint).where(KbPoint.node_id == node_id, KbPoint.item_id.is_not(None), KbPoint.origin != "reader")
    if without_item:
        stmt = stmt.where(KbPoint.item_id != without_item)
    points = list(
        session.execute(
            stmt.order_by(KbPoint.starred.desc(), (KbPoint.state == "cross").desc(), KbPoint.created_at).limit(limit)
        ).scalars()
    )
    items = _items_by_id(session, [point.item_id for point in points if point.item_id])
    return [(point, items.get(point.item_id or "")) for point in points]


def add_reader_point(
    session: Session, *, node: KbNode, text: str, facet: str = "", item: Item | None = None, quote: str = ""
) -> KbPoint:
    """A sentence the reader puts on a card by hand: ``origin='reader'`` (我确认的), with the article it rests on as
    evidence. The same words on the same card are not written twice; the point already there comes back. ``facet``
    is a facet key or the label the pages show, and anything the card has no room for lands in its first facet."""
    clean = truncate(squash_ws(text), 300)
    if not clean:
        raise ValueError("请写一句话")
    if not is_card(node) or node.status != "active":
        raise ValueError("这里不是一张在用的卡")
    key = name_key(clean)
    for point in session.execute(select(KbPoint).where(KbPoint.node_id == node.id)).scalars():
        if name_key(point.text) == key:
            return point
    allowed = FACETS[node.card_kind]
    chosen = FACET_KEYS.get(squash_ws(facet), "")
    point_facet = chosen if chosen in allowed else (facet if facet in allowed else allowed[0])
    point = KbPoint(
        node_id=node.id,
        facet=point_facet,
        text=clean,
        quote=truncate(squash_ws(quote), 240),
        state="single",
        origin="reader",
        item_id=item.id if item is not None else None,
        sort_order=0,
    )
    session.add(point)
    session.flush()
    return point


def reader_points(session: Session, *, limit: int = 200) -> list[tuple[KbPoint, KbNode | None, Item | None]]:
    """The sentences the reader sank onto the tree, newest first, with the card and the article each rests on."""
    rows = session.execute(
        select(KbPoint, KbNode, Item)
        .outerjoin(KbNode, KbNode.id == KbPoint.node_id)
        .outerjoin(Item, Item.id == KbPoint.item_id)
        .where(KbPoint.origin == "reader")
        .order_by(KbPoint.created_at.desc())
        .limit(limit)
    ).all()
    return [(point, node, item) for point, node, item in rows]


def search_points(session: Session, query: str, limit: int = 8) -> list[dict[str, Any]]:
    """Points on the tree that match a query, by what they say or by the card they belong to, closest matches
    first. Each comes with where it stands, so an answer can say so.

    A word many points share (LLM, agent) says little about which point answers the query, and a rare one
    chooses: the rarer the word among all the points, the more its match counts for."""
    terms = relevance_terms(query)
    if not terms:
        return []
    by_term = [match_parts(term) for term in terms]
    parts = [part for term in by_term for part in term]
    # A statement a 成稿 makes has no article of its own. It is searched when the reference it cites is in the
    # library, because that page is what an answer cites (ADR 0010).
    written: dict[str, dict[str, Any]] = {}
    for point_id, doc_id, number, n, page in session.execute(
        select(KbDocPlace.point_id, KbDocPlace.doc_id, KbDocSection.number, KbDocPlace.ref, KbDocRef.item_id)
        .join(KbDocSection, KbDocSection.id == KbDocPlace.section_id)
        .outerjoin(KbDocRef, and_(KbDocRef.doc_id == KbDocPlace.doc_id, KbDocRef.n == KbDocPlace.ref))
        .where(KbDocRef.item_id.is_not(None))
    ):
        written[point_id] = {"doc": doc_id, "section": number, "ref": n, "item_id": page}
    titles = dict(
        session.execute(
            select(KbDoc.id, KbDoc.title).where(KbDoc.id.in_({row["doc"] for row in written.values()}))
        ).all()
    )
    readable = and_(or_(KbPoint.item_id.is_not(None), KbPoint.id.in_(written)), KbPoint.origin != "reader")
    found: list[tuple[KbPoint, KbNode | None, KbCase | None]] = []
    found += [
        (point, card, None)
        for point, card in session.execute(
            select(KbPoint, KbNode)
            .join(KbNode, KbNode.id == KbPoint.node_id)
            .where(
                KbNode.status == "active",
                readable,
                or_(
                    contains_any(KbPoint.text, parts),
                    contains_any(KbNode.name, parts),
                    contains_any(KbNode.name_en, parts),
                ),
            )
        )
    ]
    found += [
        (point, None, case)
        for point, case in session.execute(
            select(KbPoint, KbCase)
            .join(KbCase, KbCase.id == KbPoint.case_id)
            .where(KbCase.status == "active", readable, contains_any(KbPoint.text, parts))
        )
    ]
    said = [text.lower() for (text,) in session.execute(select(KbPoint.text).where(readable))]
    weight = {part: math.log(1 + len(said) / (1 + sum(1 for text in said if part in text))) for part in parts}

    def rank(row: tuple[KbPoint, KbNode | None, KbCase | None]) -> tuple[float, int, bool, Any]:
        point, card, _case = row
        text = f"{card.name if card is not None else ''} {point.text}".lower()
        held = {part for part in parts if part in text}
        met = sum(1 for term in by_term if all(part in held for part in term))
        return sum(weight[part] for part in held), met, point.state == "cross", point.created_at

    by_id = {row.id: row for row in session.execute(select(KbNode)).scalars()}
    rows: list[dict[str, Any]] = []
    for point, card, case in sorted(found, key=rank, reverse=True)[: max(0, int(limit))]:
        if card is not None:
            where = _path_of(by_id, card)
            place = {"kind": "card", "card": {"id": card.id, "name": card.name, "path": where}}
            label = facet_label(point.facet, card)
        else:
            branch = by_id.get(case.branch_id) if case is not None and case.branch_id else None
            place = {
                "kind": "case",
                "case": {
                    "id": case.id,
                    "name": case.title,
                    "team": case.team,
                    "path": _path_of(by_id, branch) + [branch.name] if branch is not None else [],
                },
            }
            label = _CASE_FACET_LABEL.get(point.facet, point.facet)
        rows.append(
            {
                "id": point.id,
                "text": point.text,
                "facet": label,
                "state": point.state,
                "state_label": STATE_LABEL.get(point.state, point.state),
                "quote": truncate(point.quote, 200),
                # the page an answer cites: the statement's own article, or the one a 成稿 cites for it
                "item_id": point.item_id or written.get(point.id, {}).get("item_id"),
                **(
                    {
                        "doc": {
                            "title": titles.get(written[point.id]["doc"], ""),
                            "section": written[point.id]["section"],
                            "ref": written[point.id]["ref"],
                        }
                    }
                    if point.id in written
                    else {}
                ),
                # the newer article that showed this statement to be 过时, when one did
                **({"stale_by": point.stale_by, "stale_why": point.stale_why or None} if point.stale_by else {}),
                **place,
            }
        )
    return rows


def authors(session: Session, days: int | None = None) -> list[dict[str, Any]]:
    """The 一手作者 registry, with how many first-hand articles on a 关注点 each has in the library, and with
    ``days``, how many of them are that recent."""
    where = [Item.publisher != "", Item.first_hand.is_(True), Item.focus.in_(FOCUS)]
    counts = dict(session.execute(select(Item.publisher, func.count()).where(*where).group_by(Item.publisher)).all())
    recent: dict[str, int] = {}
    if days:
        since = utcnow() - timedelta(days=days)
        recent = dict(
            session.execute(
                select(Item.publisher, func.count())
                .where(*where, func.coalesce(Item.published_at, Item.created_at) >= since)
                .group_by(Item.publisher)
            ).all()
        )
    return [
        {
            "key": publisher.key,
            "name": publisher.name,
            "articles": counts.get(publisher.key, 0),
            "recent": recent.get(publisher.key, 0),
        }
        for publisher in PUBLISHERS
    ]


# -- what the reader changes ------------------------------------------------------------
def add_node(
    session: Session, *, parent_id: str, kind: str, card_kind: str = "", name: str, name_en: str = ""
) -> KbNode:
    """A branch or an empty card the reader puts on the tree. The machine fills an empty card later."""
    parent = session.get(KbNode, parent_id)
    if parent is None or parent.status != "active":
        raise LookupError("位置不存在")
    clean = truncate(squash_ws(name), 80)
    if not clean:
        raise ValueError("请写一个名字")
    # A card is found by its name, so no two cards share one. A branch is found by its key, so its name need only
    # differ from the branches beside it: the designed tree has a Coding agent in three places.
    if kind == "card" and find_card(session, clean, include_archived=False) is not None:
        raise ValueError("已有同名的卡片")
    beside = session.execute(
        select(KbNode).where(KbNode.parent_id == parent.id, KbNode.kind == "branch", KbNode.status == "active")
    ).scalars()
    if kind == "branch" and any(name_key(row.name) == name_key(clean) for row in beside):
        raise ValueError("这个位置下已有同名的分支")
    if kind == "card":
        if card_kind not in CARD_KINDS:
            raise ValueError("请选择卡片的种类")
    elif kind != "branch":
        raise ValueError("节点类型不正确")
    node = KbNode(
        parent_id=parent.id,
        focus=parent.focus,
        kind=kind,
        card_kind=card_kind if kind == "card" else "",
        name=clean,
        name_en=truncate(squash_ws(name_en), 80),
        origin="user",
        placed_by="user" if kind == "card" else "",
        opened_at=utcnow(),  # the reader made it, so it is not waiting to be sorted
        sort_order=1000,
    )
    session.add(node)
    session.flush()
    return node


def rename_node(session: Session, node: KbNode, name: str) -> None:
    clean = truncate(squash_ws(name), 80)
    if not clean:
        raise ValueError("请写一个名字")
    node.name = clean


def move_node(session: Session, node: KbNode, parent_id: str | None) -> None:
    """Hang the node, with everything under it, somewhere else. A 关注点 stays where it is."""
    if node.parent_id is None:
        raise ValueError("关注点不能移动")
    if not parent_id or parent_id == node.id:
        raise ValueError("请选择一个位置")
    parent = session.get(KbNode, parent_id)
    if parent is None or parent.status != "active":
        raise LookupError("位置不存在")
    if parent_id in descendants(session, [node.id]):
        raise ValueError("不能移到自己的子节点下面")
    node.parent_id = parent.id
    inside = [node, *(session.get(KbNode, other_id) for other_id in descendants(session, [node.id]))]
    for other in inside:
        if other is None:
            continue
        other.focus = parent.focus  # the 关注点 a node belongs to is kept on every node under the root
        if other.kind == "card":
            other.placed_by = "user"  # the reader placed it: the machine leaves it there and learns from it
    session.flush()


def archive_node(session: Session, node: KbNode) -> None:
    """Take a node out of the tree. What hung under it moves up; the name is kept so it is not made again."""
    if node.parent_id is None:
        raise ValueError("关注点不能删除")
    for child in session.execute(select(KbNode).where(KbNode.parent_id == node.id)).scalars():
        child.parent_id = node.parent_id
    session.execute(update(KbCase).where(KbCase.branch_id == node.id).values(branch_id=node.parent_id))
    node.status, node.retired_by = "archived", "reader"
    session.flush()


def merge_nodes(session: Session, source: KbNode, target: KbNode) -> None:
    """Fold one card into another: its points, articles, cases and children go to the other card."""
    if source.parent_id is None or target.parent_id is None:
        raise ValueError("关注点不能合并")
    if source.id == target.id:
        raise ValueError("请选择另一张卡片")
    session.execute(update(KbPoint).where(KbPoint.node_id == source.id).values(node_id=target.id))
    for link in session.execute(select(kb_node_items.c.item_id).where(kb_node_items.c.node_id == source.id)).scalars():
        _link(session, kb_node_items, node_id=target.id, item_id=link)
    for link in session.execute(select(kb_case_cards.c.case_id).where(kb_case_cards.c.node_id == source.id)).scalars():
        _link(session, kb_case_cards, case_id=link, node_id=target.id)
    for tag in session.execute(select(kb_node_tags.c.tag).where(kb_node_tags.c.node_id == source.id)).scalars():
        _link(session, kb_node_tags, node_id=target.id, tag=tag)
    session.execute(update(KbCase).where(KbCase.branch_id == source.id).values(branch_id=target.id))
    for child in session.execute(select(KbNode).where(KbNode.parent_id == source.id)).scalars():
        child.parent_id = target.id
    aliases = [label for label in (source.name, *(source.aliases or [])) if name_key(label) != name_key(target.name)]
    target.aliases = list(dict.fromkeys([*target.aliases, *aliases]))
    target.starred = target.starred or source.starred
    session.execute(delete(KbSighting).where(KbSighting.name_key == name_key(source.name)))
    source.status, source.parent_id = "archived", None
    session.flush()


def load_point(session: Session, point_id: str) -> KbPoint:
    point = session.get(KbPoint, point_id)
    if point is None:
        raise LookupError("知识点不存在")
    return point


def patch_point(
    session: Session,
    point: KbPoint,
    *,
    facet: str | None = None,
    starred: bool | None = None,
    stale: bool | None = None,
) -> None:
    """Star a point, move it to another facet of its card, or take off its 过时 mark. Its text is never changed.

    A mark the reader took off is not put back: the reader's word stands, as it does for a case."""
    if starred is not None:
        point.starred = starred
    if stale is False and point.stale_by:
        point.stale_by, point.stale_quote, point.stale_why, point.stale_at = None, "", "", None
        point.stale_kept = True
    if facet:
        if point.case_id is not None:
            allowed = CASE_FACET_KEYS
        else:
            node = session.get(KbNode, point.node_id) if point.node_id else None
            allowed = FACETS[node.card_kind] if node is not None else ()
        wanted = FACET_KEYS.get(facet, facet)
        if wanted not in allowed:
            raise ValueError("这个栏目不属于这类卡片")
        point.facet = wanted
    session.flush()


def patch_case(session: Session, case: KbCase, *, status: str | None = None, starred: bool | None = None) -> None:
    if status is not None:
        if status not in ("active", "rejected"):
            raise ValueError("实践案例的状态不正确")
        case.status = status
        if status == "active" and case.review.startswith(MACHINE_REVIEWS):
            case.review = READER_KEPT  # the reader says it stays: the machine does not take it out again
    if starred is not None:
        case.starred = starred
    session.flush()

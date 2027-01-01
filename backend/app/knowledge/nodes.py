"""The tree's words and places: what a card, a facet and a point are called, where a node sits, and how a
model's answer is read.

The vocabulary every other file of the knowledge domain reads: the kinds of card, the facets of each kind and
their labels, the facets of a practice case, what a point's state and a card's sources are called, and why a
card left the tree. The places: the two roots, whether a node is a card, fresh, new, grown by the machine or the
reader's, the active nodes, a node by id, a card by name, the branch a new card hangs under, a node's descendants
and its path, the outline the model is shown, the seed of an empty tree, and ``rows``: the list a model's JSON
answer is read as. Every other file of ``app/knowledge`` may import this one; it imports none of them."""

from __future__ import annotations

from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.base.utils import name_key, squash_ws
from app.collect.judge import FOCUS
from app.knowledge import taxonomy
from app.models import KbNode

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


# 具体案例 under both roots: cases hang there, and nothing else
CASE_KEYS = tuple(f"{focus}.case" for focus in FOCUS)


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


def child_map(nodes: list[KbNode]) -> dict[str, list[KbNode]]:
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


def path_of(by_id: dict[str, KbNode], node: KbNode) -> list[str]:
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
    return path_of(by_id, node)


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


def rows(value: Any, limit: int) -> list[dict[str, Any]]:
    """The statements of one facet or field, as dictionaries whatever shape the model used."""
    entries = value if isinstance(value, list) else ([] if value is None else [value])
    found: list[dict[str, Any]] = []
    for entry in entries:
        if isinstance(entry, dict) and squash_ws(str(entry.get("text") or "")):
            found.append(entry)
        elif isinstance(entry, str) and squash_ws(entry):
            found.append({"text": entry})
        if len(found) >= limit:
            break
    return found


# A card an article was linked to, named no more when the article was asked again, with nothing else on it
EMPTY = "empty"


def protected(node: KbNode) -> bool:
    """A card the reader made, placed or starred is the reader's: the signal does not take it out."""
    return bool(node.starred or node.origin == "user" or node.placed_by == "user")

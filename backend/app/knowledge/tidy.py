"""One round of tidying after a scan: file what is unfiled, write the leads, and propose what only the reader
may decide.

``tidy`` files the cards and cases (``filing``) and writes the 导语, then asks the model for three kinds of
proposals: a sub-category that holds too many cards may be split (``SPLIT_SYSTEM``), a card that repeats another
may be cleaned up (``CHECK_SYSTEM``), and a branch nothing hangs under may be removed. The reader applies or
dismisses them (``apply_proposal``, ``dismiss_proposal``)."""

from __future__ import annotations

import json
import logging
from collections.abc import Callable
from datetime import timedelta
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.base.llm import LLMError, thinking_option
from app.base.preferences import get_preferences
from app.base.utils import name_key, squash_ws, truncate, utcnow
from app.knowledge import signal, taxonomy
from app.knowledge.extract import grow_branch
from app.knowledge.filing import card_names, file_cards, file_cases, first_point, write_leads
from app.knowledge.nodes import CASE_KEYS, SOURCE_LABEL, active_nodes, child_map, is_grown
from app.knowledge.prompts import (
    CHECK_SYSTEM,
    SPLIT_SYSTEM,
)
from app.knowledge.reader import archive_node, rename_node
from app.knowledge.stale import settle_signal
from app.knowledge.tree import card_sources
from app.models import (
    KbCase,
    KbNode,
    KbProposal,
)

logger = logging.getLogger(__name__)


# How many cards a sub-category may hold before the model is asked for a split (ADR 0002, rule 3)
SPLIT_AT = 12


QUIET_AFTER = timedelta(days=30)  # how long a branch is left alone after the reader ignored a proposal about it


SPLIT_BATCH = 4


CHECK_BATCH = 8


MIN_SPLIT = 4  # cards a split has to move to be worth the reader's click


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
    children = child_map(nodes)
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
                            "about": first_point(session, node_id=card.id)[:60],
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
                    SPLIT_SYSTEM,
                    prompt,
                    temperature=0.2,
                    extra_body=thinking_option(services.settings.provider_key, False),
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
    children = child_map(nodes)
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
                    CHECK_SYSTEM,
                    prompt,
                    temperature=0.2,
                    extra_body=thinking_option(services.settings.provider_key, False),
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
    children = child_map(nodes)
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
            kid.kind == "card" or (kid.kind == "branch" and card_names(children, kid))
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
            target = grow_branch(session, {"under": node.key, **group})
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

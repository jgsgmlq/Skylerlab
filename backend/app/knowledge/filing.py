"""Filing: where the cards and cases already on the tree belong, and a 导语 for each branch.

After a scan the model is shown the cards and cases nobody filed yet with the tree's definitions, and says
which sub-category each belongs under (``FILING_SYSTEM``, ``CASE_FILING_SYSTEM``): ``file_cards``,
``unfiled_cases``, ``file_cases``. Then it writes one lead sentence per grown branch (``LEAD_SYSTEM``,
``write_leads``). The round of tidying (``tidy``) calls these."""

from __future__ import annotations

import json
import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.base.llm import LLMError, thinking_option
from app.base.utils import squash_ws, truncate
from app.collect.judge import FOCUS, FOCUS_LABEL
from app.knowledge import taxonomy
from app.knowledge.extract import grow_branch, hangable
from app.knowledge.nodes import CARD_KINDS, SOURCE_LABEL, active_nodes, child_map, descendants, is_grown
from app.knowledge.prompts import (
    CASE_FILING_SYSTEM,
    FILING_SYSTEM,
    LEAD_SYSTEM,
)
from app.knowledge.tree import card_sources
from app.models import (
    Item,
    KbCase,
    KbNode,
    KbPoint,
    kb_node_items,
)

logger = logging.getLogger(__name__)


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


def first_point(session: Session, *, node_id: str | None = None, case_id: str | None = None) -> str:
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
    branch = hangable(session, taxonomy.ensure(session, squash_ws(str(row.get("key") or ""))))
    if branch is not None:
        return branch, "key"
    proposal = row.get("new")
    if isinstance(proposal, dict):
        branch = grow_branch(session, proposal)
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
            FILING_SYSTEM, prompt, temperature=0.1, extra_body=thinking_option(services.settings.provider_key, False)
        )

    with services.usage.scope("analysis"):
        for start in range(0, len(todo), FILE_BATCH):
            batch = todo[start : start + FILE_BATCH]
            payload = [
                {
                    "id": node.id,
                    "name": node.name,
                    "kind": CARD_KINDS.get(node.card_kind, ""),
                    "about": first_point(session, node_id=node.id),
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
            "about": first_point(session, case_id=case.id),
            "belongs_to": FOCUS_LABEL.get(case.focus, ""),
        }
        for case in rows
    ]
    prompt = f"现有分类：\n{_case_outline(session)}\n\n要归位的实践案例：\n" + json.dumps(payload, ensure_ascii=False)
    session.commit()
    try:
        with services.usage.scope("analysis"):
            data = services.analysis_llm.complete_json(
                CASE_FILING_SYSTEM,
                prompt,
                temperature=0.1,
                extra_body=thinking_option(services.settings.provider_key, False),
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
            made = grow_branch(session, {"under": f"{case.focus}.case", **row["new"]}, min_depth=1)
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


def card_names(children: dict[str, list[KbNode]], node: KbNode) -> list[str]:
    """The names of the cards under a node, its own first, then those under what hangs under it."""
    kids = children.get(node.id, [])
    names = [kid.name for kid in kids if kid.kind == "card"]
    for kid in kids:  # a sub-category, or a card the reader nested other cards under
        if kid.kind != "case":
            names.extend(card_names(children, kid))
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
    children = child_map(nodes)
    titles = _case_titles(session)
    holders: list[tuple[KbNode, str]] = []
    for node in nodes:
        if node.kind != "branch" or node.parent_id is None:
            continue
        signature = "\n".join([*card_names(children, node), *titles.get(node.id, [])])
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
                    LEAD_SYSTEM,
                    prompt,
                    temperature=0.3,
                    extra_body=thinking_option(services.settings.provider_key, False),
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

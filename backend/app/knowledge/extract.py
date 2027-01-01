"""Extraction: the statements of a first-hand article taken onto cards as points.

``extract_items`` takes what is still worth extracting (``to_extract``: first-hand, not read yet, enough text),
fetches the page when the search snippet is too short (``fetch_text``), asks the model a chunk at a time
(``EXTRACT_SYSTEM``) and writes what it answered (``apply_extraction``): new cards, points in the facets they
belong to, links to the article. A grown card hangs under the branch the model files it in (``parent_for``); a
card that is the reader's is not linked over. The 过时 check that follows an extraction is ``stale.mark_stale``.
A 成稿 read into the tree (``docs``) uses the same writing functions."""

from __future__ import annotations

import contextvars
import json
import logging
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import timedelta
from typing import Any

from sqlalchemy import delete, select, update
from sqlalchemy.orm import Session

from app.base.llm import LLMError, thinking_option
from app.base.utils import iso, name_key, similarity, squash_ws, truncate, utcnow
from app.collect.judge import FOCUS
from app.collect.publishers import publisher_name
from app.knowledge import signal, taxonomy
from app.knowledge.nodes import (
    CARD_KINDS,
    CASE_FACET_KEYS,
    CASE_KEYS,
    EMPTY,
    FACET_KEYS,
    FACETS,
    find_card,
    find_parent,
    is_card,
    outline,
    protected,
    root,
    rows,
)
from app.knowledge.prompts import EXTRACT_SYSTEM
from app.knowledge.stale import MACHINE, mark_stale
from app.models import (
    Item,
    ItemContent,
    KbCase,
    KbExtraction,
    KbNode,
    KbPoint,
    KbSighting,
    kb_case_cards,
    kb_node_items,
    kb_node_tags,
)

logger = logging.getLogger(__name__)


# What a page has to give before an article is taken from it rather than from its search snippet
TEXT_MIN_CHARS = 2000


# How long a page that would not come is left alone before it is asked for again
FETCH_RETRY = timedelta(days=7)


# How many articles are asked about at one time; the tree is read again between batches
EXTRACT_CHUNK = 12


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
    from app.collect.ingest import store_content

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
    from app.collect.analysis import material_for  # here: analysis imports demo, which imports analysis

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


def is_about_material(text: str) -> bool:
    """A statement about the article (what it leaves out, what was not checked) is not a point about the thing."""
    return text.startswith("材料") or any(mark in text for mark in _ABOUT_MATERIAL)


def _facet_of(row: dict[str, Any], allowed: tuple[str, ...]) -> str:
    """The facet a statement belongs to: the one the model named if the owner has it, else the first."""
    named = FACET_KEYS.get(squash_ws(str(row.get("facet") or "")), "")
    return named if named in allowed else allowed[0]


def write_points(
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
        if not key or key in existing or per_facet.get(point_facet, 0) >= 6 or is_about_material(text):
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


def link(session: Session, table: Any, **values: str) -> None:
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


def hangable(session: Session, node: KbNode | None) -> KbNode | None:
    """Whether a card may hang under a node: under a sub-category or deeper, never directly under a root or a
    category of the first level, and not in 待归类 by the model's own choice."""
    if node is None or node.kind != "branch" or taxonomy.is_unsorted(node) or node.key.startswith(CASE_KEYS):
        return None
    return node if taxonomy.depth(session, node) >= 2 else None


def grow_branch(session: Session, proposal: Any, *, min_depth: int = 2) -> KbNode | None:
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


def parent_for(session: Session, concept: dict[str, Any], item: Item | None, *, focus: str = "") -> KbNode | None:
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
    chosen = hangable(session, chosen)
    if chosen is None:
        chosen = grow_branch(session, concept.get("new_branch"))
    return chosen if chosen is not None else taxonomy.unsorted(session, top.focus)


def case_branch(session: Session, practice: dict[str, Any], focus: str) -> KbNode | None:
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
        made = grow_branch(session, {"under": case_key, **new}, min_depth=1)
        if made is not None:
            return made
    return None


def create_card(session: Session, name: str, concept: dict[str, Any], parent: KbNode) -> KbNode:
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
    node = create_card(session, str(concept.get("name") or key), concept, parent_for(session, concept, item))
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
        if not protected(node)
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
                    node = create_card(session, name, concept, parent_for(session, concept, item))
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
        given = rows(concept.get("points"), 24)
        if node is None and seen:
            node = subject
        points = write_points(session, given, node=node, item=item)
        stats["points"] += len(points)
        if seen:
            key = name_key(str(concept.get("name")))
            session.execute(delete(KbSighting).where(KbSighting.name_key == key, KbSighting.item_id == item.id))
            session.add(
                KbSighting(name_key=key, item_id=item.id, team=team, payload=concept, point_ids=[p.id for p in points])
            )
        else:
            link(session, kb_node_items, node_id=node.id, item_id=item.id)
            if node.focus == "eval":
                for tag in (concept.get("dimensions") or [])[:6]:
                    if isinstance(tag, str) and squash_ws(tag):
                        link(session, kb_node_tags, node_id=node.id, tag=truncate(squash_ws(tag), 32))
    session.flush()

    # 3. The practice case, when the article reports what the team did
    if practice is not None:
        branch = case_branch(session, practice, item.focus)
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
            written += len(write_points(session, rows(practice.get(key), 3), case=case, item=item, facet=key))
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
                    link(session, kb_case_cards, case_id=case.id, node_id=node.id)
                    link(session, kb_node_items, node_id=node.id, item_id=item.id)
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
        return services.analysis_llm.complete_json(
            EXTRACT_SYSTEM, prompt, extra_body=thinking_option(services.settings.provider_key, False)
        )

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


# How near the names of two cards have to be, among several a re-read article could mean, for one to stand for the other
OWN_ALIKE = 0.35

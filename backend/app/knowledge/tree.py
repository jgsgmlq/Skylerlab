"""What the pages read of the tree, and what a query or one item sees of it.

The tree itself (``tree``), a card with its points, facets, sources and cases (``card_detail``), the cases
(``cases``, ``case_detail``), the knowledge of one item (``item_knowledge``), the points a search finds
(``search_points``), the authors of a period (``authors``), and the shapes a point, a node and a proposal take
on the page. Nothing here writes."""

from __future__ import annotations

import math
from datetime import timedelta
from typing import Any

from sqlalchemy import and_, func, or_, select
from sqlalchemy.orm import Session

from app.base.search.base import relevance_terms
from app.base.utils import iso, truncate, utcnow
from app.collect.judge import FOCUS
from app.collect.library import contains_any, match_parts
from app.collect.publishers import PUBLISHERS, publisher_name
from app.knowledge import taxonomy
from app.knowledge.nodes import (
    CARD_KINDS,
    CASE_FACETS,
    FACETS,
    SOURCE_LABEL,
    STATE_LABEL,
    active_nodes,
    child_map,
    descendants,
    facet_label,
    is_card,
    is_fresh,
    is_new,
    node_path,
    path_of,
)
from app.models import (
    Item,
    KbCase,
    KbDoc,
    KbDocPlace,
    KbDocRef,
    KbDocSection,
    KbNode,
    KbPoint,
    KbProposal,
    kb_case_cards,
    kb_node_items,
    kb_node_tags,
)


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


def item_ref(item: Item | None) -> dict[str, Any] | None:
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
        "item": item_ref(item),
        # where a 成稿 writes it: empty for a statement that comes from an article only
        "docs": places or [],
        "stale": (
            {"item": item_ref(by), "quote": point.stale_quote, "why": point.stale_why, "at": iso(point.stale_at)}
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
        "item": item_ref(item),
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
    children = child_map(nodes)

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
    data["articles"] = [item_ref(item) for item in linked]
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
        {"id": other.id, "name": other.name, "path": " › ".join([*path_of(by_id, other), other.name])}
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
                "path": path_of(by_id, card),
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
            where = path_of(by_id, card)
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
                    "path": path_of(by_id, branch) + [branch.name] if branch is not None else [],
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

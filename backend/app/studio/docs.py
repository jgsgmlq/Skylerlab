"""成稿 on the pages: the list with what each left on the tree, the text of one with the statements of each
section, and the detail of one.

A 成稿 is read into the tree by ``app/knowledge/docs.py``. This file is the studio domain's (the reading and
the listing of a 成稿) and moves there in B8; until then it stays under ``services/``."""

from __future__ import annotations

from typing import Any

from sqlalchemy import case, func, select
from sqlalchemy.orm import Session

from app.base.utils import iso
from app.knowledge import nodes, tree
from app.models import (
    Item,
    KbCase,
    KbDoc,
    KbDocPlace,
    KbDocRef,
    KbDocSection,
    KbNode,
    KbPoint,
)


def _head(doc: KbDoc) -> dict[str, Any]:
    return {
        "id": doc.id,
        "title": doc.title,
        "url": doc.url,
        "edition": doc.edition,
        "dated_at": iso(doc.dated_at),
        "imported_at": iso(doc.imported_at),
        "chars": doc.chars,
    }


def _counts(session: Session, doc_id: str = "") -> dict[str, dict[str, int]]:
    """What of each 成稿 stands on the tree now: the sections read, the statements on an active card, the cards
    they are on, the statements marked 过时, the cases. A statement whose card left the tree is not counted."""
    found: dict[str, dict[str, int]] = {}
    stmt = (
        select(
            KbDoc.id,
            func.count(func.distinct(KbPoint.id)),
            func.count(func.distinct(KbPoint.node_id)),
            func.count(func.distinct(case((KbPoint.stale_by.isnot(None), KbPoint.id)))),
        )
        .join(KbDocPlace, KbDocPlace.doc_id == KbDoc.id)
        .join(KbPoint, KbPoint.id == KbDocPlace.point_id)
        .join(KbNode, KbNode.id == KbPoint.node_id)
        .where(KbNode.status == "active")
        .group_by(KbDoc.id)
    )
    for doc_id_, points, cards, stale in session.execute(stmt.where(KbDoc.id == doc_id) if doc_id else stmt):
        found[doc_id_] = {"points": points, "cards": cards, "stale": stale}
    cases = dict(
        session.execute(
            select(KbCase.doc_id, func.count()).where(KbCase.status == "active").group_by(KbCase.doc_id)
        ).all()
    )
    read = dict(
        session.execute(
            select(KbDocSection.doc_id, func.count()).where(KbDocSection.skipped == "").group_by(KbDocSection.doc_id)
        ).all()
    )
    docs_ = session.execute(select(KbDoc.id).where(KbDoc.id == doc_id) if doc_id else select(KbDoc.id)).scalars()
    for other in docs_:
        entry = found.setdefault(other, {"points": 0, "cards": 0, "stale": 0})
        entry["cases"], entry["sections"] = cases.get(other, 0), read.get(other, 0)
    return found


def _outline(session: Session) -> dict[str, list[dict[str, Any]]]:
    """Every 成稿's section titles in the order of the text, for a search over them without the text."""
    outline: dict[str, list[dict[str, Any]]] = {}
    for section in session.execute(select(KbDocSection).order_by(KbDocSection.sort_order)).scalars():
        outline.setdefault(section.doc_id, []).append(
            {"id": section.id, "number": section.number, "title": section.title, "level": section.level}
        )
    return outline


def listing(session: Session) -> dict[str, Any]:
    """The 成稿 the knowledge layer has read, the latest first, with what each left on the tree."""
    counts = _counts(session)
    outline = _outline(session)
    return {
        "docs": [
            {**_head(doc), "counts": counts[doc.id], "sections": outline.get(doc.id, [])}
            for doc in session.execute(select(KbDoc).order_by(KbDoc.imported_at.desc())).scalars()
        ]
    }


def text(session: Session, doc: KbDoc) -> dict[str, Any]:
    """One 成稿 as it is read: the text of every section in order, with how many statements the tree holds from
    each and on how many cards, and the reference list. ``detail`` says what the tree holds from a section;
    the text is the larger part, so it is read only when the 成稿 is opened."""
    sections = session.execute(
        select(KbDocSection).where(KbDocSection.doc_id == doc.id).order_by(KbDocSection.sort_order)
    ).scalars()
    given = {
        row[0]: (row[1], row[2])
        for row in session.execute(
            select(KbDocPlace.section_id, func.count(KbPoint.id), func.count(func.distinct(KbPoint.node_id)))
            .join(KbPoint, KbPoint.id == KbDocPlace.point_id)
            .where(KbDocPlace.doc_id == doc.id)
            .group_by(KbDocPlace.section_id)
        ).all()
    }
    refs = session.execute(select(KbDocRef).where(KbDocRef.doc_id == doc.id).order_by(KbDocRef.n)).scalars()
    return {
        **_head(doc),
        "sections": [
            {
                "id": section.id,
                "number": section.number,
                "title": section.title,
                "level": section.level,
                "skipped": section.skipped,
                "text": section.text,
                "points": given.get(section.id, (0, 0))[0],
                "cards": given.get(section.id, (0, 0))[1],
            }
            for section in sections
        ],
        "refs": [
            {"n": ref.n, "title": ref.title, "url": ref.url, "note": ref.note, "item_id": ref.item_id} for ref in refs
        ],
    }


def detail(session: Session, doc: KbDoc) -> dict[str, Any]:
    """One 成稿 for the page: every section in the order of the text, each with the statements read from it that
    stand on the tree (their card, their 过时 mark, the reference they cite) and the cases recorded from it."""
    sections = list(
        session.execute(
            select(KbDocSection).where(KbDocSection.doc_id == doc.id).order_by(KbDocSection.sort_order)
        ).scalars()
    )
    refs = {ref.n: ref for ref in session.execute(select(KbDocRef).where(KbDocRef.doc_id == doc.id)).scalars()}
    points: dict[str, list[dict[str, Any]]] = {}
    rows = session.execute(
        select(KbDocPlace, KbPoint, KbNode, Item)
        .join(KbPoint, KbPoint.id == KbDocPlace.point_id)
        .join(KbNode, KbNode.id == KbPoint.node_id)
        .outerjoin(Item, Item.id == KbPoint.stale_by)
        .where(KbDocPlace.doc_id == doc.id, KbNode.status == "active")
        .order_by(KbNode.name, KbPoint.sort_order, KbPoint.created_at)
    )
    for place, point, card, by in rows:
        ref = refs.get(place.ref) if place.ref is not None else None
        points.setdefault(place.section_id, []).append(
            {
                "id": point.id,
                "text": point.text,
                "starred": point.starred,
                "quote": place.quote,
                "card": {"id": card.id, "name": card.name, "card_kind_label": nodes.CARD_KINDS.get(card.card_kind, "")},
                "facet": nodes.facet_label(point.facet, card),
                "stale": {"why": point.stale_why, "by": tree.item_ref(by)} if point.stale_by else None,
                "ref": {"n": ref.n, "title": ref.title, "url": ref.url, "item_id": ref.item_id} if ref else None,
            }
        )
    cases: dict[str, list[dict[str, Any]]] = {}
    for section_id, case_ in session.execute(
        select(KbDocPlace.section_id, KbCase)
        .join(KbPoint, KbPoint.id == KbDocPlace.point_id)
        .join(KbCase, KbCase.id == KbPoint.case_id)
        .where(KbDocPlace.doc_id == doc.id, KbCase.status == "active")
        .distinct()
        .order_by(KbCase.published_at)
    ):
        cases.setdefault(section_id, []).append({"id": case_.id, "team": case_.team, "title": case_.title})
    made = set((doc.stats or {}).get("cards") or [])
    return {
        **_head(doc),
        "stats": doc.stats or {},
        "counts": _counts(session, doc.id)[doc.id],
        # the cards the reading made, by the reading's own count, some of which may have left the tree since
        "new_cards": len(made),
        "sections": [
            {
                "id": section.id,
                "number": section.number,
                "title": section.title,
                "level": section.level,
                "skipped": section.skipped,
                "chars": len(section.text or ""),
                "points": points.get(section.id, []),
                "cases": cases.get(section.id, []),
            }
            for section in sections
        ],
    }

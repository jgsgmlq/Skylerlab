"""课题: a question the reader follows for long. What the pages read of one, and what the reader does to one.

The 研究现状 itself is written by the machine in versions (``services/synthesis.py``); nothing here writes a
version. This reads a topic with its current version, its claims and what each claim rests on, and does what the
reader asks for directly: start a topic (typed, from a lead or from a finished report), change or archive it,
link a card, write a note, add an unresolved question, and say of a claim that it is confirmed, still so,
corrected or rejected. The reader's wording is kept apart from the machine's (``reader_text`` beside ``text``),
and a rejected claim is never deleted: its words stay, to compare the next version with (plan 5.4)."""

from __future__ import annotations

from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.base.utils import iso, name_key, new_id, squash_ws, utcnow
from app.knowledge import nodes, tree
from app.models import (
    Item,
    KbCase,
    KbDoc,
    KbDocSection,
    KbNode,
    KbPoint,
    Lead,
    ResearchTopic,
    Run,
    TopicClaim,
    TopicClaimEvidence,
    TopicNote,
    TopicVersion,
    topic_cards,
)
from app.serializers import run_brief

STATUSES = ("tracking", "archived")
# what the reader said of a claim; "" until they said anything
READER_STATES = ("confirmed", "still", "corrected", "rejected")
# the statements a version holds to be true now, and among them the ones that are a change from the version before
LIVE = ("new", "kept", "revised")
CHANGES = ("new", "revised")
DISPOSITIONS = ("new", "kept", "revised", "retired")
QUESTION_RANGE = (2, 500)
WHY_MAX = 2000
NOTE_RANGE = (1, 5000)
OPEN_MAX = 500
HEAD_CLAIMS = 3  # what the list shows of a topic's 研究现状
CARD_RESULTS = 8  # what a search for a card to link answers


# -- finding --------------------------------------------------------------------------
def load_topic(session: Session, topic_id: str) -> ResearchTopic:
    topic = session.get(ResearchTopic, topic_id)
    if topic is None:
        raise LookupError("课题不存在")
    return topic


def current_version(session: Session, topic_id: str) -> TopicVersion | None:
    """The version with the highest number: what is held to be true now."""
    return session.execute(
        select(TopicVersion).where(TopicVersion.topic_id == topic_id).order_by(TopicVersion.number.desc())
    ).scalars().first()


def version_by_number(session: Session, topic_id: str, number: int) -> TopicVersion:
    version = session.execute(
        select(TopicVersion).where(TopicVersion.topic_id == topic_id, TopicVersion.number == number)
    ).scalars().first()
    if version is None:
        raise LookupError("这一版研究现状不存在")
    return version


def claims_of(session: Session, version_id: str) -> list[TopicClaim]:
    """The statements of one version, in the order the page reads them."""
    return list(
        session.execute(
            select(TopicClaim)
            .where(TopicClaim.version_id == version_id)
            .order_by(TopicClaim.sort_order, TopicClaim.created_at, TopicClaim.id)
        ).scalars()
    )


# -- what a claim rests on ------------------------------------------------------------
def _items_by_id(session: Session, ids: list[str | None]) -> dict[str, Item]:
    wanted = list(dict.fromkeys(item_id for item_id in ids if item_id))
    if not wanted:
        return {}
    return {item.id: item for item in session.execute(select(Item).where(Item.id.in_(wanted))).scalars()}


def _item_ref(item: Item | None) -> dict[str, Any] | None:
    if item is None:
        return None
    return {
        "id": item.id,
        "title": item.title,
        "url": item.url,
        "source_name": item.source_name,
        "published_at": iso(item.published_at),
        "first_hand": item.first_hand,
    }


def _point_refs(session: Session, point_ids: list[str]) -> dict[str, dict[str, Any]]:
    """A statement of the tree by id: its words, the card or the case it is written on, the article it comes from
    and the 成稿 that write it with their sections (a statement of no article was written by a 成稿, ADR 0010)."""
    if not point_ids:
        return {}
    points = list(session.execute(select(KbPoint).where(KbPoint.id.in_(point_ids))).scalars())
    by_id = {
        node.id: node
        for node in session.execute(
            select(KbNode).where(KbNode.id.in_([point.node_id for point in points if point.node_id]))
        ).scalars()
    }
    cases = {
        case.id: case
        for case in session.execute(
            select(KbCase).where(KbCase.id.in_([point.case_id for point in points if point.case_id]))
        ).scalars()
    }
    items = _items_by_id(session, [point.item_id for point in points])
    places = tree.point_places(session, [point.id for point in points])
    refs: dict[str, dict[str, Any]] = {}
    for point in points:
        node, case = by_id.get(point.node_id or ""), cases.get(point.case_id or "")
        refs[point.id] = {
            "id": point.id,
            "text": point.text,
            "card": (
                {"id": node.id, "name": node.name, "card_kind_label": nodes.CARD_KINDS.get(node.card_kind, "")}
                if node is not None
                else None
            ),
            "case": {"id": case.id, "title": case.title, "team": case.team} if case is not None else None,
            "item": _item_ref(items.get(point.item_id)),
            "docs": places.get(point.id, []),
        }
    return refs


def _doc_refs(session: Session, wanted: list[tuple[str, str, str]]) -> dict[str, dict[str, Any] | None]:
    """A 成稿 by id, with the section its passage is written in: the first section of the text that holds the
    quote. The evidence row keeps no section of its own, so a passage that is empty or found nowhere gives none.
    Keyed by the evidence row's id, since two rows may cite one 成稿 in different sections."""
    docs = {
        doc.id: doc
        for doc in session.execute(select(KbDoc).where(KbDoc.id.in_([doc_id for _, doc_id, _ in wanted]))).scalars()
    }
    sections: dict[str, list[KbDocSection]] = {}
    for section in session.execute(
        select(KbDocSection).where(KbDocSection.doc_id.in_(list(docs))).order_by(KbDocSection.sort_order)
    ).scalars():
        sections.setdefault(section.doc_id, []).append(section)
    refs: dict[str, dict[str, Any] | None] = {}
    for row_id, doc_id, quote in wanted:
        doc = docs.get(doc_id)
        if doc is None:
            refs[row_id] = None
            continue
        passage = squash_ws(quote)
        section = next((row for row in sections.get(doc_id, []) if passage and passage in row.text), None)
        refs[row_id] = {
            "id": doc.id,
            "title": doc.title,
            "section": {"number": section.number, "title": section.title} if section is not None else None,
        }
    return refs


def _refs(session: Session, rows: list[TopicClaimEvidence]) -> dict[str, dict[str, Any] | None]:
    """For each evidence row, what the page shows as the source, by id of the row."""
    items = _items_by_id(session, [row.item_id for row in rows if row.kind == "item"])
    points = _point_refs(session, [row.point_id for row in rows if row.kind == "point" and row.point_id])
    case_ids = [row.case_id for row in rows if row.kind == "case" and row.case_id]
    cases = (
        {case.id: case for case in session.execute(select(KbCase).where(KbCase.id.in_(case_ids))).scalars()}
        if case_ids
        else {}
    )
    docs = _doc_refs(session, [(row.id, row.doc_id or "", row.quote) for row in rows if row.kind == "doc"])
    refs: dict[str, dict[str, Any] | None] = {}
    for row in rows:
        if row.kind == "item":
            refs[row.id] = _item_ref(items.get(row.item_id or ""))
        elif row.kind == "point":
            refs[row.id] = points.get(row.point_id or "")
        elif row.kind == "case":
            case = cases.get(row.case_id or "")
            refs[row.id] = {"id": case.id, "title": case.title, "team": case.team} if case is not None else None
        elif row.kind == "doc":
            refs[row.id] = docs.get(row.id)
        else:
            refs[row.id] = None
    return refs


def _evidence_by_claim(session: Session, claim_ids: list[str]) -> dict[str, list[TopicClaimEvidence]]:
    if not claim_ids:
        return {}
    grouped: dict[str, list[TopicClaimEvidence]] = {}
    for row in session.execute(
        select(TopicClaimEvidence)
        .where(TopicClaimEvidence.claim_id.in_(claim_ids))
        .order_by(TopicClaimEvidence.claim_id, TopicClaimEvidence.n)
    ).scalars():
        grouped.setdefault(row.claim_id, []).append(row)
    return grouped


def claim_dicts(session: Session, claims: list[TopicClaim]) -> list[dict[str, Any]]:
    """Statements for the pages, each with its evidence and what the page needs to show the source of each."""
    grouped = _evidence_by_claim(session, [claim.id for claim in claims])
    refs = _refs(session, [row for rows in grouped.values() for row in rows])
    return [claim_dict(claim, grouped.get(claim.id, []), refs) for claim in claims]


def claim_dict(
    claim: TopicClaim, evidence: list[TopicClaimEvidence], refs: dict[str, dict[str, Any] | None]
) -> dict[str, Any]:
    return {
        "id": claim.id,
        "nature": claim.nature,
        "evidence_state": claim.evidence_state,
        "stale": claim.stale,
        "text": claim.text,
        "why": claim.why,
        "disposition": claim.disposition,
        "replaces_id": claim.replaces_id,
        "reason": claim.reason,
        "change": claim.change or {},
        "reader_state": claim.reader_state,
        "reader_at": iso(claim.reader_at),
        "reader_text": claim.reader_text,
        "evidence": [
            {
                "n": row.n,
                "kind": row.kind,
                "item_id": row.item_id,
                "point_id": row.point_id,
                "case_id": row.case_id,
                "doc_id": row.doc_id,
                "read_depth": row.read_depth,
                "original": row.original,
                "supported": row.supported,
                "quote": row.quote,
                "ref": refs.get(row.id),
            }
            for row in evidence
        ],
    }


def _counts(claims: list[TopicClaim]) -> dict[str, int]:
    return {kind: sum(1 for claim in claims if claim.disposition == kind) for kind in DISPOSITIONS}


def version_dict(session: Session, version: TopicVersion) -> dict[str, Any]:
    """One update of the 研究现状: its lead, what is disputed and unresolved, and its statements with what each
    rests on."""
    claims = claims_of(session, version.id)
    return {
        "id": version.id,
        "number": version.number,
        "trigger": version.trigger,
        "run_id": version.run_id,
        "created_at": iso(version.created_at),
        "summary": version.summary,
        "model": version.model,
        "total_tokens": version.total_tokens,
        "disputes": version.disputes or [],
        "open": version.open or [],
        "counts": _counts(claims),
        "claims": claim_dicts(session, claims),
    }


# -- a topic as the pages read it ------------------------------------------------------
def _current_versions(session: Session, topic_ids: list[str]) -> dict[str, TopicVersion]:
    """The current version of each of these topics, in one read; the highest number comes last."""
    if not topic_ids:
        return {}
    rows = session.execute(
        select(TopicVersion).where(TopicVersion.topic_id.in_(topic_ids)).order_by(TopicVersion.number)
    ).scalars()
    return {version.topic_id: version for version in rows}


def _head_claims(session: Session, version_ids: list[str]) -> dict[str, list[TopicClaim]]:
    """The first statements of each version that are held now: not retired, and not one the reader rejected."""
    head: dict[str, list[TopicClaim]] = {}
    if not version_ids:
        return head
    rows = session.execute(
        select(TopicClaim)
        .where(
            TopicClaim.version_id.in_(version_ids),
            TopicClaim.disposition.in_(LIVE),
            TopicClaim.reader_state != "rejected",
        )
        .order_by(TopicClaim.version_id, TopicClaim.sort_order, TopicClaim.created_at, TopicClaim.id)
    ).scalars()
    for claim in rows:
        bucket = head.setdefault(claim.version_id, [])
        if len(bucket) < HEAD_CLAIMS:
            bucket.append(claim)
    return head


def brief(session: Session, topic: ResearchTopic) -> dict[str, Any]:
    return briefs(session, [topic])[0]


def _version_brief(version: TopicVersion) -> dict[str, Any]:
    return {
        "id": version.id,
        "number": version.number,
        "trigger": version.trigger,
        "created_at": iso(version.created_at),
    }


def briefs(session: Session, topics: list[ResearchTopic]) -> list[dict[str, Any]]:
    """The list's view of each topic: what it asks, the head of its 研究现状, how much changed in the last update,
    and how many cards and runs hang on it. One read per kind for the whole page."""
    ids = [topic.id for topic in topics]
    versions = _current_versions(session, ids)
    version_ids = [version.id for version in versions.values()]
    head = _head_claims(session, version_ids)
    changes = dict(
        session.execute(
            select(TopicClaim.version_id, func.count())
            .where(TopicClaim.version_id.in_(version_ids), TopicClaim.disposition.in_(CHANGES))
            .group_by(TopicClaim.version_id)
        ).all()
    )
    # the cards on the tree now: a linked card that was taken off the tree is not counted until it is back
    cards = dict(
        session.execute(
            select(topic_cards.c.topic_id, func.count())
            .join(KbNode, KbNode.id == topic_cards.c.node_id)
            .where(topic_cards.c.topic_id.in_(ids), KbNode.status == "active")
            .group_by(topic_cards.c.topic_id)
        ).all()
    )
    runs = dict(
        session.execute(
            select(Run.topic_id, func.count()).where(Run.topic_id.in_(ids)).group_by(Run.topic_id)
        ).all()
    )
    out = []
    for topic in topics:
        version = versions.get(topic.id)
        held = head.get(version.id, []) if version is not None else []
        out.append(
            {
                "id": topic.id,
                "question": topic.question,
                "why": topic.why,
                "status": topic.status,
                "origin": topic.origin,
                "created_at": iso(topic.created_at),
                "updated_at": iso(topic.updated_at),
                "last_run_at": iso(topic.last_run_at),
                "synthesized_at": iso(topic.synthesized_at),
                "version": _version_brief(version) if version is not None else None,
                "claims": [
                    {"id": claim.id, "text": claim.text, "nature": claim.nature, "evidence_state": claim.evidence_state}
                    for claim in held
                ],
                "changes": changes.get(version.id, 0) if version is not None else 0,
                "cards": cards.get(topic.id, 0),
                "runs": runs.get(topic.id, 0),
            }
        )
    return out


def topic_dict(session: Session, topic: ResearchTopic) -> dict[str, Any]:
    """The brief with what only one topic's page says: where it came from and when it was archived."""
    return {
        **brief(session, topic),
        "lead_id": topic.lead_id,
        "legacy_question_id": topic.legacy_question_id,
        "archived_at": iso(topic.archived_at),
    }


def _card_dict(node: KbNode, added_by: str, points: dict[str, int], by_id: dict[str, KbNode]) -> dict[str, Any]:
    return {
        "id": node.id,
        "name": node.name,
        "card_kind": node.card_kind or None,
        "card_kind_label": nodes.CARD_KINDS.get(node.card_kind, ""),
        "path": nodes.path_of(by_id, node),
        "points": points.get(node.id, 0),
        "added_by": added_by,
    }


def _point_counts(session: Session, node_ids: list[str]) -> dict[str, int]:
    if not node_ids:
        return {}
    return dict(
        session.execute(
            select(KbPoint.node_id, func.count()).where(KbPoint.node_id.in_(node_ids)).group_by(KbPoint.node_id)
        ).all()
    )


def linked_cards(session: Session, topic_id: str) -> list[tuple[KbNode, str]]:
    """The cards linked to the topic that are on the tree now, each with who linked it, in the order they were
    linked. A linked card that was taken off the tree is left out until it is back; its link stays."""
    return list(
        session.execute(
            select(KbNode, topic_cards.c.added_by)
            .join(topic_cards, topic_cards.c.node_id == KbNode.id)
            .where(topic_cards.c.topic_id == topic_id, KbNode.status == "active")
            .order_by(topic_cards.c.created_at, KbNode.name)
        ).all()
    )


def cards(session: Session, topic_id: str) -> list[dict[str, Any]]:
    rows = linked_cards(session, topic_id)
    by_id = {node.id: node for node in session.execute(select(KbNode)).scalars()}
    points = _point_counts(session, [node.id for node, _ in rows])
    return [_card_dict(node, added_by, points, by_id) for node, added_by in rows]


def link_card(session: Session, topic: ResearchTopic, node_id: str | None) -> list[dict[str, Any]]:
    if not (node_id or "").strip():
        raise ValueError("请给出要关联的卡片")
    node = session.get(KbNode, node_id or "")
    if node is None:
        raise LookupError("卡片不存在")
    if node.kind != "card" or node.status != "active":
        raise ValueError("只能关联知识树上在用的卡片")
    linked = session.execute(
        select(1).where(topic_cards.c.topic_id == topic.id, topic_cards.c.node_id == node.id)
    ).first()
    if linked is None:
        session.execute(topic_cards.insert().values(topic_id=topic.id, node_id=node.id, added_by="reader"))
    session.flush()
    return cards(session, topic.id)


def unlink_card(session: Session, topic: ResearchTopic, node_id: str) -> list[dict[str, Any]]:
    gone = session.execute(
        topic_cards.delete().where(topic_cards.c.topic_id == topic.id, topic_cards.c.node_id == node_id)
    ).rowcount
    if not gone:
        raise LookupError("这张卡没有关联到这个课题")
    session.flush()
    return cards(session, topic.id)


def search_cards(session: Session, topic: ResearchTopic, q: str) -> list[dict[str, Any]]:
    """Cards on the tree whose name, English name or an alias contains ``q``, not minding case; the closest names
    first, at most ``CARD_RESULTS``. Each says whether it is linked to the topic already. An empty ``q`` answers
    nothing."""
    wanted = squash_ws(q).lower()
    if not wanted:
        return []
    found = []
    for node in session.execute(
        select(KbNode).where(KbNode.kind == "card", KbNode.status == "active").order_by(KbNode.name)
    ).scalars():
        lowered = [label.lower() for label in (node.name, node.name_en or "", *(node.aliases or []))]
        if any(wanted in label for label in lowered):
            # a name that starts with the words before one that has them in the middle, then the shorter
            found.append((not any(label.startswith(wanted) for label in lowered), len(node.name), node.name, node))
    found.sort(key=lambda row: row[:3])
    chosen = [row[3] for row in found[:CARD_RESULTS]]
    linked = set(
        session.execute(select(topic_cards.c.node_id).where(topic_cards.c.topic_id == topic.id)).scalars()
    )
    by_id = {node.id: node for node in session.execute(select(KbNode)).scalars()}
    points = _point_counts(session, [node.id for node in chosen])
    return [
        {
            "id": node.id,
            "name": node.name,
            "card_kind_label": nodes.CARD_KINDS.get(node.card_kind, ""),
            "path": nodes.path_of(by_id, node),
            "points": points.get(node.id, 0),
            "linked": node.id in linked,
        }
        for node in chosen
    ]


# -- what the reader writes ------------------------------------------------------------
def notes(session: Session, topic_id: str) -> list[TopicNote]:
    """The reader's own thoughts on a topic, in time order."""
    return list(
        session.execute(
            select(TopicNote).where(TopicNote.topic_id == topic_id).order_by(TopicNote.created_at, TopicNote.id)
        ).scalars()
    )


def note_dicts(thoughts: list[TopicNote]) -> list[dict[str, Any]]:
    return [{"id": note.id, "text": note.text, "created_at": iso(note.created_at)} for note in thoughts]


def add_note(session: Session, topic: ResearchTopic, text: str | None) -> list[TopicNote]:
    text = (text or "").strip()
    if not NOTE_RANGE[0] <= len(text) <= NOTE_RANGE[1]:
        raise ValueError(f"笔记需要 {NOTE_RANGE[0]} 到 {NOTE_RANGE[1]} 个字")
    session.add(TopicNote(topic_id=topic.id, text=text))
    session.flush()
    return notes(session, topic.id)


def delete_note(session: Session, topic: ResearchTopic, note_id: str) -> list[TopicNote]:
    note = session.execute(
        select(TopicNote).where(TopicNote.id == note_id, TopicNote.topic_id == topic.id)
    ).scalars().first()
    if note is None:
        raise LookupError("这条笔记不在这个课题里")
    session.delete(note)
    session.flush()
    return notes(session, topic.id)


def add_open(session: Session, topic: ResearchTopic, text: str | None) -> list[dict[str, Any]]:
    """A question the reader says is unresolved, appended to the current version's 未解. The machine collects
    these from runs; the reader can add and tick them (plan 5.4)."""
    version = current_version(session, topic.id)
    if version is None:
        raise ValueError("研究现状还没有写成，先深挖一期或写一份报告")
    text = squash_ws(text)
    if not 1 <= len(text) <= OPEN_MAX:
        raise ValueError(f"未解的问题需要 1 到 {OPEN_MAX} 个字")
    version.open = [*(version.open or []), {"id": new_id(), "text": text, "done": False, "added_by": "reader"}]
    session.flush()
    return version.open


def set_open(session: Session, topic: ResearchTopic, open_id: str, done: bool) -> list[dict[str, Any]]:
    version = current_version(session, topic.id)
    rows = [dict(row) for row in (version.open if version is not None else [])]
    if not any(row.get("id") == open_id for row in rows):
        raise LookupError("这条未解的问题不在当前版本里")
    for row in rows:
        if row.get("id") == open_id:
            row["done"] = bool(done)
    version.open = rows
    session.flush()
    return version.open


def set_reader_state(session: Session, claim_id: str, state: str, text: str | None = None) -> TopicClaim:
    """Record what the reader said of a claim. A correction is the reader's own wording and goes beside the
    machine's, which stays as it was written; nothing here deletes a claim."""
    claim = session.get(TopicClaim, claim_id)
    if claim is None:
        raise LookupError("这条结论不存在")
    state = squash_ws(state)
    if state not in READER_STATES:
        raise ValueError("对结论只能确认、仍然确认、修正或驳回")
    if state == "corrected":
        text = squash_ws(text)
        if not text:
            raise ValueError("修正需要写下你的说法")
        if len(text) > WHY_MAX:
            raise ValueError(f"修正最多 {WHY_MAX} 个字")
        claim.reader_text = text
    claim.reader_state = state
    claim.reader_at = utcnow()
    session.flush()
    return claim


# -- starting and changing a topic -------------------------------------------------------
def _question(session: Session, text: str | None, *, exclude: str | None = None) -> str:
    question = squash_ws(text)
    if not QUESTION_RANGE[0] <= len(question) <= QUESTION_RANGE[1]:
        raise ValueError(f"课题的问题需要 {QUESTION_RANGE[0]} 到 {QUESTION_RANGE[1]} 个字")
    followed = session.execute(
        select(ResearchTopic.id, ResearchTopic.question).where(ResearchTopic.status == "tracking")
    ).all()
    # a question that came from the old model may keep its whitespace, so the stored ones are squashed too
    if any(topic_id != exclude and squash_ws(stored) == question for topic_id, stored in followed):
        raise ValueError("已经有同样问题的课题在跟踪中")
    return question


def _why(text: str | None) -> str:
    why = (text or "").strip()
    if len(why) > WHY_MAX:
        raise ValueError(f"为什么跟进最多 {WHY_MAX} 个字")
    return why


def create_topic(
    session: Session, *, question: str | None, why: str = "", lead_id: str | None = None, run_id: str | None = None
) -> ResearchTopic:
    """A topic the reader starts. From a lead (跟一跟): the lead is accepted and points at the topic. From a
    finished report (存为课题): the run becomes the topic's. Else it was typed."""
    question = _question(session, question)
    origin, lead, run = "new", None, None
    if lead_id:
        lead = session.get(Lead, lead_id)
        if lead is None:
            raise LookupError("线索不存在")
        origin = "lead"
    elif run_id:
        run = session.get(Run, run_id)
        if run is None:
            raise LookupError("研究报告不存在")
        if run.type != "research" or run.status != "completed":
            raise ValueError("只有完成的研究报告可以存为课题")
        origin = "report"
    # a lead's reason says why follow it, when the reader did not
    topic = ResearchTopic(
        question=question,
        why=_why(lead.reason if lead is not None and not (why or "").strip() else why),
        origin=origin,
        lead_id=lead.id if lead is not None else None,
        status="tracking",
    )
    session.add(topic)
    session.flush()
    if lead is not None:
        lead.status, lead.target_type, lead.target_id = "accepted", "topic", topic.id
        lead.resolved_at = lead.resolved_at or utcnow()
    if run is not None:
        run.topic_id = topic.id
        topic.last_run_at = run.finished_at
    session.flush()
    return topic


def patch_topic(
    session: Session,
    topic: ResearchTopic,
    *,
    question: str | None = None,
    why: str | None = None,
    status: str | None = None,
) -> ResearchTopic:
    if status is not None and status not in STATUSES:
        raise ValueError("课题的状态只能是跟踪中或已归档")
    if question is not None and squash_ws(question) != topic.question:
        topic.question = _question(session, question, exclude=topic.id)
    if why is not None:
        topic.why = _why(why)
    if status is not None and status != topic.status:
        topic.status = status
        topic.archived_at = utcnow() if status == "archived" else None
    session.flush()
    return topic


def list_topics(session: Session, status: str = "tracking") -> dict[str, Any]:
    """The topics by status, newest ``updated_at`` first, with how many are tracked and how many archived."""
    if status not in (*STATUSES, "all"):
        raise ValueError("状态只能是 tracking、archived 或 all")
    stmt = select(ResearchTopic).order_by(ResearchTopic.updated_at.desc(), ResearchTopic.id.desc())
    if status != "all":
        stmt = stmt.where(ResearchTopic.status == status)
    counts = dict(
        session.execute(select(ResearchTopic.status, func.count()).group_by(ResearchTopic.status)).all()
    )
    return {
        "topics": briefs(session, list(session.execute(stmt).scalars())),
        "counts": {"tracking": counts.get("tracking", 0), "archived": counts.get("archived", 0)},
    }


def version_summaries(session: Session, topic_id: str) -> list[dict[str, Any]]:
    """Every version of a topic, newest first, with how each disposed of the statements of the version before."""
    versions = list(
        session.execute(
            select(TopicVersion).where(TopicVersion.topic_id == topic_id).order_by(TopicVersion.number.desc())
        ).scalars()
    )
    tallies = {
        (version_id, kind): count
        for version_id, kind, count in session.execute(
            select(TopicClaim.version_id, TopicClaim.disposition, func.count())
            .where(TopicClaim.version_id.in_([version.id for version in versions]))
            .group_by(TopicClaim.version_id, TopicClaim.disposition)
        ).all()
    }
    return [
        {
            "id": version.id,
            "number": version.number,
            "trigger": version.trigger,
            "created_at": iso(version.created_at),
            "total_tokens": version.total_tokens,
            "counts": {kind: tallies.get((version.id, kind), 0) for kind in DISPOSITIONS},
        }
        for version in versions
    ]


def runs_of(session: Session, topic_id: str) -> list[dict[str, Any]]:
    """Every run that belongs to the topic, newest first."""
    rows = session.execute(
        select(Run).where(Run.topic_id == topic_id).order_by(Run.created_at.desc(), Run.id.desc())
    ).scalars()
    return [run_brief(run) for run in rows]


def detail(session: Session, topic: ResearchTopic) -> dict[str, Any]:
    """One topic's page: its header, its 研究现状 as it stands and as it stood in every version before, the
    reader's thoughts, the cards linked to it and the runs made for it."""
    version = current_version(session, topic.id)
    thoughts = notes(session, topic.id)
    return {
        "topic": topic_dict(session, topic),
        "version": version_dict(session, version) if version is not None else None,
        "versions": version_summaries(session, topic.id),
        "notes": note_dicts(thoughts),
        "cards": cards(session, topic.id),
        "runs": runs_of(session, topic.id),
    }


# -- how the statements changed from one version to the next -----------------------------
def diff(session: Session, topic: ResearchTopic, from_number: int, to_number: int) -> dict[str, Any]:
    """What changed between two versions: the statements the second one added, revised and kept, and the ones
    of the first that it let go: those no statement of the second keeps, revises or retires by name.

    A revised statement names the one it replaces (``replaces_id``). A kept one names it too when the machine
    did; else it is recognised by its words, which a kept statement does not change."""
    before = version_by_number(session, topic.id, from_number)
    after = version_by_number(session, topic.id, to_number)
    old = claims_of(session, before.id)
    new = claims_of(session, after.id)
    by_text: dict[str, list[TopicClaim]] = {}
    for claim in old:
        if claim.disposition != "retired":
            by_text.setdefault(name_key(claim.text), []).append(claim)
    taken: set[str] = set()
    for claim in new:
        if claim.disposition in ("revised", "retired") and claim.replaces_id:
            taken.add(claim.replaces_id)
        elif claim.disposition == "kept":
            earlier = next((row for row in old if row.id == claim.replaces_id), None)
            if earlier is None:
                earlier = next((row for row in by_text.get(name_key(claim.text), []) if row.id not in taken), None)
            if earlier is not None:
                taken.add(earlier.id)
    before_rows = {row["id"]: row for row in claim_dicts(session, old)}
    after_rows = {row["id"]: row for row in claim_dicts(session, new)}
    by_id = {claim.id: claim for claim in old}

    def revised_out(claim: TopicClaim) -> dict[str, Any]:
        # what it replaced, in the words it was said in
        earlier = by_id.get(claim.replaces_id or "")
        return {**after_rows[claim.id], "replaces_text": earlier.text if earlier is not None else ""}

    retired = [claim for claim in old if claim.disposition != "retired" and claim.id not in taken]
    return {
        "from": from_number,
        "to": to_number,
        "new": [after_rows[claim.id] for claim in new if claim.disposition == "new"],
        "revised": [revised_out(claim) for claim in new if claim.disposition == "revised"],
        "retired": [before_rows[claim.id] for claim in retired],
        "kept": [after_rows[claim.id] for claim in new if claim.disposition == "kept"],
        "summary": after.summary,
    }

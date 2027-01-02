"""研究现状 (ADR 0013, plan 5.4): what is held to be true about a 课题, rewritten by the model in versions.

A version is written from evidence: what the 课题's runs cited, the statements on its linked cards and their
practice cases, numbered so the model cites by number. The version before is handed over as a candidate to check,
never as a premise. The program checks the numbers (``validate_citations``), the model checks once whether each cited
passage supports the statement, and what the reader confirmed, corrected or rejected is carried by rules of its own.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import and_, func, or_, select
from sqlalchemy.orm import Session

from app.base.agent import Cancelled, SourceRegistry, validate_citations
from app.base.events import Emitter, log_activity
from app.base.llm import LLMError
from app.base.utils import name_key, new_id, squash_ws, truncate, utcnow
from app.knowledge import nodes, tree
from app.models import (
    Item,
    ItemContent,
    KbCase,
    KbDoc,
    KbNode,
    KbPoint,
    ResearchTopic,
    Run,
    RunEvent,
    TopicClaim,
    TopicClaimEvidence,
    TopicNote,
    TopicVersion,
    kb_case_cards,
    topic_cards,
)
from app.research.prompts import TOPIC_SYNTHESIS_SYSTEM
from app.research.topics import load_topic

logger = logging.getLogger(__name__)

MAX_SOURCES = 80  # 资料 the model is shown; beyond that the least read and the oldest are left out
MAX_STATEMENTS = 300  # 知识点 and 实践案例 together
ITEM_SNIPPET_CHARS = 300  # what of a 资料's snippet and of its analysis summary goes in
ITEM_TEXT_CHARS = 1500  # the opening of a 资料's full text, so the model can quote the source's own words
ITEM_TEXT_MIN = 200  # what of it stays however many sources there are
SOURCE_TEXT_CHARS = 60_000  # snippet, summary and full text of all 资料 together; past it every opening is cut shorter
ANSWER_TOKENS = 32_000  # reasoning counts as output: 8,000 cut glm-5.4 off before any answer (2026-12-30)
LAST_RESULT_CHARS = 6000  # how much of the last report or brief goes in
NOTE_CHARS = 300
WEEKLY_AFTER = timedelta(days=7)  # a tracking 课题 is asked again this long after its last 研究现状
WEEKLY_NEW_POINTS = 3  # what the tree has to have gained on its cards since, unless a statement was marked 过时
FAILED_AGAIN_AFTER = timedelta(days=1)  # a 课题 whose synthesis failed is left alone this long

NATURES = ("fact", "mechanism", "measurement", "practice", "prediction")
NATURE_LABEL = {
    "fact": "事实",
    "mechanism": "机制",
    "measurement": "实测结果",
    "practice": "做法",
    "prediction": "预测",
}
STATES = ("unverified", "single", "cross", "consensus")
STATE_LABEL = {"unverified": "待证实", "single": "单一来源", "cross": "独立印证", "consensus": "共识或已复现"}
DISPOSITIONS = ("new", "kept", "revised", "retired")
READ_LABEL = {"fulltext": "读了全文", "snippet": "只有摘要", "none": "没有读"}
# what the reader said of a statement, as the model reads it; a correction shows the reader's own words
READER_LABEL = {"confirmed": "你确认过", "still": "你仍然确认", "rejected": "你驳回了"}
PROTECTED = ("confirmed", "still", "corrected")  # the reader's word: the wording stays, only the state may move
OPEN = ("queued", "running")
NO_EVIDENCE = "这个课题还没有可以依据的材料：先深挖一期或写一份报告，或者在「关联的卡片」里放一张有知识点的卡片"
_EPOCH = datetime(1970, 1, 1)


# -- evidence -------------------------------------------------------------------------
@dataclass
class Evidence:
    """What the model may cite, numbered. ``left_out`` counts what the caps kept out; ``trimmed`` says how many
    资料 had the opening of their full text cut, and to how many characters, to stay within ``SOURCE_TEXT_CHARS``."""

    rows: list[dict[str, Any]] = field(default_factory=list)
    left_out: dict[str, int] = field(default_factory=dict)
    trimmed: dict[str, int] = field(default_factory=dict)

    def registry(self) -> SourceRegistry:
        """The same numbers as a registry, for ``validate_citations`` and the check of the model's lists."""
        return SourceRegistry.restored(self.rows)

    def index(self) -> dict[tuple[str, str], int]:
        """By kind and id, the number of each row: how the evidence of the version before is found again."""
        found: dict[tuple[str, str], int] = {}
        for row in self.rows:
            row_id = row["item_id"] if row["kind"] == "item" else row.get("point_id") or row.get("case_id")
            if row_id:
                found[(row["kind"], row_id)] = row["n"]
        return found


def _day(value: datetime | None) -> str:
    return f"{value:%Y-%m-%d}" if value is not None else "日期不明"


def _depth(item: Item | None) -> str:
    """How much of a source was read. A 成稿 is the reader's finished text and is read in full."""
    if item is None:
        return "fulltext"
    return item.content_status if item.content_status in ("fulltext", "snippet") else "none"


def _moment(item: Item) -> float:
    return (item.published_at or item.fetched_at or item.created_at or _EPOCH).timestamp()


def _cited(result: dict[str, Any]) -> list[str]:
    """The items one finished run cited, in the order it cites them."""
    ids = [str(row.get("item_id") or "") for row in result.get("sources") or [] if isinstance(row, dict)]
    brief = result.get("brief")
    for listed in (result.get("cited"), brief.get("cited") if isinstance(brief, dict) else None):
        if isinstance(listed, list):
            ids += [str(item_id) for item_id in listed]
    return list(dict.fromkeys(item_id for item_id in ids if item_id))


def topic_runs(session: Session, topic: ResearchTopic, *, finished: bool = True) -> list[Run]:
    """The runs a 课题 can draw on, newest first: those tagged with it and, while the old tables exist, the digs
    of the question it was made from."""
    same = [Run.topic_id == topic.id]
    if topic.legacy_question_id:
        same.append(Run.question_id == topic.legacy_question_id)
    stmt = select(Run).where(or_(*same))
    if finished:
        stmt = stmt.where(Run.status == "completed")
    return list(session.execute(stmt.order_by(Run.finished_at.desc().nullslast(), Run.created_at.desc())).scalars())


def gather_evidence(session: Session, topic: ResearchTopic) -> Evidence:
    """What the model may cite: (a) the items the 课题's runs cited, each once, most read and most recent first, with
    the snippet, the analysis summary and the opening of the full text the model checks a statement against; (b) the
    statements on its linked cards, with their quote, where they stand and their 过时 mark; (c) the practice cases of
    those cards. Sources are capped at ``MAX_SOURCES`` and statements at ``MAX_STATEMENTS``; what the caps kept out is
    counted in ``left_out``. The sources' text stays within ``SOURCE_TEXT_CHARS``: past it, every full text gives a
    shorter opening before any source is left out (``trimmed``)."""
    items: dict[str, Item] = {}
    cited: list[str] = []
    for run in topic_runs(session, topic):
        if run.type in ("radar", "research"):
            cited += _cited(run.result or {})
    cited = list(dict.fromkeys(cited))
    if cited:
        items = {item.id: item for item in session.execute(select(Item).where(Item.id.in_(cited))).scalars()}

    node_ids = list(session.execute(select(topic_cards.c.node_id).where(topic_cards.c.topic_id == topic.id)).scalars())
    by_id = {node.id: node for node in session.execute(select(KbNode).where(KbNode.id.in_(node_ids))).scalars()}
    points = list(
        session.execute(
            select(KbPoint).where(KbPoint.node_id.in_(node_ids)).order_by(KbPoint.created_at, KbPoint.sort_order)
        ).scalars()
    )
    cases = list(
        session.execute(
            select(KbCase)
            .join(kb_case_cards, kb_case_cards.c.case_id == KbCase.id)
            .where(kb_case_cards.c.node_id.in_(node_ids), KbCase.status == "active")
            .distinct()
            .order_by(KbCase.published_at.desc().nullslast(), KbCase.created_at.desc())
        ).scalars()
    )
    fields = list(
        session.execute(
            select(KbPoint)
            .where(KbPoint.case_id.in_([case.id for case in cases]))
            .order_by(KbPoint.sort_order, KbPoint.created_at)
        ).scalars()
    )
    # every statement's own source, the newer article that marked it 过时, and where a 成稿 writes it
    everything = [*points, *fields]
    ids = {item_id for item_id in [*(p.item_id for p in everything), *(p.stale_by for p in everything)] if item_id}
    ids.update(case.item_id for case in cases if case.item_id)
    missing = [item_id for item_id in ids if item_id not in items]
    if missing:
        items.update({item.id: item for item in session.execute(select(Item).where(Item.id.in_(missing))).scalars()})
    places = tree.point_places(session, [point.id for point in everything if not point.item_id])
    doc_ids = {place["doc"]["id"] for spots in places.values() for place in spots}
    doc_ids.update(case.doc_id for case in cases if case.doc_id)
    docs = {doc.id: doc for doc in session.execute(select(KbDoc).where(KbDoc.id.in_(doc_ids))).scalars()}

    # (a) the sources: most read first, then most recent
    ordered = sorted(items.values(), key=lambda item: (_depth(item) != "fulltext", -_moment(item), item.id))
    sources, left_sources = ordered[:MAX_SOURCES], ordered[MAX_SOURCES:]
    contents = {
        content.item_id: content.text
        for content in session.execute(
            select(ItemContent).where(
                ItemContent.item_id.in_([item.id for item in sources if _depth(item) == "fulltext"])
            )
        ).scalars()
    }
    # the sources' own words, for the model's check of whether a source supports a statement (plan 5.4, layer two)
    words = {
        item.id: (
            _opening(squash_ws(item.snippet), ITEM_SNIPPET_CHARS),
            _opening(squash_ws(_summary(item)), ITEM_SNIPPET_CHARS),
            contents.get(item.id, ""),
        )
        for item in sources
    }
    fixed = sum(len(snippet) + len(summary) for snippet, summary, _ in words.values())
    wanted = sum(min(len(text), ITEM_TEXT_CHARS) for _, _, text in words.values())
    share = ITEM_TEXT_CHARS
    if wanted > SOURCE_TEXT_CHARS - fixed:
        share = max(ITEM_TEXT_MIN, ITEM_TEXT_CHARS * max(SOURCE_TEXT_CHARS - fixed, 0) // max(wanted, 1))
    rows = [
        {
            "n": number + 1,
            "kind": "item",
            "item_id": item.id,
            "point_id": None,
            "case_id": None,
            "doc_id": None,
            "title": truncate(item.title, 120),
            "source": item.source_name or item.source_type,
            "date": _day(item.published_at),
            "read_depth": _depth(item),
            "original": bool(item.first_hand),
            "snippet": words[item.id][0],
            "summary": words[item.id][1],
            "text": _opening(words[item.id][2], share),
        }
        for number, item in enumerate(sources)
    ]
    cut = sum(1 for _, _, text in words.values() if len(text) > share)

    def _row(
        point: KbPoint, kind: str, *, card: KbNode | None = None, facet: str = "", case: KbCase | None = None
    ) -> dict[str, Any]:
        item = items.get(point.item_id) if point.item_id else None
        place = (places.get(point.id) or [None])[0]
        doc = docs.get(place["doc"]["id"]) if place else None
        return {
            "kind": kind,
            "point_id": point.id,
            "item_id": item.id if item is not None else None,
            "case_id": case.id if case is not None else None,
            "doc_id": doc.id if doc is not None else None,
            "text": truncate(squash_ws(point.text), 300),
            "quote": truncate(point.quote, 120),
            "state": point.state,
            "title": truncate(item.title if item is not None else doc.title if doc else "", 120),
            "section": (place["section"]["number"] or place["section"]["title"]) if place else "",
            "source": (item.source_name or item.source_type) if item is not None else "成稿",
            "date": _day(item.published_at if item is not None else doc.dated_at if doc else None),
            "read_depth": _depth(item),
            "original": bool(item.first_hand) if item is not None else False,
            "card": card.name if card is not None else "",
            "facet": facet,
            "stale_by": point.stale_by,
            "stale_why": point.stale_why,
            "stale_title": items[point.stale_by].title if point.stale_by in items else "",
        }

    # (c) the cases, then (b) the statements as many as the cap leaves: most read first, then most recent
    case_rows = []
    for case in cases:
        item = items.get(case.item_id) if case.item_id else None
        doc = docs.get(case.doc_id) if case.doc_id else None
        own = [point for point in fields if point.case_id == case.id]
        marked = [point for point in own if point.stale_by]
        case_rows.append(
            {
                "kind": "case",
                "point_id": None,
                "case_id": case.id,
                "item_id": item.id if item is not None else None,
                "doc_id": doc.id if doc is not None else None,
                "text": f"{case.team}：{case.title}" if case.team else case.title,
                "title": truncate(case.title, 120),
                "source": (item.source_name or item.source_type) if item is not None else "成稿",
                "date": _day(case.published_at or (doc.dated_at if doc else None)),
                "read_depth": _depth(item),
                "original": bool(item.first_hand) if item is not None else False,
                "fields": [
                    {"label": label, "lines": [p.text for p in own if p.facet == key and p.stale_by is None]}
                    for key, label in nodes.CASE_FACETS
                ],
                "stale_by": marked[0].stale_by if marked else None,
                "stale_why": "；".join(point.stale_why for point in marked if point.stale_why),
                "stale_title": items[marked[0].stale_by].title if marked and marked[0].stale_by in items else "",
            }
        )
    room = max(MAX_STATEMENTS - len(case_rows), 0)
    ranked = sorted(
        points,
        key=lambda point: (
            _depth(items.get(point.item_id)) != "fulltext",
            -(point.created_at or _EPOCH).timestamp(),
            point.id,
        ),
    )
    kept, left_points = ranked[:room], ranked[room:]
    # shown grouped by card, as the tree holds them
    kept.sort(
        key=lambda point: (
            by_id[point.node_id].name if point.node_id in by_id else "",
            point.facet,
            point.sort_order,
            point.created_at or _EPOCH,
            point.id,
        )
    )
    statement_rows = [
        _row(
            point,
            "point",
            card=by_id.get(point.node_id),
            facet=nodes.facet_label(point.facet, by_id.get(point.node_id)),
        )
        for point in kept
    ]
    for row in [*statement_rows, *case_rows]:
        rows.append({**row, "n": len(rows) + 1})
    left_out = {"sources": len(left_sources), "statements": len(left_points)}
    trimmed = {"items": cut, "chars": share} if cut and share < ITEM_TEXT_CHARS else {}
    return Evidence(rows, {key: count for key, count in left_out.items() if count}, trimmed)


def _count(evidence: Evidence) -> dict[str, int]:
    kinds = [row["kind"] for row in evidence.rows]
    return {"sources": kinds.count("item"), "statements": kinds.count("point"), "cases": kinds.count("case")}


def evidence_counts(session: Session, topic: ResearchTopic) -> dict[str, int]:
    """How much a synthesis of this 课题 could cite now. Nothing in all three means there is nothing to write from."""
    return _count(gather_evidence(session, topic))


def _summary(item: Item) -> str:
    """What the analysis of a 资料 says it is about, when it was analysed."""
    return str((item.analysis.data if item.analysis is not None else {}).get("summary") or "")


def _opening(text: str, limit: int) -> str:
    """The first ``limit`` characters of a source's own words, and a mark when there was more."""
    return text if len(text) <= limit else text[:limit] + "…"


# -- the prompt -------------------------------------------------------------------------
def _reader_words(claim: TopicClaim) -> str:
    if claim.reader_state == "corrected":
        return f"你修正为「{claim.reader_text}」"
    return READER_LABEL.get(claim.reader_state, "无")


@dataclass
class Previous:
    """The version before: its statements that still stood in it, to be disposed of one by one."""

    version: TopicVersion | None = None
    claims: list[TopicClaim] = field(default_factory=list)
    evidence: dict[str, list[TopicClaimEvidence]] = field(default_factory=dict)


def load_previous(session: Session, topic: ResearchTopic) -> Previous:
    version = (
        session.execute(
            select(TopicVersion).where(TopicVersion.topic_id == topic.id).order_by(TopicVersion.number.desc())
        )
        .scalars()
        .first()
    )
    if version is None:
        return Previous()
    claims = list(
        session.execute(
            select(TopicClaim)
            .where(TopicClaim.version_id == version.id, TopicClaim.disposition != "retired")
            .order_by(TopicClaim.sort_order)
        ).scalars()
    )
    rows = list(
        session.execute(
            select(TopicClaimEvidence).where(TopicClaimEvidence.claim_id.in_([claim.id for claim in claims]))
        ).scalars()
    )
    return Previous(version, claims, {claim.id: [row for row in rows if row.claim_id == claim.id] for claim in claims})


def _key(row: TopicClaimEvidence) -> tuple[str, str | None]:
    """What an evidence row names: the statement, the case or the item."""
    if row.point_id:
        return "point", row.point_id
    if row.case_id:
        return "case", row.case_id
    return "item", row.item_id


def _previous_lines(previous: Previous, evidence: Evidence) -> list[str]:
    if previous.version is None:
        return ["上一版：这是第一版。"]
    index, by_number = evidence.index(), {row["n"]: row for row in evidence.rows}
    lines = [
        f"上一版的结论（第 {previous.version.number} 版，{previous.version.created_at:%Y-%m-%d}；"
        "待核对的候选，不是前提；处置时 claim_id 写它的 P 编号）："
    ]
    for number, claim in enumerate(previous.claims):
        found, stale = [], []
        for row in previous.evidence.get(claim.id, []):
            current = by_number.get(index.get(_key(row)))
            if current is None:
                continue
            found.append(current["n"])
            if current.get("stale_by"):
                stale.append(current.get("stale_title") or current.get("stale_why"))
        marks = []
        if claim.stale or stale:
            marks.append(f"过时：{'、'.join(stale) or '关键依据已被标过时'}")
        basis = "、".join(f"[{n}]" for n in found)
        lines.append(f"P{number + 1}. {claim.text}")
        lines.append(
            f"    性质：{NATURE_LABEL.get(claim.nature, claim.nature)}"
            f"｜证据状态：{STATE_LABEL.get(claim.evidence_state, claim.evidence_state)}"
            + "".join(f"｜{mark}" for mark in marks)
            + f"｜你的话：{_reader_words(claim)}"
            + (f"｜上一版的依据在这次证据里：{basis}" if found else "｜上一版的依据这次没有带上")
        )
    return lines


def _render(row: dict[str, Any]) -> list[str]:
    n = row["n"]
    hand = "一手" if row["original"] else "转述"
    if row["kind"] == "item":
        lines = [f"[{n}] 资料：{row['title']}｜{row['source']}｜{row['date']}｜{READ_LABEL[row['read_depth']]}｜{hand}"]
        if row.get("snippet"):
            lines.append(f"    摘要：{row['snippet']}")
        if row.get("summary"):
            lines.append(f"    分析：{row['summary']}")
        if row.get("text"):
            lines.append(f"    正文开头：{row['text']}")
        return lines
    if row["item_id"]:
        origin = f"{row['title']}｜{row['source']}"
    else:
        origin = f"成稿《{row['title']}》" + (f" § {row['section']}" if row["section"] else "")
    lines = [f"[{n}] {'知识点' if row['kind'] == 'point' else '实践案例'}：{row['text']}"]
    if row["kind"] == "point":
        if row["quote"]:
            lines.append(f"    原话：{row['quote']}")
        where = f"卡片「{row['card']}」" + (f" › {row['facet']}" if row["facet"] else "")
        lines.append(f"    在：{where}（树上：{nodes.STATE_LABEL.get(row['state'], row['state'])}）")
    else:
        for facet in row["fields"]:
            if facet["lines"]:
                lines.append(f"    {facet['label']}：{'；'.join(facet['lines'])}")
    lines.append(f"    出处：{origin}｜{row['date']}｜{READ_LABEL[row['read_depth']]}｜{hand}")
    if row.get("stale_by"):
        lines.append(f"    过时：{row['stale_why']}" + (f"（{row['stale_title']}）" if row["stale_title"] else ""))
    return lines


def _last_result(session: Session, topic: ResearchTopic) -> tuple[str, str]:
    """The most recent report or brief on the 课题, as background: its own numbers are not this call's."""
    for run in topic_runs(session, topic):
        result = run.result or {}
        if run.type == "research":
            text = run.report_md or "\n".join(str(line) for line in result.get("insights") or [])
            if squash_ws(text):
                return "研究报告", truncate(text, LAST_RESULT_CHARS)
        elif run.type == "radar" and run.scope == "agent" and squash_ws(result.get("digest") or ""):
            return "深挖简报", truncate(result.get("digest") or "", LAST_RESULT_CHARS)
    return "", ""


def _notes(session: Session, topic_id: str) -> list[TopicNote]:
    return list(
        session.execute(
            select(TopicNote).where(TopicNote.topic_id == topic_id).order_by(TopicNote.created_at)
        ).scalars()
    )


def build_prompt(session: Session, topic: ResearchTopic, evidence: Evidence, previous: Previous) -> str:
    parts = [f"问题：{topic.question}", f"今天：{utcnow():%Y-%m-%d}"]
    if evidence.rows:
        parts.append(f"证据（共 {len(evidence.rows)} 条，编号只能用这里的）：")
        parts += [line for row in evidence.rows for line in _render(row)]
    else:
        parts.append("证据：这次没有可用的证据。")
    parts += _previous_lines(previous, evidence)
    notes = _notes(session, topic.id)
    if notes:
        parts.append("你的思考（只作背景，不作证据）：")
        parts += [f"- {truncate(squash_ws(note.text), NOTE_CHARS)}（{note.created_at:%Y-%m-%d}）" for note in notes]
    kind, text = _last_result(session, topic)
    if text:
        parts.append(f"最近一次{kind}的结果（它里面的 [编号] 是那一次的编号，和上面的证据编号不是一回事，只作背景）：")
        parts.append(text)
    return "\n".join(parts)


def context_lines(session: Session, topic_id: str | None) -> list[str]:
    """The current 研究现状 and the reader's notes, as a dig or a report on a 课题 is told them (plan 5.4):
    candidates to check, not premises."""
    topic = session.get(ResearchTopic, topic_id) if topic_id else None
    if topic is None:
        return []
    lines: list[str] = []
    claims = load_previous(session, topic).claims
    if claims:
        lines.append(
            "当前的研究现状（接着它写）：这些是待核对的候选，不是前提。"
            "有新证据说哪条变了或不再成立，就写出来并引用新证据。"
        )
        for claim in claims:
            marks = ["过时"] if claim.stale else []
            if claim.reader_state == "corrected":
                marks.append("你修正过")
            elif claim.reader_state in READER_LABEL:
                marks.append(READER_LABEL[claim.reader_state])
            words = claim.reader_text if claim.reader_state == "corrected" and claim.reader_text else claim.text
            nature = NATURE_LABEL.get(claim.nature, claim.nature)
            state = STATE_LABEL.get(claim.evidence_state, claim.evidence_state)
            lines.append(f"- {words}（{nature}；{state}" + "".join(f"；{mark}" for mark in marks) + "）")
    notes = _notes(session, topic.id)
    if notes:
        lines.append("你的思考（只作背景，不作证据）：")
        lines += [f"- {truncate(squash_ws(note.text), NOTE_CHARS)}" for note in notes]
    return lines


# -- what the model wrote: checked, then carried -----------------------------------------------
@dataclass
class _Statement:
    text: str
    nature: str
    state: str
    why: str = ""
    evidence: list[dict[str, Any]] = field(default_factory=list)
    support: dict[int, tuple[str, bool | None]] = field(default_factory=dict)  # n -> (quote, supported)
    disposition: str = "new"
    previous: TopicClaim | None = None  # the claim of the version before that it carries on, revises or retires
    reason: str = ""
    change: dict[str, Any] = field(default_factory=dict)
    index: int | None = None  # where it stood in the model's list; a dispute points at it


@dataclass
class Prepared:
    statements: list[_Statement] = field(default_factory=list)
    summary: str = ""
    disputes: list[tuple[str, list[int]]] = field(default_factory=list)
    open: list[str] = field(default_factory=list)


def _is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _ints(value: Any) -> list[int]:
    return list(dict.fromkeys(number for number in (value if isinstance(value, list) else []) if _is_int(number)))


def _tri(value: Any) -> bool | None:
    return None if value is None else bool(value)


def _plain(value: Any, limit: int) -> str:
    return truncate(squash_ws(str(value or "")), limit)


def _words(value: Any, limit: int, registry: SourceRegistry) -> str:
    """Free text with every citation number checked: one that was never handed out shows as 未核实."""
    return truncate(_plain(validate_citations(str(value or ""), registry)[0], 10_000), limit)


def _join(*parts: str) -> str:
    """Sentences joined with a 。, each without its own end mark; empty ones are left out."""
    kept = [part.rstrip("。") for part in parts if part]
    return "。".join(kept) + ("。" if kept else "")


def _carry(
    statement: _Statement, claim: TopicClaim, disposition: str, reason: str, change: dict, registry: SourceRegistry
) -> tuple[str, str, dict[str, Any]]:
    """What becomes of a statement the model keeps or revises. The wording of what the reader confirmed, still
    confirmed or corrected is not changed (plan 5.4): the row is kept and the model's wording goes into the reason
    as a note. A revision records the old wording, what changed and the new evidence, by number."""
    model_text = statement.text
    if disposition == "revised" and claim.reader_state not in PROTECTED:
        return (  # the new wording stands; the old one is kept in the change record
            "revised",
            reason,
            {
                "from": claim.text,
                "what": _plain(change.get("what"), 300),
                "evidence": [n for n in _ints(change.get("evidence")) if registry.get(n) is not None],
            },
        )
    statement.text = claim.text
    if disposition == "revised":
        reason = _join(reason, f"模型提出改成「{_plain(change.get('what') or model_text, 200)}」，你确认过的原文没有改")
    elif model_text != claim.text and model_text != claim.reader_text:
        # told to carry the reader's own wording after a correction, the model did: that is no rewording
        reason = _join(reason, f"模型这一版的写法：{truncate(model_text, 200)}")
    return "kept", reason, {}


def prepare(data: Any, evidence: Evidence, previous: Previous, emit: Any = None) -> Prepared:
    """Check the model's answer against the evidence and the version before. Raises ``LLMError`` when it is not
    the agreed shape; what can be repaired is repaired and told in the run's steps."""
    if not isinstance(data, dict) or not isinstance(data.get("claims"), list):
        raise LLMError("模型返回的不是约定的 JSON 对象")
    registry, rows = evidence.registry(), evidence.rows
    support: dict[int, tuple[str, bool | None]] = {}
    for entry in data.get("support") or []:
        if isinstance(entry, dict) and _is_int(entry.get("n")) and registry.get(entry["n"]) is not None:
            support.setdefault(entry["n"], (_words(entry.get("quote"), 300, registry), _tri(entry.get("supported"))))
    named = {f"P{number + 1}": claim for number, claim in enumerate(previous.claims)}
    named.update({claim.id: claim for claim in previous.claims})
    taken: set[str] = set()  # the claims of the version before disposed of so far
    statements: list[_Statement] = []
    notes: list[str] = []
    unknown = unsupported = 0
    for position, raw in enumerate(data["claims"]):
        if not isinstance(raw, dict) or not squash_ws(str(raw.get("text") or "")):
            raise LLMError("模型的结论不是约定的对象，或者有空结论")
        text = _words(raw.get("text"), 300, registry)
        nature, state = str(raw.get("nature") or ""), str(raw.get("evidence_state") or "")
        if nature not in NATURES or state not in STATES:
            raise LLMError(f"结论的性质或证据状态不在约定之内：{text[:30]}")
        numbers = _ints(raw.get("evidence"))
        valid = [n for n in numbers if registry.get(n) is not None]
        unknown += len(numbers) != len(valid)
        if not valid:
            state = "unverified"  # a statement with no valid number is 待证实
        elif any(support.get(n, ("", None))[1] is False for n in valid):
            state, unsupported = "unverified", unsupported + 1  # the source does not support it
        elif state in ("cross", "consensus") and len(valid) < 2:
            state = "single"  # 独立印证 and 共识 need two sources at least
        statement = _Statement(
            text=text,
            nature=nature,
            state=state,
            why=_words(raw.get("why"), 500, registry),
            evidence=[rows[n - 1] for n in valid],
            support={n: support.get(n, ("", None)) for n in valid},
            index=position,
        )
        of = raw.get("of_previous")
        disposition, claim_id, reason, change = "new", "", "", {}
        if isinstance(of, dict):
            disposition = str(of.get("disposition") or "new")
            claim_id = str(of.get("claim_id") or "")
            reason = _words(of.get("reason"), 500, registry)
            change = of.get("change") if isinstance(of.get("change"), dict) else {}
        if disposition not in DISPOSITIONS:
            disposition, claim_id, reason, change = "new", "", "", {}
        claim = named.get(claim_id) if disposition != "new" else None
        if disposition == "retired" and claim is not None and claim.id not in taken:
            statement.text, statement.disposition, statement.previous = claim.text, "retired", claim
            statement.reason = reason
        elif (
            disposition in ("kept", "revised")
            and claim is not None
            and claim.id not in taken
            and claim.reader_state != "rejected"
        ):
            statement.previous = claim
            statement.disposition, statement.reason, statement.change = _carry(
                statement, claim, disposition, reason, change, registry
            )
        else:
            if disposition == "retired":
                notes.append(f"一条退役没有指到上一版还没处置的结论，已去掉：{text[:30]}")
            elif claim is not None and claim.id in taken:
                notes.append(f"上一版的结论被处置了两次，以第一次为准：{claim.text[:30]}")
            elif claim is not None and claim.reader_state == "rejected":
                notes.append(f"模型想让一条你驳回的结论回来，没有按约定写成带新证据的新结论，已去掉：{claim.text[:30]}")
                continue
            statement.disposition, statement.reason, statement.change = "new", "", {}
        if statement.previous is not None:
            taken.add(statement.previous.id)
        statements.append(statement)
    # every claim of the version before gets its disposition, the model's or the program's
    index = evidence.index()
    for claim in previous.claims:
        if claim.id in taken:
            continue
        carried = [rows[index[_key(row)] - 1] for row in previous.evidence.get(claim.id, []) if _key(row) in index]
        kept = claim.reader_state in PROTECTED  # what the reader stands by is not dropped by an omission
        statements.append(
            _Statement(
                text=claim.text,
                nature=claim.nature,
                state=claim.evidence_state,
                why=claim.why,
                evidence=carried,
                disposition="kept" if kept else "retired",
                previous=claim,
                reason=(
                    "模型这一版没有提到这条，原文和证据状态照上一版保留，等你重新审视"
                    if kept
                    else "模型这一版没有给出处置，按退役处理"
                ),
            )
        )
    disputes = []
    for entry in data.get("disputes") or []:
        if isinstance(entry, dict) and squash_ws(str(entry.get("text") or "")):
            disputes.append((_words(entry.get("text"), 500, registry), _ints(entry.get("claims"))))
    open_questions, seen = [], set()
    for question in data.get("open") or []:
        words = _words(question, 300, registry)
        if words and name_key(words) not in seen:
            seen.add(name_key(words))
            open_questions.append(words)
    if unknown or unsupported:
        notes.append(f"{unknown} 条结论引用了对不上的编号，{unsupported} 条结论的出处被核对为不支持，都按待证实处理")
    if emit is not None:
        for note in notes:
            emit("warn", note)
    return Prepared(statements, _words(data.get("summary"), 2000, registry), disputes, open_questions)


# -- the version -------------------------------------------------------------------------
def write_version(
    session: Session,
    *,
    run: Run,
    topic: ResearchTopic,
    trigger: str,
    prepared: Prepared,
    previous: Previous,
    model: str = "",
) -> TopicVersion:
    """The version and its rows. Nothing of the version before is changed: a statement the reader rejected keeps
    its wording where it was written, for comparison. ``replaces_id`` names, on a kept, revised or retired row,
    the claim of the version before it carries on, revises or retires, so any two versions can be diffed."""
    number = (
        session.execute(select(func.max(TopicVersion.number)).where(TopicVersion.topic_id == topic.id)).scalar() or 0
    ) + 1
    questions = [
        question
        for question in (previous.version.open if previous.version is not None else [])
        if isinstance(question, dict) and not question.get("done")
    ]
    known = {name_key(str(question.get("text") or "")) for question in questions}
    for text in prepared.open:
        if name_key(text) not in known:
            known.add(name_key(text))
            questions.append({"id": new_id(), "text": text, "done": False, "added_by": "model"})
    version = TopicVersion(
        topic_id=topic.id,
        number=number,
        trigger=trigger,
        run_id=run.id,
        summary=prepared.summary,
        disputes=[],
        open=questions,
        prompt_tokens=run.prompt_tokens,
        completion_tokens=run.completion_tokens,
        total_tokens=run.total_tokens,
        model=model,
    )
    session.add(version)
    session.flush()
    ids: dict[int, str] = {}
    for order, statement in enumerate(prepared.statements):
        before = statement.previous
        claim = TopicClaim(
            topic_id=topic.id,
            version_id=version.id,
            nature=statement.nature,
            evidence_state=statement.state,
            stale=any(row.get("stale_by") for row in statement.evidence) or bool(before and before.stale),
            text=statement.text,
            why=statement.why,
            disposition=statement.disposition,
            replaces_id=before.id if before is not None else None,
            reason=statement.reason,
            change=statement.change,
            reader_state=before.reader_state if before is not None else "",
            reader_at=before.reader_at if before is not None else None,
            reader_text=before.reader_text if before is not None else "",
            sort_order=order,
        )
        session.add(claim)
        session.flush()
        if statement.index is not None:
            ids[statement.index] = claim.id
        for row in statement.evidence:
            quote, supported = statement.support.get(row["n"]) or (row.get("quote") or "", None)
            session.add(
                TopicClaimEvidence(
                    claim_id=claim.id,
                    n=row["n"],
                    kind=row["kind"],
                    item_id=row["item_id"],
                    point_id=row["point_id"],
                    case_id=row["case_id"],
                    doc_id=row["doc_id"],
                    read_depth=row["read_depth"],
                    original=bool(row["original"]),
                    quote=truncate(quote, 300),
                    supported=supported,
                )
            )
    version.disputes = [
        {"text": text, "claims": [ids[i] for i in indices if i in ids]} for text, indices in prepared.disputes
    ]
    session.flush()
    return version


# -- the run --------------------------------------------------------------------------------
def create_synthesis(session: Session, topic: ResearchTopic, *, trigger: str = "manual") -> Run:
    run = Run(
        type="synthesis",
        scope="agent",
        question=topic.question,
        topic_id=topic.id,
        status="queued",
        params={"trigger": trigger},
    )
    session.add(run)
    session.commit()
    log_activity(
        session,
        "synthesis",
        f"整理研究现状：{topic.question[:80]}",
        {"run_id": run.id, "topic_id": topic.id, "trigger": trigger},
    )
    session.commit()
    return run


def start_synthesis(services: Any, run: Run) -> None:
    services.jobs.submit(run.id, lambda cancel: execute_synthesis(services, run.id, cancel))


def execute_synthesis(services: Any, run_id: str, cancel: Any) -> None:
    session = services.db.session()
    try:
        run = session.get(Run, run_id)
        if run is None:
            return
        if run.status == "cancelled" or (cancel is not None and cancel.is_set()):
            _mark(services, session, run_id, "cancelled", "已取消")
            return
        run.status, run.started_at = "running", utcnow()
        session.commit()
        emit = Emitter(session, run_id)
        mode = "demo" if services.is_demo else "live"
        trigger = (run.params or {}).get("trigger") or "manual"
        emit("status", f"开始整理研究现状：{run.question}", {"mode": mode, "scope": run.scope, "trigger": trigger})
        if mode == "demo":
            raise LLMError("演示模式不写研究现状")
        topic = session.get(ResearchTopic, run.topic_id) if run.topic_id else None
        if topic is None:
            raise LLMError("这次任务没有对应的课题")
        evidence = gather_evidence(session, topic)
        counts = _count(evidence)
        if not evidence.rows:
            raise LLMError(NO_EVIDENCE)  # before the model is asked: a run that got here with nothing to cite
        left = evidence.left_out
        told = f"证据：资料 {counts['sources']} 条、知识点 {counts['statements']} 条、实践案例 {counts['cases']} 条"
        if left:
            told += (
                f"；另有 {left.get('sources', 0)} 条资料和 {left.get('statements', 0)} 条知识点没有放进这次整理，"
                "优先保留读了全文和最近的"
            )
        emit("insight", told, {**counts, "left_out": left})
        if evidence.trimmed:
            # the sources' text would have pushed the input past what is safe: shorter openings, not fewer sources
            emit(
                "warn",
                f"资料的摘要和全文合计超过了 {SOURCE_TEXT_CHARS} 字，{evidence.trimmed['items']} 条资料的正文开头"
                f"从 {ITEM_TEXT_CHARS} 字缩到 {evidence.trimmed['chars']} 字，资料条数没有减少",
                {"trimmed": evidence.trimmed},
            )
        previous = load_previous(session, topic)
        prompt = build_prompt(session, topic, evidence, previous)
        if cancel is not None and cancel.is_set():
            raise Cancelled()
        with services.usage.scope("synthesis", run.id):
            # thinking off: with it on, glm-5.4 spent 8,000 and then 32,000 output tokens without one word of answer
            data = services.llm.complete_json(
                TOPIC_SYNTHESIS_SYSTEM,
                prompt,
                max_tokens=ANSWER_TOKENS,
                extra_body={"thinking": {"type": "disabled"}},
            )
        if cancel is not None and cancel.is_set():
            raise Cancelled()
        prepared = prepare(data, evidence, previous, emit)
        services.usage.settle(run)
        version = write_version(
            session,
            run=run,
            topic=topic,
            trigger=trigger,
            prepared=prepared,
            previous=previous,
            model=str(services.llm.describe().get("model") or ""),
        )
        topic.synthesized_at = utcnow()
        done = [statement.disposition for statement in prepared.statements]
        run.result = {"version_id": version.id, "number": version.number}
        run.stats = {
            "mode": mode,
            **counts,
            "left_out": left,
            "claims": len(done),
            "new": done.count("new"),
            "kept": done.count("kept"),
            "revised": done.count("revised"),
            "retired": done.count("retired"),
        }
        run.status, run.error, run.finished_at = "completed", "", utcnow()
        log_activity(
            session,
            "synthesis",
            f"研究现状更新到第 {version.number} 版：{run.question[:80]}",
            {"run_id": run.id, "topic_id": topic.id, "version_id": version.id},
        )
        emit(
            "done",
            f"研究现状更新到第 {version.number} 版：结论 {len(done)} 条（新增 {done.count('new')}、"
            f"沿用 {done.count('kept')}、修订 {done.count('revised')}、退役 {done.count('retired')}）",
        )
        session.commit()
    except Cancelled:
        _mark(services, session, run_id, "cancelled", "用户取消了整理")
    except Exception as exc:
        logger.exception("synthesis %s failed", run_id)
        session.rollback()
        message = str(exc) if isinstance(exc, LLMError) else f"研究现状没有写成（{exc.__class__.__name__}）"
        _mark(services, session, run_id, "failed", message)
    finally:
        session.close()


def _mark(services: Any, session: Session, run_id: str, status: str, message: str) -> None:
    run = session.get(Run, run_id)
    if run is None:
        return
    services.usage.settle(run)
    run.status, run.error, run.finished_at = status, "" if status == "cancelled" else message, utcnow()
    last = session.execute(
        select(func.coalesce(func.max(RunEvent.seq), 0)).where(RunEvent.run_id == run_id)
    ).scalar_one()
    session.add(
        RunEvent(run_id=run_id, seq=last + 1, kind="error" if status == "failed" else "status", message=message)
    )
    session.commit()


# -- when it is started ----------------------------------------------------------------------
def open_synthesis(session: Session, topic_id: str) -> Run | None:
    """The synthesis of a 课题 that is queued or running."""
    stmt = select(Run).where(Run.type == "synthesis", Run.topic_id == topic_id, Run.status.in_(OPEN))
    return session.execute(stmt.order_by(Run.created_at.desc())).scalars().first()


def enqueue(services: Any, session: Session, topic: ResearchTopic, trigger: str) -> Run | None:
    """Start a synthesis of a 课题, unless the service is in demo mode or one is queued or running already."""
    if services.is_demo or open_synthesis(session, topic.id) is not None:
        return None
    run = create_synthesis(session, topic, trigger=trigger)
    start_synthesis(services, run)
    return run


def after_run(services: Any, session: Session, run: Run, trigger: str) -> Run | None:
    """A dig or a report on a 课题 has completed: that is when its 研究现状 is worth rewriting. Never fails the
    run that called it, which is completed and committed already."""
    try:
        topic = session.get(ResearchTopic, run.topic_id) if run.topic_id else None
        if topic is None:
            return None
        topic.last_run_at = run.finished_at or utcnow()
        session.commit()
        return enqueue(services, session, topic, trigger)
    except Exception:
        logger.exception("queuing the synthesis after run %s failed", run.id)
        session.rollback()
        return None


def _gained(session: Session, topic_id: str, column: Any, since: datetime) -> int:
    """How many statements on a 课题's linked cards have ``column`` at or after ``since``."""
    return session.execute(
        select(func.count())
        .select_from(KbPoint)
        .join(topic_cards, topic_cards.c.node_id == KbPoint.node_id)
        .where(topic_cards.c.topic_id == topic_id, column >= since)
    ).scalar_one()


def due_weekly(session: Session, now: datetime) -> ResearchTopic | None:
    """The tracking 课题 whose 研究现状 is oldest among those due: written ``WEEKLY_AFTER`` ago or more, and the
    tree has gained on its linked cards since (``WEEKLY_NEW_POINTS`` statements, or any one marked 过时). Left alone:
    a 课题 with a synthesis open, or whose synthesis failed within ``FAILED_AGAIN_AFTER``, so that two failed starts
    in a row do not become a loop."""
    resting = set(
        session.execute(
            select(Run.topic_id).where(
                Run.type == "synthesis",
                Run.topic_id.isnot(None),
                or_(
                    Run.status.in_(OPEN),
                    and_(
                        Run.status == "failed",
                        Run.finished_at.isnot(None),
                        Run.finished_at >= now - FAILED_AGAIN_AFTER,
                    ),
                ),
            )
        ).scalars()
    )
    stmt = select(ResearchTopic).where(
        ResearchTopic.status == "tracking",
        ResearchTopic.synthesized_at.isnot(None),
        ResearchTopic.synthesized_at <= now - WEEKLY_AFTER,
    )
    if resting:
        stmt = stmt.where(ResearchTopic.id.notin_(resting))
    for topic in session.execute(stmt.order_by(ResearchTopic.synthesized_at)).scalars():
        since = topic.synthesized_at or now
        if _gained(session, topic.id, KbPoint.created_at, since) >= WEEKLY_NEW_POINTS or _gained(
            session, topic.id, KbPoint.stale_at, since
        ):
            return topic
    return None


_KINDS = {
    "dig": (Run.type == "radar", Run.scope == "agent"),
    "report": (Run.type == "research",),
    "synthesis": (Run.type == "synthesis",),
}


def _cost(session: Session, *where: Any) -> dict[str, Any] | None:
    rows = list(session.execute(select(Run).where(Run.status == "completed", *where)).scalars())
    if not rows:
        return None
    minutes = [
        (run.finished_at - run.started_at).total_seconds() / 60
        for run in rows
        if run.started_at is not None and run.finished_at is not None
    ]
    return {
        "runs": len(rows),
        "tokens": round(sum(run.total_tokens for run in rows) / len(rows)),
        "minutes": round(sum(minutes) / len(minutes), 1) if minutes else 0.0,
    }


def estimate(session: Session, topic: ResearchTopic) -> dict[str, Any]:
    """What a dig, a report and a synthesis are likely to take, each ``{runs, tokens, minutes}`` or null: from
    the runs of that kind finished for this 课题, else from every 课题's."""
    own = Run.topic_id == topic.id
    return {name: _cost(session, *where, own) or _cost(session, *where) for name, where in _KINDS.items()}


def retry_synthesis(services: Any, session: Session, old: Run) -> Run:
    """Write the 研究现状 again for the 课题 of the failed run (``base.jobs.retry``)."""
    if not old.topic_id:
        raise ValueError("这段研究现状没有挂着的课题，重试不了")
    if session.get(ResearchTopic, old.topic_id) is None:
        raise LookupError("课题不存在")
    new = enqueue(services, session, load_topic(session, old.topic_id), "manual")
    if new is None:
        raise ValueError("研究现状现在排不上")
    return new

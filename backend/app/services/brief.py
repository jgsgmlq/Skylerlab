"""The daily brief: one conclusion to a line about what changed in the knowledge tree since the issue before,
under the headlines of what came in as 背景 (ADR 0009). A 成稿 the reader had read in since the issue before
is one line by rule: it is their own doing, not news, and its statements are not counted as changes (ADR 0010).

The scan collects first. What it found is judged and analysed, and the statements of the first-hand articles
go onto the tree. Only then is the brief written, from what the tree says changed and not from what the
scan's agent read. A target the model wrote no line for gets one from its first statement."""

from __future__ import annotations

import json
import logging
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.llm import LLMError
from app.models import Item, KbCase, KbDoc, KbDocPlace, KbNode, KbPoint, Run
from app.prompts import BRIEF_SYSTEM
from app.serializers import item_card
from app.services import docs, kb
from app.services.agent import SourceRegistry, validate_citations
from app.services.kb import CARD_KINDS, _thinking, node_path
from app.utils import iso, name_key, squash_ws, truncate

logger = logging.getLogger(__name__)

FIRST_ISSUE = timedelta(hours=36)  # what the first brief of all covers, there being no issue before it
POINTS_SHOWN = 3  # the statements a target shows the model
CARDS_SHOWN = 24
CASES_SHOWN = 12
STALE_SHOWN = 12
BACKGROUND = 12
# what the tree gained from the articles; a 成稿 read in (doc) is told apart from these
NEWS = ("card_new", "case", "card_updated", "stale")
KINDS = (*NEWS, "doc")
_KIND_LABEL = {"card_new": "新卡", "case": "实践案例", "card_updated": "更新的卡", "stale": "过时"}


def changes(session: Session, since: datetime) -> dict[str, dict[str, Any]]:
    """What the tree gained since ``since``, one target per thing, in the order the brief lists them: cards
    made, cards that got statements, cases recorded, statements marked 过时. Each target carries the statements
    a line is written from, with their articles. A card made since with no statement is left out. What a 成稿
    wrote is left out too, and told in one line (``_doc_lines``); a statement of a 成稿 that an article marked
    过时 since is news, and stays."""
    cards = {
        card.id: card
        for card in session.execute(
            select(KbNode)
            .where(KbNode.kind == "card", KbNode.status == "active", KbNode.created_at >= since)
            .order_by(KbNode.created_at)
        ).scalars()
    }
    grown: dict[str, dict[str, Any]] = {
        f"card:{card.id}": {"kind": "card_new", "card": card} for card in cards.values()
    }
    written = select(1).where(KbDocPlace.point_id == KbPoint.id).exists()
    rows = session.execute(
        select(KbPoint, Item, written)
        .outerjoin(Item, Item.id == KbPoint.item_id)
        .where(KbPoint.node_id.isnot(None), KbPoint.created_at >= since)
        .order_by(KbPoint.created_at, KbPoint.sort_order)
    ).all()
    for point, item, in_doc in rows:
        card = cards.get(point.node_id) or session.get(KbNode, point.node_id)
        if card is None or card.status != "active":
            continue
        if in_doc and point.item_id is None:
            continue  # written by a 成稿: told in one line, not as a change of the day
        grown.setdefault(f"card:{card.id}", {"kind": "card_updated", "card": card})
        grown[f"card:{card.id}"].setdefault("points", []).append((point, item))
    targets = {
        key: {**target, "points": target["points"][:POINTS_SHOWN]}
        for key, target in grown.items()
        if target.get("points")
    }
    # The cards made since come first, so it is the ones that only changed that are left out on a busy day.
    targets = dict(list(targets.items())[:CARDS_SHOWN])
    cases = session.execute(
        select(KbCase)
        .where(KbCase.status == "active", KbCase.doc_id.is_(None), KbCase.created_at >= since)
        .order_by(KbCase.created_at)
    ).scalars()
    for case in list(cases)[-CASES_SHOWN:]:
        points = session.execute(
            select(KbPoint, Item)
            .outerjoin(Item, Item.id == KbPoint.item_id)
            .where(KbPoint.case_id == case.id)
            .order_by(KbPoint.created_at, KbPoint.sort_order)
            .limit(POINTS_SHOWN)
        ).all()
        targets[f"case:{case.id}"] = {"kind": "case", "case": case, "points": list(points)}
    marked = session.execute(
        select(KbPoint).where(KbPoint.stale_at.isnot(None), KbPoint.stale_at >= since).order_by(KbPoint.stale_at)
    ).scalars()
    for point in list(marked)[-STALE_SHOWN:]:
        card = session.get(KbNode, point.node_id) if point.node_id else None
        own = session.get(Item, point.item_id) if point.item_id else None
        targets[f"stale:{point.id}"] = {
            "kind": "stale",
            "card": card,
            "points": [(point, own)],
            "by": session.get(Item, point.stale_by) if point.stale_by else None,
        }
    # where in the 成稿 a marked statement of it is written, for the model to say so
    theirs = [
        key[6:]
        for key, target in targets.items()
        if target["kind"] == "stale" and not target["points"][0][0].item_id
    ]
    for point_id, spots in kb.point_places(session, theirs).items():
        targets[f"stale:{point_id}"]["place"] = spots[0]
    return targets


def headlines(collected: list[Item], limit: int = BACKGROUND) -> list[dict[str, Any]]:
    """What came in as 背景: the most talked-about first, one entry per story. A story is one title and one
    address: the same page comes in twice under two titles, and under one address with and without its slash."""
    seen: set[str] = set()
    rows: list[dict[str, Any]] = []
    ordered = sorted(
        (item for item in collected if item.focus == "background"), key=lambda row: -(row.attention_score or 0)
    )
    for item in ordered:
        key = name_key(item.title)[:16]
        address = item.url.split("#", 1)[0].split("?", 1)[0].rstrip("/")
        repeated = not key or key in seen or address in seen
        # An entry left out for one reason still tells its address: the page is in the list already.
        seen.update((key, address))
        if repeated:
            continue
        rows.append(item_card(item))
        if len(rows) >= limit:
            break
    return rows


def write(
    services: Any,
    session: Session,
    run: Run,
    registry: SourceRegistry,
    since: datetime,
    collected: list[Item],
    emit: Any = None,
) -> dict[str, Any]:
    """The brief of one issue. The model writes a line per target when there is anything to write about;
    what it leaves out, and everything in demo mode, is written from the first statement."""
    targets = changes(session, since)
    said: dict[str, str] = {}
    if targets and not services.is_demo:
        try:
            said = _ask(services, session, registry, run.id, targets, emit)
        except LLMError as exc:
            logger.warning("brief of run %s: %s", run.id, exc)
            if emit is not None:
                emit("warn", f"知识树一栏的结论没有写成（{exc}），这一期按第一条知识点列出")
    lines: list[dict[str, Any]] = []
    cited: list[str] = []
    unknown: list[int] = []
    for key in sorted(targets, key=lambda name: KINDS.index(targets[name]["kind"])):
        target = targets[key]
        text = said.get(key) or _rule_line(registry, target)
        cleaned, valid, missing = validate_citations(text, registry)
        unknown += missing
        items = [ref.item_id for number in valid if (ref := registry.get(number)) is not None]
        cited += [item_id for item_id in items if item_id not in cited]
        lines.append({"kind": target["kind"], "text": cleaned, "cites": valid, "items": items, **_ref(session, target)})
    lines += _doc_lines(session, since)
    background = headlines(collected)
    counts = {kind: sum(1 for line in lines if line["kind"] == kind) for kind in KINDS}
    counts["background"] = len(background)
    written = {
        "since": iso(since),
        "counts": counts,
        "lines": lines,
        "background": background,
        "cited": cited,
        "unknown_citations": sorted(set(unknown)),
    }
    if emit is not None:
        emit("status", f"简报：{preview(written)}", {"counts": counts})
    return written


def _doc_lines(session: Session, since: datetime) -> list[dict[str, Any]]:
    """A 成稿 read in since the issue before, one line each, written by rule: it is what the reader did, and
    the model writes lines about what the articles did to the tree."""
    lines: list[dict[str, Any]] = []
    for doc in session.execute(select(KbDoc).where(KbDoc.imported_at >= since).order_by(KbDoc.imported_at)).scalars():
        counts = docs._counts(session, doc.id)[doc.id]
        said = f"{counts['points']} 条知识点，落在 {counts['cards']} 张卡上"
        made = len(set((doc.stats or {}).get("cards") or []))
        if made:
            said += f"，其中 {made} 张是新卡"
        if counts["cases"]:
            said += f"；{counts['cases']} 个实践案例"
        edition = f"（{doc.edition}）" if doc.edition else ""
        lines.append(
            {
                "kind": "doc",
                "text": f"成稿《{doc.title}》{edition}读进了知识层：{said}。",
                "cites": [],
                "items": [],
                "card": None,
                "case": None,
                "point": None,
                "doc": {"id": doc.id, "title": doc.title, "url": doc.url, "edition": doc.edition},
            }
        )
    return lines


def preview(written: dict[str, Any]) -> str:
    """The brief in one sentence, for lists, previews and the notification."""
    counts = written.get("counts") or {}
    parts = [
        f"{word} {counts[kind]} {unit}".strip()
        for kind, word, unit in (
            ("card_new", "新增", "张卡片"),
            ("card_updated", "更新", "张卡片"),
            ("case", "记下", "个实践案例"),
            ("stale", "", "条知识点标为过时"),
            ("doc", "读入", "篇成稿"),
        )
        if counts.get(kind)
    ]
    head = "、".join(parts) + "。" if parts else "知识树没有变化。"
    return f"{head}背景消息 {counts.get('background', 0)} 条。"


def _ask(
    services: Any,
    session: Session,
    registry: SourceRegistry,
    run_id: str,
    targets: dict[str, dict[str, Any]],
    emit: Any,
) -> dict[str, str]:
    """Ask for a line per target. Returns what was written, by target."""
    blocks = [_block(session, registry, key, target) for key, target in targets.items()]
    if emit is not None:
        emit("status", f"按知识树上的 {len(blocks)} 处变化写简报", {"targets": len(blocks)})
    prompt = "上一期之后知识树上的变化：\n" + json.dumps(blocks, ensure_ascii=False)
    with services.usage.scope("radar", run_id):
        data = services.analysis_llm.complete_json(BRIEF_SYSTEM, prompt, extra_body=_thinking(services, False))
    said: dict[str, str] = {}
    rows = data.get("lines") if isinstance(data, dict) else None
    for row in rows or []:
        if not isinstance(row, dict):
            continue
        key, text = str(row.get("id") or ""), squash_ws(str(row.get("text") or ""))
        if key in targets and text:
            said[key] = text[:300]
    return said


def _block(session: Session, registry: SourceRegistry, key: str, target: dict[str, Any]) -> dict[str, Any]:
    """One target as the model sees it: its statements with their articles' numbers, and those articles."""
    sources: dict[int, dict[str, Any]] = {}
    statements = []
    for point, item in target["points"]:
        text = truncate(squash_ws(point.text), 200)
        statements.append(f"{text} [{_cite(registry, sources, item)}]" if item is not None else text)
    kind = target["kind"]
    block: dict[str, Any] = {"id": key, "kind": _KIND_LABEL[kind]}
    card = target.get("card")
    if kind == "stale":
        block["card"] = card.name if card is not None else ""
        block["why"] = target["points"][0][0].stale_why
        by = target.get("by")
        if by is not None:
            block["replaced_by"] = f"{by.title} [{_cite(registry, sources, by)}]"
        place = target.get("place")
        if place:
            block["written_in"] = f"读者的成稿《{place['doc']['title']}》§{place['section']['number']}"
    elif kind == "case":
        block.update(team=target["case"].team, title=target["case"].title)
    else:
        block.update(name=card.name, path=" › ".join(_path(session, target, card)))
    block["statements"] = statements
    block["sources"] = list(sources.values())
    return block


def _cite(registry: SourceRegistry, sources: dict[int, dict[str, Any]], item: Item) -> int:
    number = registry.register(item)
    sources[number] = {
        "cite": number,
        "title": truncate(item.title, 60),
        "source": item.source_name or item.source_type,
    }
    return number


def _path(session: Session, target: dict[str, Any], card: KbNode) -> list[str]:
    """The card's ancestors, read once per target."""
    if "path" not in target:
        target["path"] = node_path(session, card)
    return target["path"]


def _rule_line(registry: SourceRegistry, target: dict[str, Any]) -> str:
    """A line nobody wrote: the name of the thing and its first statement."""
    kind = target["kind"]
    point, item = target["points"][0]
    statement = truncate(squash_ws(point.text), 60)
    if kind == "stale":
        card, by = target.get("card"), target.get("by")
        lead = f"{card.name if card is not None else '一条知识点'}里「{statement}」已被取代"
        return f"{lead} [{registry.register(by)}]" if by is not None else lead
    if kind == "case":
        case = target["case"]
        lead = f"{case.team}：{case.title}" if case.team else case.title
    else:
        lead = f"{'新卡' if kind == 'card_new' else '更新'}「{target['card'].name}」"
    return f"{lead}：{statement} [{registry.register(item)}]" if item is not None else f"{lead}：{statement}"


def _ref(session: Session, target: dict[str, Any]) -> dict[str, Any]:
    """What the line is about, for the page to link to."""
    card, case = target.get("card"), target.get("case")
    point = target["points"][0][0]
    return {
        "card": (
            {
                "id": card.id,
                "name": card.name,
                "card_kind": CARD_KINDS.get(card.card_kind, "") if card.card_kind else "",
                "path": _path(session, target, card),
            }
            if card is not None
            else None
        ),
        "case": {"id": case.id, "team": case.team, "title": case.title} if case is not None else None,
        "doc": None,
        "point": {"id": point.id, "text": point.text} if target["kind"] == "stale" else None,
    }

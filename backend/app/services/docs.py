"""成稿 (ADR 0010): the reader's own finished text, read into the knowledge layer.

A 成稿 is imported in the Hub, not written in it. Its Markdown is parsed into sections and a reference list.
A few sections at a time are shown to the model once (``DOC_SYSTEM``), which returns the statements worth
keeping, each with the section it is in and the reference it rests on, and the practice cases the text reports.
The statements go onto the cards like any other point, without an article (``KbPoint.item_id`` stays empty)
and with a place in the 成稿 (``KbDocPlace``). A statement that is on the card already, in the same words or
near enough, only gains a place. A new edition of the same text replaces what the old one left."""

from __future__ import annotations

import json
import logging
import re
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from contextvars import copy_context
from datetime import datetime
from typing import Any

from sqlalchemy import case, delete, func, select, true
from sqlalchemy.orm import Session

from app import taxonomy
from app.base.llm import LLMError, thinking_option
from app.base.utils import iso, name_key, similarity, squash_ws, truncate, utcnow
from app.models import (
    Item,
    KbCase,
    KbDoc,
    KbDocPlace,
    KbDocRef,
    KbDocSection,
    KbNode,
    KbPoint,
    kb_case_cards,
    kb_node_tags,
)
from app.prompts import DOC_SYSTEM
from app.services import kb

logger = logging.getLogger(__name__)

# What one request holds. Sections are never cut, so a request comes out a little under this: about 10,000
# characters, which keeps the fixed part of a prompt (the outline and the names of the cards, 6,500 tokens)
# to a fifth of the whole.
CHUNK_CHARS = 12000
QUOTE_CHARS = 30  # how much of the 成稿 a statement shows as its evidence
MERGE_ALIKE = 0.8  # how near a statement already on the card has to be to stand for a new one
PER_FACET = 8  # statements of one facet a 成稿 may write on a card
# Parts of a text that hold no statements about anything: a reference list, a glossary, templates, a change log
SKIPPED = ("参考文献", "Reference", "术语表", "模板", "修改说明")

TITLE = re.compile(r"<title>(.*?)</title>")
HEADING = re.compile(r"^(#{1,4})\s+(.+?)\s*$")
LINK = re.compile(r"\[([^\]]*)\]\(([^)\s]+)\)")
# [[12]](url) and [\[12\]](url) as Feishu gives a citation, and a plain [12]
CITATION = re.compile(r"\[\[\\?\[?(\d+)\\?\]?\]\]?\([^)]*\)|\[(\d+)\]")
REF_LINE = re.compile(r"^\[(\d+)\]\s+(.+)$|^\s*(\d+)[.、]\s+(.+)$")
CHAPTER = re.compile(r"^第\s*(\d+)\s*章\s*[：:.]*\s*(.+)$")
APPENDIX = re.compile(r"^附录\s*([A-Z])\s*[：:]\s*(.+)$")
NUMBERED = re.compile(r"^(\d+(?:\.\d+)*|[A-Z](?:\.\d+)*)\.?\s+(.+)$")
WHEN = re.compile(r"(?<!\d)(\d{4})(?!\d)\s*(?:年|-|/)?\s*(\d{1,2})?(?:\s*月|-|/)?\s*(\d{1,2})?\s*日?")
GENERIC_LINK = {"", "链接", "原文", "link", "Link", "URL", "url"}


# -- the text of a 成稿 ----------------------------------------------------------------------

def _split_heading(text: str) -> tuple[str, str]:
    """The number a heading carries and its name: 「第 9 章：…」 is "9", 「9.2 各家不同的做法」 is "9.2",
    「附录 G：…」 is "G"; a part or an opening has no number."""
    for pattern in (CHAPTER, APPENDIX, NUMBERED):
        found = pattern.match(text)
        if found:
            return found.group(1), squash_ws(found.group(2))
    return "", squash_ws(text)


def _references(lines: list[str]) -> dict[int, dict[str, str]]:
    """The reference list: what each citation number names. A line is 「[1] Title. Who, when. [链接](url)」, or
    「1. [Title](url)。Who, when」; text before a titled link stays in the note."""
    refs: dict[int, dict[str, str]] = {}
    for line in lines:
        found = REF_LINE.match(line.strip())
        if not found:
            continue
        n, rest = int(found.group(1) or found.group(3)), (found.group(2) or found.group(4)).strip()
        links = LINK.findall(rest)
        entry = {"title": "", "url": "", "note": ""}
        if links and links[0][0].strip() not in GENERIC_LINK:
            label, url = links[0]
            before = rest.split(f"[{label}]", 1)[0].strip()
            after = rest.split(f"]({url})", 1)[-1].lstrip("。.,，：:")
            entry.update(title=squash_ws(label), url=url, note=squash_ws(f"{before} {after}".strip()))
        else:
            plain = squash_ws(LINK.sub(lambda m: m.group(1), rest))
            head, _, tail = plain.partition("链接")
            title, dot, note = head.strip().partition(". ")
            entry.update(title=squash_ws(title), note=squash_ws(dot and note or ""), url=links[0][1] if links else "")
        entry["title"], entry["note"] = truncate(entry["title"], 300), truncate(entry["note"], 300)
        if entry["title"]:
            refs[n] = entry
    return refs


def _clean(lines: list[str]) -> str:
    """The text under a heading: no pictures and no code blocks, every citation a plain [n]."""
    kept: list[str] = []
    fence = False
    for line in lines:
        stripped = line.strip()
        if stripped.startswith("```"):
            fence = not fence
            continue
        if fence or stripped.startswith("!["):
            continue
        kept.append(line)
    text = "\n".join(kept)
    text = CITATION.sub(lambda m: f"[{m.group(1) or m.group(2)}]", text)
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def parse(markdown: str) -> dict[str, Any]:
    """A 成稿 as Markdown, the way a Feishu fetch gives it: a title, headings with the text under each, and a
    reference list at the end. Parts that hold no statements are marked ``skipped`` and keep their place."""
    lines = markdown.replace("\r\n", "\n").split("\n")
    named = next((TITLE.search(line) for line in lines[:5] if TITLE.search(line)), None)
    title = squash_ws(named.group(1)) if named else ""
    parts: list[dict[str, Any]] = [{"level": 1, "number": "", "title": "开篇", "lines": []}]
    fence = False
    for line in lines:
        if line.strip().startswith("```"):
            fence = not fence
            continue
        if fence:
            continue
        found = HEADING.match(line)
        if found and not TITLE.search(line):
            number, name = _split_heading(found.group(2))
            if not title and len(found.group(1)) == 1:
                title = name
            parts.append({"level": len(found.group(1)), "number": number, "title": name, "lines": []})
            continue
        parts[-1]["lines"].append(line)
    skipped_from = 0
    references: dict[int, dict[str, str]] = {}
    for part in parts:
        if skipped_from and part["level"] <= skipped_from:
            skipped_from = 0
        if skipped_from:  # under a part that is left out: left out with it
            part["skipped"] = "under"
        elif part["level"] == 1 and any(word in part["title"] for word in SKIPPED):
            skipped_from = part["level"]
            part["skipped"] = "list" if any(w in part["title"] for w in SKIPPED[:2]) else "part"
            if part["skipped"] == "list":
                references.update(_references(part["lines"]))
        part["text"] = _clean(part["lines"])
    for order, part in enumerate(parts):
        part["order"] = order
        part.pop("lines")
    return {"title": title or "未命名成稿", "sections": parts, "refs": references}


# -- a 成稿 on the tree ----------------------------------------------------------------------

def _address(url: str) -> str:
    return url.split("#", 1)[0].split("?", 1)[0].rstrip("/")


def clear(session: Session, doc: KbDoc, within: list[KbDocSection] | None = None) -> set[str]:
    """Take out what an import of this 成稿 wrote, in every section or only in those of ``within``: its cases
    there, the statements only it makes there, and its places on statements that stay. A statement an article
    makes is never taken, whatever the 成稿 says of it. Returns the cards it wrote on, some of which may be left
    with nothing."""
    here = KbDocPlace.section_id.in_([section.id for section in within]) if within is not None else true()
    touched = list(
        session.execute(select(KbDocPlace.point_id).where(KbDocPlace.doc_id == doc.id, here)).scalars()
    )
    cards = set(
        session.execute(
            select(KbPoint.node_id).where(KbPoint.id.in_(touched), KbPoint.node_id.isnot(None))
        ).scalars()
    )
    cases = select(KbPoint.case_id).where(KbPoint.id.in_(touched))
    session.execute(delete(KbCase).where(KbCase.doc_id == doc.id, KbCase.id.in_(cases)))
    session.execute(delete(KbDocPlace).where(KbDocPlace.doc_id == doc.id, here))
    # what is left of these statements: a place from another 成稿, or from a section not read again
    left = select(KbDocPlace.point_id).where(KbDocPlace.point_id.in_(touched))
    session.execute(
        delete(KbPoint).where(KbPoint.id.in_(touched), KbPoint.item_id.is_(None), KbPoint.id.not_in(left))
    )
    session.flush()
    for node_id in cards:
        node = session.get(KbNode, node_id)
        if node is not None and node.status == "active":
            held = (
                session.execute(select(1).where(KbPoint.node_id == node.id)).first()
                or session.execute(select(1).where(kb.kb_node_items.c.node_id == node.id)).first()
                or session.execute(select(1).where(KbNode.parent_id == node.id, KbNode.status == "active")).first()
            )
            if not held:
                node.status, node.retired_by = "archived", kb.EMPTY
    if within is None:  # read again as a whole: the text is loaded anew, sections and references with it
        session.execute(delete(KbDocSection).where(KbDocSection.doc_id == doc.id))
        session.execute(delete(KbDocRef).where(KbDocRef.doc_id == doc.id))
        session.flush()
    return cards


def load(
    session: Session,
    markdown: str,
    *,
    url: str = "",
    edition: str = "",
    dated_at: datetime | None = None,
    only: str = "",
) -> tuple[KbDoc, list[KbDocSection]]:
    """Put a 成稿's text into the database: its sections and its references. A text imported before under the
    same address is replaced (``clear``). With ``only``, a 成稿 read before is kept as it is, its sections and
    references with it, and just that chapter is taken out to be read again; the text is taken to be unchanged."""
    parsed = parse(markdown)
    doc = session.execute(select(KbDoc).where(KbDoc.url == url)).scalars().first() if url else None
    if doc is not None and only:
        sections = list(
            session.execute(
                select(KbDocSection).where(KbDocSection.doc_id == doc.id).order_by(KbDocSection.sort_order)
            ).scalars()
        )
        again = [part for chunk in groups(sections, only=only) for part in chunk]
        clear(session, doc, again)
        doc.title, doc.edition, doc.dated_at = truncate(parsed["title"], 200), truncate(edition, 60), dated_at
        doc.imported_at = utcnow()
        session.flush()
        return doc, sections
    if doc is not None:
        clear(session, doc)
    if doc is None:
        doc = KbDoc(title=truncate(parsed["title"], 200), url=url)
        session.add(doc)
        session.flush()
    doc.title, doc.edition, doc.dated_at = truncate(parsed["title"], 200), truncate(edition, 60), dated_at
    doc.chars, doc.imported_at = len(markdown), utcnow()
    sections = [
        KbDocSection(
            doc_id=doc.id,
            number=part["number"][:24],
            title=truncate(part["title"], 200),
            level=part["level"],
            sort_order=part["order"],
            skipped=part.get("skipped", ""),
            text=part["text"],
        )
        for part in parsed["sections"]
    ]
    session.add_all(sections)
    # the same page is stored with and without its slash: both spellings are looked for
    spellings = {
        spelling
        for ref in parsed["refs"].values()
        if ref["url"]
        for spelling in (ref["url"], ref["url"].rstrip("/"), f"{ref["url"].rstrip("/")}/")
    }
    library = {
        _address(item_url): item_id
        for item_id, item_url in session.execute(select(Item.id, Item.url).where(Item.url.in_(spellings)))
    }
    session.add_all(
        KbDocRef(
            doc_id=doc.id,
            n=n,
            title=ref["title"],
            url=ref["url"][:1000],
            note=ref["note"],
            item_id=library.get(_address(ref["url"])),
        )
        for n, ref in parsed["refs"].items()
    )
    session.flush()
    return doc, sections


def groups(sections: list[KbDocSection], *, only: str = "") -> list[list[KbDocSection]]:
    """The sections to read, a few to a request. ``only`` keeps one chapter by its number and the sections under it."""
    chosen = [
        section
        for section in sections
        if not section.skipped
        and section.text
        and (not only or section.number == only or section.number.startswith(f"{only}."))
    ]
    made: list[list[KbDocSection]] = []
    current: list[KbDocSection] = []
    size = 0
    for section in chosen:
        if current and size + len(section.text) > CHUNK_CHARS:
            made.append(current)
            current, size = [], 0
        current.append(section)
        size += len(section.text) + 80
    if current:
        made.append(current)
    return made


def prompt(session: Session, doc: KbDoc, chunk: list[KbDocSection]) -> str:
    cards = session.execute(
        select(KbNode.name).where(KbNode.kind == "card", KbNode.status == "active").order_by(KbNode.name)
    ).scalars().all()
    return (
        f"今天日期：{utcnow():%Y-%m-%d}\n\n现有分类：\n{kb.outline(session)}\n\n"
        f"案例分类：\n{taxonomy.outline(session, under=('eval.case',))}\n\n"
        f"已有卡片（论断讲的东西在这里面时，name 照抄它的名字）：\n{'、'.join(cards)}\n\n"
        f"成稿《{doc.title}》的这几节：\n"
        + json.dumps(
            [{"section": section_label(section), "title": section.title, "text": section.text} for section in chunk],
            ensure_ascii=False,
        )
    )


def section_label(section: KbDocSection) -> str:
    """How a section is named to the model and back: its number, or its title when it has none."""
    return section.number or section.title


# -- what one answer writes --------------------------------------------------------------------

def _focus(concept: dict[str, Any]) -> str:
    """The 关注点 a new card hangs under: the one its category names, else by its kind. A 成稿 is about
    evaluating, so a method or a tool that names no category goes under 测评."""
    key = str(concept.get("parent") or "")
    if key.startswith(("eval.", "build.")):
        return key.split(".", 1)[0]
    return "build" if concept.get("kind") == "architecture" else "eval"


def _card_for(session: Session, concept: dict[str, Any], made: list[str]) -> KbNode | None:
    """The card a statement is about: the one that exists by that name, or a new one. A card the reader took
    off the tree is not made again; one the machine took off comes back."""
    name = squash_ws(str(concept.get("name")))
    node = kb.find_card(session, name)
    if node is not None and node.status != "active":
        if node.retired_by not in (*kb.MACHINE, kb.EMPTY):
            return None
        parent = session.get(KbNode, node.parent_id) if node.parent_id else None
        if parent is None or parent.status != "active":
            return None
        node.status, node.retired_by = "active", ""
    if node is None:
        parent = kb._parent_for(session, concept, None, focus=_focus(concept))
        if parent is None:
            return None
        node = kb._create_card(session, name, concept, parent)
        made.append(node.name)
    return node


def _place(
    session: Session,
    point: KbPoint,
    row: dict[str, Any],
    doc: KbDoc,
    sections: dict[str, KbDocSection],
    default: KbDocSection,
    refs: set[int],
) -> None:
    """Where on the 成稿 a statement is written: its section, its sentence, and the reference it cites."""
    section = sections.get(squash_ws(str(row.get("section") or ""))) or default
    named = row.get("ref")
    ref = int(named) if isinstance(named, int) or (isinstance(named, str) and named.isdigit()) else None
    there = session.execute(
        select(1).where(KbDocPlace.point_id == point.id, KbDocPlace.section_id == section.id)
    ).first()
    if there:
        return
    session.add(
        KbDocPlace(
            point_id=point.id,
            doc_id=doc.id,
            section_id=section.id,
            ref=ref if ref in refs else None,
            quote=truncate(squash_ws(str(row.get("quote") or "")), QUOTE_CHARS),
        )
    )


def _statement(
    session: Session,
    card: KbNode,
    row: dict[str, Any],
    doc: KbDoc,
    sections: dict[str, KbDocSection],
    default: KbDocSection,
    refs: set[int],
    stats: dict[str, Any],
) -> None:
    """One statement on a card. What is on the card already in the same words, or near enough, gains a place."""
    text = truncate(squash_ws(str(row.get("text") or "")), 300)
    if not name_key(text) or kb._is_about_material(text):
        return
    allowed = kb.FACETS[card.card_kind]
    named = kb.FACET_KEYS.get(squash_ws(str(row.get("facet") or "")), "")
    facet = named if named in allowed else allowed[0]
    held = list(
        session.execute(select(KbPoint).where(KbPoint.node_id == card.id, KbPoint.facet == facet)).scalars()
    )
    same = next((point for point in held if name_key(point.text) == name_key(text)), None)
    if same is None:
        best = max(((similarity(point.text, text), point) for point in held), default=(0.0, None), key=lambda p: p[0])
        same = best[1] if best[0] >= MERGE_ALIKE else None
    if same is not None:
        _place(session, same, row, doc, sections, default, refs)
        stats["merged"] += 1
        return
    if len(held) >= PER_FACET:
        return
    point = KbPoint(
        node_id=card.id,
        facet=facet,
        text=text,
        quote=truncate(squash_ws(str(row.get("quote") or "")), QUOTE_CHARS),
        state="single",
        sort_order=len(held),
    )
    session.add(point)
    session.flush()
    _place(session, point, row, doc, sections, default, refs)
    stats["points"] += 1


def _when(text: str, doc: KbDoc) -> datetime | None:
    """The day a case was run, from 「2026-03」 or 「2026 年 3 月 14 日」; the 成稿's own day when it is not said."""
    found = WHEN.search(str(text or ""))
    if found:
        try:
            return datetime(int(found.group(1)), int(found.group(2) or 1), int(found.group(3) or 1))
        except ValueError:
            return None
    return doc.dated_at


def _case(
    session: Session,
    doc: KbDoc,
    row: dict[str, Any],
    sections: dict[str, KbDocSection],
    default: KbDocSection,
    refs: set[int],
) -> int:
    """One practice case the 成稿 reports. It is the reader's own selection, so no model is asked whether it is
    a case, and no source is judged for it."""
    team = truncate(squash_ws(str(row.get("team") or "")), 128) or "未知团队"
    title = truncate(squash_ws(str(row.get("title") or "")), 60)
    if not title:
        return 0
    said = session.execute(select(KbCase.title).where(KbCase.doc_id == doc.id, KbCase.team == team)).scalars()
    if any(name_key(other) == name_key(title) for other in said):
        return 0
    branch = kb._case_branch(session, row, "eval")
    case = KbCase(
        team=team,
        title=title,
        published_at=_when(row.get("time"), doc),
        focus="eval",
        branch_id=branch.id if branch is not None else None,
        reviewed_at=utcnow(),
        doc_id=doc.id,
    )
    session.add(case)
    session.flush()
    written = 0
    for key in kb.CASE_FACET_KEYS:
        for point in kb._write_points(session, kb._rows(row.get(key), 3), item=None, case=case, facet=key):
            _place(session, point, row, doc, sections, default, refs)
            written += 1
    if not written:
        session.delete(case)
        return 0
    for name in row.get("used") or []:
        node = kb.find_card(session, str(name), include_archived=False)
        if node is not None:
            kb._link(session, kb_case_cards, case_id=case.id, node_id=node.id)
    return 1


def apply(
    session: Session,
    doc: KbDoc,
    answer: Any,
    chunk: list[KbDocSection],
    sections: dict[str, KbDocSection],
    refs: set[int],
) -> dict[str, Any]:
    """Write one answer about a few sections: its statements on the cards, its cases under 具体案例.
    ``sections`` holds every section of the 成稿 by ``section_label``."""
    if not isinstance(answer, dict):
        raise ValueError("模型的回答不是约定的 JSON 对象")
    stats: dict[str, Any] = {"points": 0, "merged": 0, "cases": 0, "cards": []}
    default = chunk[0]
    concepts = [
        c for c in (answer.get("concepts") or []) if isinstance(c, dict) and squash_ws(str(c.get("name") or ""))
    ]
    for concept in concepts[:24]:
        card = _card_for(session, concept, stats["cards"])
        if card is None:
            continue
        for row in kb._rows(concept.get("points"), 24):
            _statement(session, card, row, doc, sections, default, refs, stats)
        if card.focus == "eval":
            for tag in (concept.get("dimensions") or [])[:6]:
                if isinstance(tag, str) and squash_ws(tag):
                    kb._link(session, kb_node_tags, node_id=card.id, tag=truncate(squash_ws(tag), 32))
    cases = [c for c in (answer.get("cases") or []) if isinstance(c, dict)]
    for row in cases[:24]:
        stats["cases"] += _case(session, doc, row, sections, default, refs)
    session.flush()
    return stats


# -- the import -------------------------------------------------------------------------------

def read(
    services: Any,
    session: Session,
    doc: KbDoc,
    sections: list[KbDocSection],
    *,
    only: str = "",
    emit: Callable[..., None] | None = None,
) -> dict[str, Any]:
    """Have the model read a 成稿, a few sections at a time, and write what it returns. The model is asked in
    parallel; everything is written by the calling thread, a request at a time, and committed after each."""
    by_label = {section_label(section): section for section in sections if section_label(section)}
    refs = set(session.execute(select(KbDocRef.n).where(KbDocRef.doc_id == doc.id)).scalars())
    chunks = groups(sections, only=only)
    total: dict[str, Any] = {"requests": 0, "failed": 0, "points": 0, "merged": 0, "cases": 0, "cards": []}
    if not chunks:
        return total
    say = emit or (lambda *_: None)
    say("status", f"读《{doc.title}》的 {sum(len(chunk) for chunk in chunks)} 节，{len(chunks)} 次请求")

    def ask(text: str) -> Any:
        return services.analysis_llm.complete_json(
            DOC_SYSTEM, text, temperature=0.2, extra_body=thinking_option(services.settings.provider_key, False)
        )

    prompts = [prompt(session, doc, chunk) for chunk in chunks]
    session.commit()  # nothing is written while the model reads
    workers = max(1, min(getattr(services.settings, "analysis_workers", 1), len(chunks), 3))
    with (
        services.usage.scope("analysis"),
        ThreadPoolExecutor(max_workers=workers, thread_name_prefix="hub-doc") as pool,
    ):
        queued = [
            (chunk, pool.submit(copy_context().run, ask, text)) for chunk, text in zip(chunks, prompts, strict=True)
        ]
        for chunk, future in queued:
            try:
                answer = future.result()
            except LLMError as exc:
                logger.warning("reading %s §%s failed: %s", doc.title, chunk[0].number, exc)
                total["failed"] += 1
                continue
            try:
                written = apply(session, doc, answer, chunk, by_label, refs)
            except ValueError as exc:
                logger.warning("reading %s §%s: %s", doc.title, chunk[0].number, exc)
                session.rollback()
                total["failed"] += 1
                continue
            session.commit()
            total["requests"] += 1
            for key in ("points", "merged", "cases"):
                total[key] += written[key]
            total["cards"].extend(written["cards"])
            say(
                "status",
                f"§{chunk[0].number}{'–' + chunk[-1].number if len(chunk) > 1 else ''}："
                f"{written['points']} 条知识点，{written['merged']} 条已有，{written['cases']} 个案例"
                + (f"，新卡 {'、'.join(written['cards'])}" if written["cards"] else ""),
            )
    return total


def describe(total: dict[str, Any]) -> str:
    """What a reading wrote, in one sentence."""
    said = (
        f"{total['requests']} 次请求，{total['points']} 条知识点，{total['merged']} 条树上已有，"
        f"{total['cases']} 个案例，新卡 {len(set(total['cards']))} 张"
    )
    return said + (f"，{total['failed']} 次没读成" if total["failed"] else "")


def report(session: Session, doc: KbDoc) -> list[str]:
    """What a 成稿 wrote, for the command line: each card it wrote on, with where it hangs and how many
    statements, and each of its cases."""
    made = set((doc.stats or {}).get("cards") or [])
    rows = session.execute(
        select(KbNode, func.count())
        .join(KbPoint, KbPoint.node_id == KbNode.id)
        .join(KbDocPlace, KbDocPlace.point_id == KbPoint.id)
        .where(KbDocPlace.doc_id == doc.id)
        .group_by(KbNode.id)
        .order_by(KbNode.created_at)
    ).all()
    lines = [
        f"{'新卡' if node.name in made else '已有'}  {node.name}（{kb.CARD_KINDS.get(node.card_kind, '')}）{count} 条"
        f"  {' › '.join(kb.node_path(session, node))}"
        for node, count in rows
    ]
    for practice in session.execute(
        select(KbCase).where(KbCase.doc_id == doc.id).order_by(KbCase.published_at)
    ).scalars():
        branch = session.get(KbNode, practice.branch_id) if practice.branch_id else None
        when = practice.published_at.strftime("%Y-%m") if practice.published_at else "日期不详"
        lines.append(f"案例  {practice.team}：{practice.title}  {when}  {branch.name if branch else '未归位'}")
    return lines


def import_text(
    services: Any,
    session: Session,
    markdown: str,
    *,
    url: str = "",
    edition: str = "",
    dated_at: datetime | None = None,
    only: str = "",
    emit: Callable[..., None] | None = None,
) -> tuple[KbDoc, dict[str, Any]]:
    """Load a 成稿's text and have it read. What it wrote is kept on the 成稿 (``stats``); a chapter read again
    adds to what the whole reading wrote."""
    doc, sections = load(session, markdown, url=url, edition=edition, dated_at=dated_at, only=only)
    session.commit()
    total = read(services, session, doc, sections, only=only, emit=emit)
    total["chars"] = sum(len(section.text) for chunk in groups(sections, only=only) for section in chunk)
    before = (doc.stats or {}) if only else {}
    doc.stats = {
        **total,
        "requests": before.get("requests", 0) + total["requests"],
        "failed": before.get("failed", 0) + total["failed"],
        "points": before.get("points", 0) + total["points"],
        "merged": before.get("merged", 0) + total["merged"],
        "cases": before.get("cases", 0) + total["cases"],
        "cards": sorted({*before.get("cards", []), *total["cards"]}),
        "chars": before.get("chars", 0) + total["chars"],
    }
    session.commit()
    return doc, total


# -- a 成稿 on the pages ----------------------------------------------------------------------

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
            select(KbDocSection.doc_id, func.count())
            .where(KbDocSection.skipped == "")
            .group_by(KbDocSection.doc_id)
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
                "card": {"id": card.id, "name": card.name, "card_kind_label": kb.CARD_KINDS.get(card.card_kind, "")},
                "facet": kb.facet_label(point.facet, card),
                "stale": {"why": point.stale_why, "by": kb._item_ref(by)} if point.stale_by else None,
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

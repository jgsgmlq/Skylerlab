"""The daily brief: one conclusion to a line about what changed in the knowledge tree since the issue before,
under the headlines of what came in as 背景 (ADR 0009). A 成稿 the reader had read in since the issue before
is one line by rule: it is their own doing, not news, and its statements are not counted as changes (ADR 0010).

The scan collects first. What it found is judged and analysed, and the statements of the first-hand articles
go onto the tree. Only then is the brief written, from what the tree says changed and not from what the
scan's agent read. A target the model wrote no line for gets one from its first statement.

The article is written last, from the lines and the headlines (ADR 0011). It is what the page shows first;
the lines follow it as the list of what changed. Its facts are the lines', so its citations are checked
against the same numbers. An issue the model wrote no article for shows its lines alone."""

from __future__ import annotations

import json
import logging
import re
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.base.agent import SourceRegistry, citation_numbers, validate_citations
from app.base.llm import LLMError, thinking_option
from app.base.utils import iso, name_key, squash_ws, truncate
from app.knowledge import tree
from app.knowledge.nodes import CARD_KINDS, node_path
from app.models import Item, KbCase, KbDoc, KbDocPlace, KbNode, KbPoint, Run
from app.pipeline.prompts import ARTICLE_SYSTEM, BRIEF_SYSTEM, TITLE_SYSTEM
from app.serializers import item_card
from app.services import docs

logger = logging.getLogger(__name__)

# what is added to the system prompt of the second ask, when the article cited a line by its id or cited nothing
AGAIN = (
    "\n\n上一次的回答不对：把行的 id 写进了正文，或者一个引用编号都没写。"
    "正文里的方括号只能是材料给出的引用编号，id 只填进各节的 lines。请重写。"
)
# a line's id written where a citation belongs, as in 「[card:01…]」: the model is asked again
_AS_ID = re.compile(r"\s*\[\s*(?:card|case|stale|doc)\s*:[^\]]*\]")
# any other bracket that holds no number, a note copied out of the rules included: it comes out of the text
_AS_NOTE = re.compile(r"\s*\[(?!\s*\d)[^\]]*\]")
_TIGHT_PUNCT = re.compile(r"\s+([，。；：、！？）」])")

FIRST_ISSUE = timedelta(hours=36)  # what the first brief of all covers, there being no issue before it
POINTS_SHOWN = 3  # the statements a target shows the model
CARDS_SHOWN = 24
CASES_SHOWN = 12
STALE_SHOWN = 12
BACKGROUND = 12
# how much of the article is kept, so a model that runs on is cut and not shown whole
LEAD_CHARS = 400
SECTION_CHARS = 1500
CLOSING_CHARS = 600
TITLE_CHARS = 24
HEADLINE_CHARS = 40
SUMMARY_SHOWN = 160  # of a headline's abstract
# what the tree gained from the articles; a 成稿 read in (doc) is told apart from these
NEWS = ("card_new", "case", "card_updated", "stale")
KINDS = (*NEWS, "doc")
_KIND_LABEL = {"card_new": "新卡", "case": "实践案例", "card_updated": "更新的卡", "stale": "过时", "doc": "成稿"}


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
    for point_id, spots in tree.point_places(session, theirs).items():
        targets[f"stale:{point_id}"]["place"] = spots[0]
    return targets


def headlines(collected: list[Item], limit: int = BACKGROUND) -> list[Item]:
    """What came in as 背景: the most talked-about first, one entry per story. A story is one title and one
    address: the same page comes in twice under two titles, and under one address with and without its slash."""
    seen: set[str] = set()
    rows: list[Item] = []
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
        rows.append(item)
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
    what it leaves out, and everything in demo mode, is written from the first statement. The article is asked
    for after the lines, from them; demo mode has none, and an issue with neither lines nor headlines has
    nothing to write one from."""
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
        line = {"kind": target["kind"], "text": cleaned, "cites": valid, "items": items, **_ref(session, target)}
        line["id"] = _line_id(line["kind"], line)
        lines.append(line)
    lines += _doc_lines(session, since)
    background = headlines(collected)
    counts = {kind: sum(1 for line in lines if line["kind"] == kind) for kind in KINDS}
    counts["background"] = len(background)
    written = {
        "since": iso(since),
        "counts": counts,
        "lines": lines,
        "background": [item_card(item) for item in background],
        "cited": cited,
        "unknown_citations": sorted(set(unknown)),
        "article": None,
    }
    if (lines or background) and not services.is_demo:
        written["article"], more, missing = _article(services, registry, run.id, lines, background, emit)
        # the headlines are numbered for the article, after the lines' articles; only the article cites them
        cited += [item_id for item_id in more if item_id not in cited]
        written["unknown_citations"] = sorted({*written["unknown_citations"], *missing})
    if emit is not None:
        emit("status", f"简报：{preview(written)}", {"counts": counts})
    return written


def rewrite_articles(
    services: Any, session: Session, emit: Any = None, *, limit: int = 0, only: str = ""
) -> dict[str, int]:
    """The article of the daily issues that have none, newest first, at most ``limit`` of them. Each is written
    from the lines and the headlines the issue stored, with the numbers its sources had: a headline no line
    cites gets one after them. An issue that has an article written before there were headlines gets its
    headline alone. ``only`` names one issue, and its article is written again. An issue from before the lines
    (ADR 0009), and one of demo mode, has nothing to write an article from and is left alone. Returns how many
    articles were written, how many could not be, and how many headlines were added."""
    runs = session.execute(
        select(Run)
        .where(
            Run.type == "radar",
            Run.scope == "industry",
            Run.status == "completed",
            *([Run.id == only] if only else []),
        )
        .order_by(Run.finished_at.desc())
    ).scalars()
    counted = {"written": 0, "unwritten": 0, "titled": 0}
    for run in list(runs)[: limit if limit > 0 else None]:
        result = run.result or {}
        stored = result.get("brief")
        if (
            not isinstance(stored, dict)
            or not isinstance(stored.get("lines"), list)
            or result.get("mode") == "demo"
        ):
            continue
        if stored.get("article") and not only:
            if not stored["article"].get("title"):
                title = _headline_of(services, run.id, stored["article"], emit)
                if title:
                    run.result = {
                        **result,
                        "brief": {**stored, "article": {**stored["article"], "title": title}},
                    }
                    services.usage.settle_more(run)
                    counted["titled"] += 1
                    session.commit()
            continue
        # New rows throughout and nothing changed in place: a value changed where it was loaded compares equal
        # to it, and the column is then left out of the row's update.
        lines = [{**line, "id": line.get("id") or _line_id(line["kind"], line)} for line in stored["lines"]]
        registry = SourceRegistry.restored(result.get("sources") or [])
        rows = stored.get("background") or []
        background = [item for item in (session.get(Item, str(row.get("id") or "")) for row in rows) if item]
        article, cited, unknown = _article(services, registry, run.id, lines, background, emit)
        if article is None:
            counted["unwritten"] += 1
            continue
        had = list(result.get("cited") or [])
        run.result = {
            **result,
            "brief": {**stored, "lines": lines, "article": article},
            "sources": registry.to_list(),
            "cited": [*had, *(item_id for item_id in cited if item_id not in had)],
            "unknown_citations": sorted({*(result.get("unknown_citations") or []), *unknown}),
        }
        # the call is booked under the run: added onto what the scan had used, in place of replacing it
        services.usage.settle_more(run)
        counted["written"] += 1
        session.commit()
    return counted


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
        line = {
            "kind": "doc",
            "text": f"成稿《{doc.title}》{edition}读进了知识层：{said}。",
            "cites": [],
            "items": [],
            "card": None,
            "case": None,
            "point": None,
            "doc": {"id": doc.id, "title": doc.title, "url": doc.url, "edition": doc.edition},
        }
        line["id"] = _line_id(line["kind"], line)
        lines.append(line)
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
        data = services.analysis_llm.complete_json(BRIEF_SYSTEM, prompt,
            extra_body=thinking_option(services.settings.provider_key, False))
    said: dict[str, str] = {}
    rows = data.get("lines") if isinstance(data, dict) else None
    for row in rows or []:
        if not isinstance(row, dict):
            continue
        key, text = str(row.get("id") or ""), squash_ws(str(row.get("text") or ""))
        if key in targets and text:
            said[key] = text[:300]
    return said


def _article(
    services: Any,
    registry: SourceRegistry,
    run_id: str,
    lines: list[dict[str, Any]],
    background: list[Item],
    emit: Any,
) -> tuple[dict[str, Any] | None, list[str], list[int]]:
    """Ask for the article of one issue. Returns the article, the items it cites, and the numbers it used that
    nobody handed out. The article is None when the model could not write it: the page then shows the lines
    alone. The headlines are numbered here, after the lines' articles, for the closing to cite. An article that
    cites a line by its id, or cites nothing, is asked for once more."""
    headlines_ = [
        {
            "cite": registry.register(item),
            "title": item.title,
            "source": item.source_name or item.source_type,
            "date": item.published_at.strftime("%Y-%m-%d") if item.published_at else "",
            "summary": truncate(squash_ws(item.snippet), SUMMARY_SHOWN),
        }
        for item in background
    ]
    if emit is not None:
        emit("status", f"按 {len(lines)} 行结论写简报正文")
    prompt = "这一期的简报材料：\n" + json.dumps(
        {"lines": [_line_input(line) for line in lines], "background": headlines_}, ensure_ascii=False
    )
    try:
        article = _read_article(_say(services, run_id, prompt), lines)
        if article is not None and not _well_cited(article, lines):
            # A line without a number (a 成稿 read in) carries nothing but its id, and the model took the id for
            # a citation. It is told what went wrong and asked once more.
            logger.warning("article of run %s: cited by id or not at all; asked again", run_id)
            if emit is not None:
                emit("status", "正文的引用没有写成编号，再问一次")
            article = _read_article(_say(services, run_id, prompt, ARTICLE_SYSTEM + AGAIN), lines) or article
    except LLMError as exc:
        logger.warning("article of run %s: %s", run_id, exc)
        if emit is not None:
            emit("warn", f"简报的正文没有写成（{exc}），这一期只列出知识树上的变化")
        return None, [], []
    if article is None:
        if emit is not None:
            emit("warn", "简报的正文没有写成，这一期只列出知识树上的变化")
        return None, [], []
    # Brackets that hold no number come out, an id still there after the second ask included.
    for holder, key in _texts(article):
        holder[key] = _TIGHT_PUNCT.sub(r"\1", _AS_NOTE.sub("", holder[key]))
    if not _well_cited(article, lines):
        # Asked twice and still cited by id: the reader finds the citations on the lines below.
        if emit is not None:
            emit("warn", "正文里有引用没有写成编号，出处看下面的列表")
    cited: list[str] = []
    unknown: list[int] = []
    for holder, key in _texts(article):
        if not holder[key]:
            continue
        holder[key], valid, missing = validate_citations(holder[key], registry)
        unknown += missing
        cited += [ref.item_id for number in valid if (ref := registry.get(number)) is not None]
    return article, list(dict.fromkeys(cited)), unknown


def _say(services: Any, run_id: str, prompt: str, system: str = ARTICLE_SYSTEM) -> Any:
    """The model's answer to the article's prompt, as JSON. Raises ``LLMError``."""
    with services.usage.scope("radar", run_id):
        return services.analysis_llm.complete_json(system, prompt,
            extra_body=thinking_option(services.settings.provider_key, False))


def _texts(article: dict[str, Any]) -> list[tuple[dict[str, Any], str]]:
    """Where the article holds its prose: the lead, each section's text, the closing."""
    return [(article, "lead"), *((section, "text") for section in article["sections"]), (article, "closing")]


def _well_cited(article: dict[str, Any], lines: list[dict[str, Any]]) -> bool:
    """Whether the article can be shown as the model wrote it: no line cited by its id, and a number in it when
    the lines have numbers. Brackets that hold no number at all are not judged here; they come out anyway."""
    text = "\n".join(holder[key] for holder, key in _texts(article))
    numbered = any(citation_numbers(line["text"]) for line in lines)
    return not _AS_ID.search(text) and (not numbered or bool(citation_numbers(text)))


def _read_article(data: Any, lines: list[dict[str, Any]]) -> dict[str, Any] | None:
    """The article as the model wrote it, within the bounds: its paragraphs kept, a section's lines kept to the
    lines there are. None when it wrote nothing to show."""
    if not isinstance(data, dict):
        return None
    known = {line["id"] for line in lines}
    sections = []
    for row in data.get("sections") or []:
        text = _paragraphs(row.get("text"), SECTION_CHARS) if isinstance(row, dict) else ""
        if not text:
            continue
        wanted = row.get("lines") if isinstance(row.get("lines"), list) else []
        sections.append(
            {
                "title": truncate(squash_ws(str(row.get("title") or "")), TITLE_CHARS, ""),
                "text": text,
                "lines": list(dict.fromkeys(str(key) for key in wanted if str(key) in known)),
            }
        )
    article = {
        "title": _headline(data.get("title")),
        "lead": _paragraphs(data.get("lead"), LEAD_CHARS),
        "sections": sections,
        "closing": _paragraphs(data.get("closing"), CLOSING_CHARS),
    }
    return article if article["title"] or article["lead"] or sections or article["closing"] else None


def _headline(text: Any) -> str:
    """The title as the model wrote it: on one line, with nothing in brackets, within ``HEADLINE_CHARS``."""
    return truncate(_TIGHT_PUNCT.sub(r"\1", _AS_NOTE.sub("", squash_ws(str(text or "")))), HEADLINE_CHARS, "")


def _headline_of(services: Any, run_id: str, article: dict[str, Any], emit: Any) -> str:
    """The headline of an article written before there were headlines, asked for alone from its lead and the
    titles of its sections. Empty when the model gave none."""
    if emit is not None:
        emit("status", "为写好的正文补标题")
    prompt = "这一期的导语和小标题：\n" + json.dumps(
        {
            "lead": article.get("lead") or "",
            "sections": [section.get("title") or "" for section in article["sections"]],
        },
        ensure_ascii=False,
    )
    try:
        data = _say(services, run_id, prompt, TITLE_SYSTEM)
    except LLMError as exc:
        logger.warning("headline of run %s: %s", run_id, exc)
        return ""
    return _headline(data.get("title")) if isinstance(data, dict) else ""


def _paragraphs(text: Any, limit: int) -> str:
    """Model-written prose with the breaks between its paragraphs kept and each paragraph on one line."""
    kept = (squash_ws(part) for part in re.split(r"\n\s*\n", str(text or "")))
    return truncate("\n\n".join(part for part in kept if part), limit)


def _line_input(line: dict[str, Any]) -> dict[str, Any]:
    """A line as the article's model sees it: what it says, and what it is about."""
    kind, card, case = line["kind"], line.get("card"), line.get("case")
    block: dict[str, Any] = {"id": line["id"], "kind": _KIND_LABEL[kind], "text": line["text"]}
    if card is not None:
        block["card"] = card["name"]
        if kind != "stale":  # where it hangs; a 过时 line is about one statement of it
            block["path"] = " › ".join(card["path"])
    if case is not None:
        block.update(team=case["team"], case=case["title"])
    if line.get("doc") is not None:
        block["doc"] = line["doc"]["title"]
    return block


def _line_id(kind: str, line: dict[str, Any]) -> str:
    """What a line is about, as its target is keyed. A section of the article names the lines it draws from by it."""
    if kind == "case":
        return f"case:{line['case']['id']}"
    if kind == "stale":
        return f"stale:{line['point']['id']}"
    if kind == "doc":
        return f"doc:{line['doc']['id']}"
    return f"card:{line['card']['id']}"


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

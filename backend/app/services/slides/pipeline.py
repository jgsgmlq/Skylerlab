"""One slide of a deck: a question in, a page out.

The material comes from the knowledge base and, when a web search is switched on, from the web. The
pages read on the way are photographed for figures the page can show. The model then chooses the kind
of page and fills it from that material alone. Every citation is checked against what was really
retrieved, and the numbers of a chart or a table are looked up in the material, so the reader is told
which ones to check.
"""

from __future__ import annotations

import logging
import re
from pathlib import Path
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.base.agent import Cancelled, SourceRegistry
from app.base.events import Emitter, log_activity
from app.base.llm import LLMError
from app.base.preferences import get_preferences
from app.base.search import SearchQuery
from app.base.search.base import relevance_terms
from app.base.utils import host_of, iso, split_sentences, squash_ws, truncate, utcnow
from app.models import Deck, Item, ItemContent, Run, RunEvent, Slide
from app.prompts import SLIDE_PLAN_SYSTEM, SLIDE_SYSTEM
from app.services.ingest import ingest_hits, store_content
from app.services.knowledge import ItemFilter, query_items
from app.services.slides import capture, render, template
from app.services.slides import spec as content

logger = logging.getLogger(__name__)

KB_HITS = 8  # entries of the knowledge base handed to the model
WEB_HITS = 8  # results of the web search handed to the model
READ_PAGES = 4  # pages fetched for their text on the way
CAPTURE_PAGES = 3  # pages photographed for figures
EXCERPT_CHARS = 900  # of a page's text, the paragraphs that match the question best
EVIDENCE_CHARS = 16000  # all of it together, so one question never grows into a report
_SKIP_HOSTS = {
    "arxiv.org": "the abstract page holds no figure",
    "github.com": "the page is a file listing",
    "huggingface.co": "the page is a file listing",
    "x.com": "it refuses a browser that is not signed in",
    "twitter.com": "it refuses a browser that is not signed in",
    "youtube.com": "the page is a player",
    "www.youtube.com": "the page is a player",
    "reddit.com": "it refuses a browser that is not signed in",
}
_DEPTH_LABEL = {"snippet": "仅搜索摘要", "kb": "知识库条目", "fulltext": "已读全文"}
_CJK_RUN = re.compile(r"[\u4e00-\u9fff]{2,}")
_NOISE_LINE = re.compile(r"^\s*(#{1,6}\s|\||!\[|\[-?\d|https?://|<{1,2}|```)")


# -- decks and pages ----------------------------------------------------------------
def deck_dir(settings: Any, deck_id: str) -> Path:
    return settings.decks_dir / deck_id


def assets_dir(settings: Any, deck_id: str) -> Path:
    return deck_dir(settings, deck_id) / "assets"


def create_deck(session: Session, services: Any, *, data: bytes, filename: str, title: str = "") -> Deck:
    """Keep an uploaded template and start a deck on it."""
    meta = template.read_upload(data, filename)
    deck = Deck(
        title=squash_ws(title)[:200] or Path(filename or "").stem[:200], template_name=filename[:300], meta=meta
    )
    session.add(deck)
    session.flush()
    template.save_template(services.settings.decks_dir, deck.id, data)
    logger.info("deck %s takes its template from %s (%s, %s pages)", deck.id, filename, meta["ratio"], meta["pages"])
    log_activity(session, "slides", f"上传幻灯片模板：{filename[:80]}", {"deck_id": deck.id})
    session.commit()
    return deck


def next_position(session: Session, deck_id: str) -> int:
    highest = session.execute(select(func.max(Slide.position)).where(Slide.deck_id == deck_id)).scalar_one()
    return int(highest or 0) + 1


def request_slide(
    session: Session, deck: Deck, *, question: str, slide: Slide | None = None, instruction: str = ""
) -> tuple[Run, Slide]:
    """Queue the making of one page: the run that does the work and the page's row, which the deck shows
    while it waits. A page given is made again in its place, with ``instruction`` saying what to change."""
    question = squash_ws(question)
    if len(question) < 4:
        raise ValueError("请写下这一页要回答的问题")
    instruction = squash_ws(instruction)[:1000]
    if slide is None:
        slide = Slide(deck_id=deck.id, position=next_position(session, deck.id), question=question[:500])
    elif slide.deck_id != deck.id:
        raise LookupError("这一页不在这套幻灯片里")
    elif slide.status in ("queued", "running"):
        raise ValueError("这一页正在生成，等它完成或先取消")
    else:
        slide.question = question[:500]
    slide.status, slide.run_id, slide.instruction, slide.error = "queued", None, instruction, ""
    session.add(slide)
    session.flush()
    run = Run(
        type="slide",
        scope="",
        question=question[:1000],
        status="queued",
        params={"deck_id": deck.id, "slide_id": slide.id, "instruction": instruction},
    )
    session.add(run)
    session.flush()
    slide.run_id = run.id
    log_activity(
        session,
        "slides",
        f"{'重做' if instruction else '做'}一页幻灯片：{question[:80]}",
        {"run_id": run.id, "deck_id": deck.id},
    )
    session.commit()
    return run, slide


def start(services: Any, run: Run) -> None:
    services.jobs.submit(run.id, lambda cancel: execute(services, run.id, cancel))


def export_deck(services: Any, deck: Deck) -> Path:
    """Write the deck as one PowerPoint file: the template, its own pages if they are kept, then every
    finished page in order. Written afresh each time, so a page made again is taken as it is now."""
    directory = deck_dir(services.settings, deck.id)
    pages = [
        {
            "spec": slide.spec,
            "sources": slide.sources or [],
            "assets_dir": str(assets_dir(services.settings, deck.id)),
            "flags": slide.flags or [],
        }
        for slide in deck.slides
        if slide.status == "completed" and slide.spec
    ]
    return render.write_deck(
        directory / "template.pptx",
        deck.meta or {},
        pages,
        directory / "export.pptx",
        keep_template=deck.keep_template_slides,
    )


# -- the run ------------------------------------------------------------------------
def execute(services: Any, run_id: str, cancel: Any) -> None:
    session = services.db.session()
    try:
        run = session.get(Run, run_id)
        if run is None:
            return
        slide = session.get(Slide, (run.params or {}).get("slide_id"))
        deck = session.get(Deck, (run.params or {}).get("deck_id"))
        if slide is None or deck is None:
            _mark(services, session, run_id, "cancelled", "这一页或这套幻灯片已被删除")
            return
        if run.status == "cancelled" or (cancel is not None and cancel.is_set()):
            _mark(services, session, run_id, "cancelled", "已取消")
            return
        run.status, run.started_at, slide.status = "running", utcnow(), "running"
        session.commit()
        emit = Emitter(session, run_id)
        mode = "demo" if services.is_demo else "live"
        emit("status", f"开始做这一页：{run.question}", {"mode": mode})
        registry = SourceRegistry()

        queries = {"zh": [run.question], "en": []} if mode == "demo" else _plan(services, run, emit)
        known = _knowledge(session, run.question, queries, registry, emit)
        fresh = _web(services, session, run, queries, registry, emit, cancel) if mode == "live" else []
        material = _read(services, session, run, registry, [*known, *fresh], queries, emit, cancel)
        figures = _photograph(services, run, deck, registry, material, emit) if mode == "live" else {}
        title_max = 30 if deck.meta.get("width", 16) / max(deck.meta.get("height", 9), 1) >= 1.5 else 20
        if mode == "demo":
            raw = _demo(run, material)
            emit("status", "演示模式：由知识库摘要拼出一页要点，没有模型参与分析和写作")
        else:
            raw = _compose(services, run, deck, slide, material, figures, title_max, emit)
        if cancel is not None and cancel.is_set():
            raise Cancelled()
        page, problems = content.normalize(raw, figures=figures, registry=registry, title_max=title_max)
        missing = content.unverified_values(page, _evidence(material))
        for problem in problems:
            emit("warn", problem)
        flags = []
        if not page["citations"]:
            # the page names no source: name the material it was plainly written from, or say that none is named
            page["citations"] = _sources_of_text(page, material)
            if page["citations"]:
                emit("warn", f"这一页没有标注引用，按内容补上了来源：{slide_sources_label(page['citations'])}")
            else:
                flags.append("no_source")
                emit("warn", "这一页没有注明来源：内容可能不来自检索到的资料，讲之前请核对")
        if missing:
            flags.append("unverified_values")
            emit(
                "warn",
                f"图表或表格里有 {len(missing)} 个数值在检索到的资料里没有找到，请核对：{'、'.join(missing[:6])}",
            )

        cited = [registry.get(number) for number in page["citations"]]
        slide.spec = {**page, "demo": mode == "demo"}
        slide.sources = [ref.to_dict() for ref in cited if ref is not None]
        slide.flags = flags
        slide.status, slide.mode, slide.error = "completed", mode, ""
        run.result = {
            "slide_id": slide.id,
            "deck_id": deck.id,
            "sources": registry.to_list(),
            "validation": {"cited": len(slide.sources), "unverified_values": missing, "problems": problems},
            "mode": mode,
        }
        run.stats = {
            "mode": mode,
            "kind": page["kind"],
            "kb": len(known),
            "web": len(fresh),
            "read": sum(1 for entry in material if entry["fetched"]),
            "figures": len(figures),
        }
        services.usage.settle(run)
        run.status, run.finished_at = "completed", utcnow()
        log_activity(
            session, "slides", f"完成一页幻灯片：{run.question[:80]}", {"run_id": run.id, "kind": page["kind"]}
        )
        emit("done", f"这一页完成：{page['label']}，引用 {len(slide.sources)} 条资料")
        session.commit()
    except Cancelled:
        _mark(services, session, run_id, "cancelled", "用户取消了这一页")
    except Exception as exc:
        logger.exception("slide run %s failed", run_id)
        session.rollback()
        message = str(exc) if isinstance(exc, LLMError) else f"这一页没有做成（{exc.__class__.__name__}）"
        _mark(services, session, run_id, "failed", message)
    finally:
        session.close()


def _mark(services: Any, session: Session, run_id: str, status: str, message: str) -> None:
    """End a run that made no page, and say so on the page's row."""
    run = session.get(Run, run_id)
    if run is None:
        return
    slide = session.get(Slide, (run.params or {}).get("slide_id"))
    if slide is not None:
        # a page made again that failed keeps the version it had; one that never had any shows the failure
        slide.status = "completed" if slide.spec and status == "failed" else status
        slide.error = "" if status == "cancelled" or slide.status == "completed" else message
        if status == "cancelled" and not slide.spec:
            slide.error = ""
    services.usage.settle(run)
    run.status, run.error, run.finished_at = status, "" if status == "cancelled" else message, utcnow()
    last = (
        session.execute(select(RunEvent.seq).where(RunEvent.run_id == run_id).order_by(RunEvent.seq.desc()))
        .scalars()
        .first()
        or 0
    )
    session.add(
        RunEvent(run_id=run_id, seq=last + 1, kind="error" if status == "failed" else "status", message=message)
    )
    session.commit()


# -- steps --------------------------------------------------------------------------
def _plan(services: Any, run: Run, emit: Any) -> dict[str, list[str]]:
    """The queries to search with: the model's wording of the question, in Chinese and in English."""
    fallback = {"zh": [run.question], "en": []}
    try:
        with services.usage.scope("slide", run.id):
            planned = services.llm.complete_json(SLIDE_PLAN_SYSTEM, run.question)
    except LLMError as exc:
        emit("warn", f"检索词没有生成，按原问题检索（{exc}）")
        return fallback
    queries = {}
    for language in ("zh", "en"):
        values = planned.get(language) if isinstance(planned, dict) else None
        queries[language] = [
            squash_ws(str(value))[:120]
            for value in (values if isinstance(values, list) else [])
            if squash_ws(str(value))
        ][:2]
    emit("status", "定下检索词：" + "；".join([*queries["zh"], *queries["en"]]) or run.question)
    return {"zh": queries["zh"] or fallback["zh"], "en": queries["en"]}


def _knowledge(
    session: Session, question: str, queries: dict[str, list[str]], registry: SourceRegistry, emit: Any
) -> list[Item]:
    """What the knowledge base holds on the question. The keyword match is asked for each word of
    the question and of the planned queries on its own: a question put to it whole has to be matched
    word for word, and finds nothing. The entries found are pooled and ranked by how many of the
    words that few entries share each one has in its title, analysis and summary."""
    pieces = _terms(question, queries)
    pool: dict[str, Item] = {}
    for piece in pieces:
        items, _total = query_items(session, ItemFilter(q=piece, page_size=40, sort="attention"))
        for item in items:
            if item.id not in pool and item.status != "ignored":
                pool[item.id] = item
    common = _common_words(pool.values(), pieces)

    def rank(item: Item) -> int:
        return _relevance(item, queries, question, skip=common)

    ranked = sorted(pool.values(), key=lambda item: (rank(item), item.attention_score), reverse=True)
    # entries far below the best one only share a common word with the question
    cut = max(3, int(0.3 * rank(ranked[0]))) if ranked else 3
    hits = [item for item in ranked if rank(item) >= cut][: KB_HITS + 2]
    for item in hits:
        registry.register(item, "fulltext" if item.content_status == "fulltext" else "kb")
    emit(
        "kb",
        f"知识库里有 {len(hits)} 条相关资料",
        {"items": [item.id for item in hits], "queries": [question, *queries["zh"]]},
    )
    return hits


def _web(
    services: Any,
    session: Session,
    run: Run,
    queries: dict[str, list[str]],
    registry: SourceRegistry,
    emit: Any,
    cancel: Any,
) -> list[Item]:
    """Search the web with the planned queries; everything found goes into the knowledge base."""
    enabled = get_preferences(session).get("enabled_providers") or None
    if not services.search.usable("web", enabled):
        emit("warn", "联网检索未启用：偏好设置里没有可用的网页搜索源，这一页只依据知识库")
        return []
    found: dict[str, Item] = {}
    for query in [*queries["zh"][:1], *queries["en"][:1]]:
        if cancel is not None and cancel.is_set():
            raise Cancelled()
        try:
            outcome = services.search.search_multi("web", SearchQuery(query=query, max_results=WEB_HITS), enabled)
            result = ingest_hits(session, outcome.hits, run_id=run.id, query=query)
            session.commit()
        except Exception as exc:  # a failing source is reported and the page goes on with what it has
            emit("warn", f"网页检索失败（{exc.__class__.__name__}）", {"query": query})
            continue
        for item in result.items:
            found.setdefault(item.id, item)
        emit(
            "search",
            f"网页检索「{truncate(query, 60)}」",
            {"kind": "web", "query": query, "providers": outcome.status, **result.counts},
        )
        if outcome.errors and not result.items:
            emit("warn", f"网页搜索没有返回结果：{truncate(outcome.errors, 160)}", {"query": query})
    hits = sorted(found.values(), key=lambda item: _relevance(item, queries), reverse=True)[:WEB_HITS]
    for item in hits:
        registry.register(item, "snippet")
    return hits


def _read(
    services: Any,
    session: Session,
    run: Run,
    registry: SourceRegistry,
    items: list[Item],
    queries: dict[str, list[str]],
    emit: Any,
    cancel: Any,
) -> list[dict[str, Any]]:
    """What each source says: its stored analysis, its text (fetched where there is none left to read),
    and the paragraphs that match the question best. The most relevant sources come first."""
    terms = _terms(run.question, queries)
    ordered = sorted(
        {item.id: item for item in items}.values(),
        key=lambda item: _relevance(item, queries, run.question),
        reverse=True,
    )
    material: list[dict[str, Any]] = []
    budget = READ_PAGES
    for item in ordered:
        if cancel is not None and cancel.is_set():
            raise Cancelled()
        stored = session.get(ItemContent, item.id)
        fetched = False
        if (stored is None or not stored.text) and budget > 0 and services.fetcher.is_allowed(item.url):
            budget -= 1
            page = services.fetcher.fetch(item.url, max_chars=24000)
            if page.status == "failed":
                emit("warn", f"读取失败：{truncate(item.title, 60)}", {"url": item.url, "error": page.error})
            else:
                stored = store_content(session, item, page)
                session.commit()
                fetched = True
                registry.register(item, "fulltext" if page.fulltext else "snippet")
                emit(
                    "read",
                    f"{'阅读全文' if page.fulltext else '读取（仅部分内容）'}：{truncate(item.title, 60)}",
                    {"url": item.url, "chars": len(stored.text)},
                )
        analysis = item.analysis.data if item.analysis is not None else {}
        facts: list[str] = []
        if analysis.get("summary"):
            facts.append(str(analysis["summary"]))
        facts += [str(point) for point in (analysis.get("key_points") or [])[:4]]
        facts += [str(fact) for fact in ((analysis.get("evidence") or {}).get("facts") or [])[:4]]
        text = (stored.text if stored is not None else "") or item.snippet or ""
        material.append(
            {
                "item": item,
                "cite": registry.register(item, "fulltext" if len(text) >= 800 else "kb"),
                "title": item.title,
                "url": item.url,
                "source": item.source_name or item.source_type,
                "date": iso(item.published_at),
                "facts": facts,
                "text": text,
                "fetched": fetched,
            }
        )
    left = EVIDENCE_CHARS
    for index, entry in enumerate(material):
        entry["excerpt"] = _excerpt(entry["text"], terms, min(EXCERPT_CHARS, left) if index < 8 else 0)
        left -= len(entry["excerpt"])
    return material


def _photograph(
    services: Any, run: Run, deck: Deck, registry: SourceRegistry, material: list[dict[str, Any]], emit: Any
) -> dict[str, dict[str, Any]]:
    """Figures of the sources that have something to show, numbered for the model to choose from."""
    chrome = services.settings.chrome_binary
    if chrome is None:
        emit("warn", "没有找到可以截图的浏览器，这一页不带网页截图")
        return {}
    pages = []
    for entry in material:
        url = entry["url"]
        host = host_of(url)
        if len(pages) >= CAPTURE_PAGES:
            break
        if not url or not services.fetcher.is_allowed(url) or url.lower().split("?")[0].endswith(".pdf"):
            continue
        if host in _SKIP_HOSTS:
            continue
        pages.append(entry)
    if not pages:
        emit("status", "来源网页里没有适合截图的页面")
        return {}
    emit(
        "status",
        f"正在从 {len(pages)} 个来源网页截取图表…",
        {"pages": [truncate(entry["title"], 60) for entry in pages]},
    )
    directory = assets_dir(services.settings, deck.id)
    try:
        shots = capture.capture_pages(
            [(entry["url"], f"{run.id[-8:]}-{index + 1}-") for index, entry in enumerate(pages)],
            directory,
            chrome=chrome,
            user_agent=services.settings.http_user_agent,
            timeout=services.settings.capture_timeout,
        )
    except Exception as exc:
        emit("warn", f"网页截图没有完成（{exc}）")
        return {}
    figures: dict[str, dict[str, Any]] = {}
    for entry in pages:
        found = shots.get(entry["url"]) or []
        for shot in found:
            figures[f"F{len(figures) + 1}"] = {
                **shot,
                "cite": entry["cite"],
                "url": entry["url"],
                "title": entry["title"],
            }
        if found:
            emit(
                "capture",
                f"截取 {len(found)} 张图：{truncate(entry['title'], 60)}",
                {"url": entry["url"], "figures": [shot["file"] for shot in found]},
            )
        else:
            emit("warn", f"没有截到可用的图：{truncate(entry['title'], 60)}", {"url": entry["url"]})
    return figures


def _compose(
    services: Any,
    run: Run,
    deck: Deck,
    slide: Slide,
    material: list[dict[str, Any]],
    figures: dict[str, dict[str, Any]],
    title_max: int,
    emit: Any,
) -> Any:
    emit("status", f"正在写这一页，依据 {len(material)} 条资料、{len(figures)} 张截图…")
    with services.usage.scope("slide", run.id):
        return services.llm.complete_json(SLIDE_SYSTEM, _brief(run, deck, slide, material, figures, title_max))


def _demo(run: Run, material: list[dict[str, Any]]) -> dict[str, Any]:
    """A page without a model: the first finding of the most relevant entries, as points. It says so."""
    points, citations = [], []
    for entry in material[:3]:
        summary = entry["facts"][0] if entry["facts"] else entry["excerpt"] or entry["text"]
        first = split_sentences(summary, 1)[0] if summary else entry["title"]
        points.append(truncate(f"{first} [{entry['cite']}]", content.LIMITS["point"]))
        citations.append(entry["cite"])
    return {
        "kind": "bullets",
        "title": truncate(run.question, content.LIMITS["title"]),
        "takeaway": "演示模式：下面是知识库里相关资料的摘要，没有经过模型分析。",
        "points": points,
        "notes": "演示模式下，这一页由程序从知识库摘要里拼出，没有模型参与选择版式和写作。",
    }


# -- text ---------------------------------------------------------------------------
def _brief(
    run: Run,
    deck: Deck,
    slide: Slide,
    material: list[dict[str, Any]],
    figures: dict[str, dict[str, Any]],
    title_max: int,
) -> str:
    instruction = (run.params or {}).get("instruction") or ""
    lines = [f"【问题】{run.question}"]
    if instruction and slide.spec:
        lines += [
            f"【修改意见】{instruction}",
            f"【上一版】按修改意见调整，没提到的部分可以保留：{truncate(_json(slide.spec), 1200)}",
        ]
    elif instruction:
        lines += [f"【要求】{instruction}"]
    lines += [
        f"【版面】{deck.meta.get('ratio') or '16:9'}，标题不超过 {title_max} 个字。",
        f"【今天】{utcnow():%Y-%m-%d}",
        "",
        "【资料】编号用于引用",
    ]
    for entry in material:
        depth = _DEPTH_LABEL.get(entry["cite"] and _depth_of(entry), "知识库条目")
        lines.append(
            f"[{entry['cite']}] {entry['title']} — {entry['source']} · "
            f"{entry['date'][:10] if entry['date'] else '时间未知'} · {depth}"
        )
        lines += [f"    {truncate(fact, 240)}" for fact in entry["facts"][:7]]
        if entry["excerpt"]:
            lines.append(f"    原文节选：{entry['excerpt']}")
    if figures:
        lines += ["", "【可用截图】只能从中选，引用时写 id"]
        for identifier, figure in figures.items():
            shown = figure["caption"] or {"figure": "图", "image": "图片", "table": "表格", "diagram": "图表"}.get(
                figure["kind"], "图"
            )
            lines.append(
                f"{identifier} 来自 [{figure['cite']}]《{truncate(figure['title'], 40)}》："
                f"{truncate(shown, 120)}（{figure['width']}×{figure['height']}）"
            )
    else:
        lines += ["", "【可用截图】无"]
    return "\n".join(lines)


def _depth_of(entry: dict[str, Any]) -> str:
    return "fulltext" if len(entry["text"]) >= 800 else "kb"


def slide_sources_label(numbers: list[int]) -> str:
    return "、".join(f"[{number}]" for number in numbers)


def _sources_of_text(page: dict[str, Any], material: list[dict[str, Any]], want: int = 3) -> list[int]:
    """The entries a page was plainly written from: those whose title and excerpt share the most words
    with the page's text. Only Latin words of some length and runs of four Chinese characters are
    counted, so a shared stop word does not make a source."""
    text = " ".join(
        str(part).lower()
        for part in [page.get("title"), page.get("takeaway"), page.get("notes"), *page.get("points", [])]
    )
    page_words = set(re.findall(r"[a-z][a-z0-9_-]{3,}", text))
    page_grams = {run[i : i + 4] for run in re.findall(r"[\u4e00-\u9fff]{4,}", text) for i in range(len(run) - 3)}
    scored = []
    for entry in material:
        body = f"{entry['title']} {entry['excerpt'][:600]}".lower()
        words = set(re.findall(r"[a-z][a-z0-9_-]{3,}", body)) & page_words
        grams = sum(1 for gram in page_grams if gram in body)
        score = 2 * len(words) + min(grams, 6)
        if score >= 3:
            scored.append((score, entry["cite"]))
    return [cite for _score, cite in sorted(scored, reverse=True)[:want]]


def _evidence(material: list[dict[str, Any]]) -> str:
    """All the text the model was given, for looking its numbers up in."""
    return "\n".join(f"{entry['title']}\n{'\n'.join(entry['facts'])}\n{entry['excerpt']}" for entry in material)


def _json(value: Any) -> str:
    import json

    return json.dumps(value, ensure_ascii=False, default=str)


# words that ask the question rather than name what it is about
_FILLER = {
    "怎么",
    "怎样",
    "什么",
    "哪些",
    "哪几",
    "多少",
    "如何",
    "为什么",
    "是否",
    "应该",
    "可以",
    "我们",
    "他们",
    "一个",
    "一些",
    "这个",
    "那个",
    "就是",
    "进行",
    "介绍",
    "讲讲",
}


def _terms(question: str, queries: dict[str, list[str]]) -> list[str]:
    """Latin words and two-character pieces of Chinese, from the question and the planned queries.
    A single Chinese character is left out: it matches too much to say anything."""
    terms = relevance_terms(" ".join([question, *queries["zh"], *queries["en"]]))
    pieces: list[str] = []
    for term in terms:
        if _CJK_RUN.fullmatch(term):
            pieces += [term[i : i + 2] for i in range(len(term) - 1)] if len(term) > 2 else [term]
        else:
            pieces.append(term)
    return [piece for piece in dict.fromkeys(pieces) if len(piece) >= 2 and piece not in _FILLER]


def _item_words(item: Item) -> tuple[str, str, str]:
    """An entry's title, the summary of its stored analysis and its snippet, lower-cased."""
    analysis = item.analysis.data if item.analysis is not None else {}
    notes = " ".join(
        [str(analysis.get("summary") or ""), *(str(point) for point in analysis.get("key_points") or [])]
    ).lower()
    return item.title.lower(), notes, (item.snippet or "").lower()


def _common_words(items: Any, pieces: list[str]) -> set[str]:
    """The words that many of the entries share; they say nothing about the question."""
    texts = [" ".join(_item_words(item)) for item in items]
    limit = max(6, len(texts) // 8)
    return {piece for piece in pieces if sum(1 for text in texts if piece in text) > limit}


def _relevance(item: Item, queries: dict[str, list[str]], question: str = "", *, skip: Any = ()) -> int:
    """How much an entry speaks of the question and the planned queries: a whole query in the title
    counts most, then its words in the title, in the stored analysis and in the summary. Words in
    `skip` are not counted."""
    title, notes, summary = _item_words(item)
    whole = [query.lower() for query in [question, *queries["zh"], *queries["en"]] if query]
    pieces = [piece for piece in _terms(question, queries) if piece not in skip]
    return (
        6 * sum(1 for query in whole if query in title)
        + 4 * sum(1 for piece in pieces if piece in title)
        + 2 * sum(1 for piece in pieces if piece in notes)
        + sum(1 for piece in pieces if piece in summary)
    )


def _excerpt(text: str, terms: list[str], limit: int) -> str:
    """The paragraphs that speak to the question, in the order they were written."""
    if not text or limit <= 0:
        return ""
    paragraphs = [squash_ws(part) for part in re.split(r"\n+", text)]
    paragraphs = [part for part in paragraphs if len(part) >= 24 and not _NOISE_LINE.match(part)]
    if not paragraphs:
        return truncate(squash_ws(text), limit)

    def score(part: str) -> int:
        lowered = part.lower()
        return (
            sum(3 for term in terms if term.lower() in lowered[:160])
            + sum(1 for term in terms if term.lower() in lowered)
            + (1 if re.search(r"\d", part) else 0)
        )

    ranked = sorted(range(len(paragraphs)), key=lambda index: score(paragraphs[index]), reverse=True)
    chosen, used = [], 0
    for index in ranked:
        length = len(paragraphs[index])
        if used + length > limit:
            continue
        chosen.append(index)
        used += length
        if used > limit * 0.7:
            break
    if not chosen:
        return truncate(paragraphs[0], limit)
    return "\n".join(truncate(paragraphs[index], 600) for index in sorted(chosen))


def retry_slide(services: Any, session: Session, old: Run) -> Run:
    """Make the page again in its place, with the same question and instruction (``base.jobs.retry``)."""
    params = old.params or {}
    deck = session.get(Deck, params.get("deck_id") or "")
    slide = session.get(Slide, params.get("slide_id") or "") if deck is not None else None
    if deck is None or slide is None:
        raise LookupError("这一页所在的演示不在了")
    new, _ = request_slide(
        session, deck, question=old.question, slide=slide, instruction=params.get("instruction", "")
    )
    start(services, new)
    return new

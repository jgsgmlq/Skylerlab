"""Per-item analysis. Strategy is the agent's job; this module makes sure every saved item gets
the same structured, source-grounded assessment, whichever path brought it in."""

from __future__ import annotations

import contextvars
import json
import logging
import re
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.llm import LLMError
from app.models import Item, ItemAnalysis, ItemContent, ItemRelation, Topic, item_topics
from app.prompts import ANALYSIS_SYSTEM
from app.services.ingest import PRIMARY_RANK
from app.services.knowledge import match_topic
from app.services.preferences import affinity_map, get_preferences
from app.services.ranking import update_attention
from app.utils import clamp, iso, squash_ws, truncate, utcnow

logger = logging.getLogger(__name__)

KINDS = (
    "model_release",
    "product",
    "paper",
    "repo",
    "model",
    "engineering_practice",
    "benchmark",
    "opinion",
    "business",
    "other",
)
SOURCE_NATURES = ("official", "research", "engineering", "opinion", "community", "marketing_mixed")
FLAGS = ("marketing_claim", "rumor", "unverified_benchmark", "snippet_only")
MAX_NEW_TOPICS_PER_BATCH = 2


@dataclass
class AnalysisOutcome:
    done: list[str] = field(default_factory=list)
    failed: list[str] = field(default_factory=list)
    new_topics: list[str] = field(default_factory=list)
    knowledge: dict[str, Any] = field(default_factory=dict)  # what the extraction wrote onto the cards
    tidy: dict[str, Any] = field(default_factory=dict)  # what the round of tidying did to the tree afterwards
    refused: int = 0  # papers and repositories the signal kept out of this analysis
    text: dict[str, Any] = field(default_factory=dict)  # pages read before the extraction


# -- normalisation of model output ----------------------------------------------
def coerce_level(value: Any) -> int | None:
    """Levels are 1–5; anything else (including "null", 0, prose without a digit) becomes ``None``."""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, dict):
        return coerce_level(value.get("level"))
    if isinstance(value, (int, float)):
        return None if value <= 0 else int(clamp(value, 1, 5))
    text = str(value).strip().lower()
    if text in ("", "null", "none", "n/a", "unknown", "未知"):
        return None
    match = re.search(r"[1-5]", text)
    return int(match.group()) if match else None


def as_list(value: Any, limit: int = 6, max_len: int = 300) -> list[str]:
    if value is None:
        return []
    entries = value if isinstance(value, list) else (list(value.values()) if isinstance(value, dict) else [value])
    cleaned = [truncate(text, max_len) for text in (squash_ws(str(entry)) for entry in entries) if text]
    return cleaned[:limit]


def _enum(value: Any, allowed: tuple[str, ...], default: str) -> str:
    text = squash_ws(str(value or "")).lower().replace("-", "_").replace(" ", "_")
    return text if text in allowed else default


def _text(value: Any, max_len: int) -> str:
    return truncate(squash_ws(str(value or "")), max_len)


def normalize_entry(raw: dict[str, Any]) -> dict[str, Any]:
    """Canonical analysis record; tolerant to the shapes different models produce."""
    popularity, technical, relevance = (raw.get(key) or {} for key in ("popularity", "technical", "relevance"))
    evidence = raw.get("evidence") if isinstance(raw.get("evidence"), dict) else {}
    topics = []
    for entry in raw.get("topics") or []:
        if isinstance(entry, str):
            topics.append({"name": entry, "new": False, "reason": ""})
        elif isinstance(entry, dict) and entry.get("name"):
            topics.append(
                {
                    "name": _text(entry.get("name"), 80),
                    "new": bool(entry.get("new")),
                    "reason": _text(entry.get("reason"), 300),
                }
            )
    relations = [
        {"item_id": str(entry.get("item_id")), "reason": _text(entry.get("reason"), 300)}
        for entry in raw.get("relations") or []
        if isinstance(entry, dict) and entry.get("item_id")
    ]
    return {
        "title_zh": _text(raw.get("title_zh"), 300),
        "summary": _text(raw.get("summary"), 900),
        "kind": _enum(raw.get("kind"), KINDS, "other"),
        "source_nature": _enum(raw.get("source_nature"), SOURCE_NATURES, "community"),
        "key_points": as_list(raw.get("key_points"), 6, 300),
        "evidence": {key: as_list(evidence.get(key), 8, 400) for key in ("facts", "opinions", "community")},
        "popularity": {
            "level": coerce_level(popularity.get("level")),
            "evidence": _text(popularity.get("evidence"), 500),
        },
        "technical": {
            "level": coerce_level(technical.get("level")),
            "rationale": _text(technical.get("rationale"), 500),
        },
        "relevance": {"level": coerce_level(relevance.get("level")), "reason": _text(relevance.get("reason"), 300)},
        "ai_analysis": _text(raw.get("ai_analysis"), 1500),
        "flags": [flag for flag in as_list(raw.get("flags"), 6, 40) if flag in FLAGS],
        "follow_ups": as_list(raw.get("follow_ups"), 6, 300),
        "topics": topics[:6],
        "relations": relations[:6],
        "confidence": _enum(raw.get("confidence"), ("high", "medium", "low"), "medium"),
    }


# -- material --------------------------------------------------------------------
def material_for(item: Item, content: ItemContent | None, text_limit: int) -> tuple[str, str]:
    """``(what we actually have, text)``. Never presents a snippet as the full text."""
    if content is not None and content.status in ("ok", "partial") and len(content.text) >= 800:
        return f"正文节选（共 {len(content.text)} 字，以下为开头部分）", truncate(content.text, text_limit)
    return "仅搜索摘要", truncate(item.snippet, min(text_limit, 1500))


def _signals(item: Item) -> dict[str, Any]:
    signals = {key: value for key, value in (item.extra or {}).items() if isinstance(value, (int, float))}
    signals["seen_in_sources"] = item.mention_count
    if item.extra.get("primary_category"):
        signals["arxiv_category"] = item.extra["primary_category"]
    return signals


def _focus_text(session: Session, prefs: dict) -> str:
    topics = []
    if prefs["focus_topic_ids"]:
        topics = [
            topic.name
            for topic in session.execute(select(Topic).where(Topic.id.in_(prefs["focus_topic_ids"]))).scalars()
        ]
    focus = "、".join(topics) if topics else "AI 整体技术趋势与 Agent 深度技术（未收窄关注范围）"
    return f"研究方向：{focus}。重点追踪：{'、'.join(prefs['tracked_entities'][:20]) or '未指定'}"


# -- writing results -------------------------------------------------------------
def _write(item: Item, data: dict[str, Any], *, analyzer: str, model: str) -> None:
    record = item.analysis or ItemAnalysis(item_id=item.id)
    record.analyzer, record.model, record.data = analyzer, model, data
    if item.analysis is None:
        item.analysis = record
    item.analysis_status = "done"
    item.analyzer = f"{analyzer}:{model}" if model else analyzer
    item.analyzed_at = utcnow()
    if data["kind"] != "other" or item.kind in ("", "other"):
        item.kind = data["kind"]
    item.tech_level = data["technical"]["level"]
    item.pop_level = data["popularity"]["level"]
    item.relevance_level = data["relevance"]["level"]


def apply_topics(
    session: Session, item: Item, topics: list[dict[str, Any]], budget: dict[str, int], outcome: AnalysisOutcome
) -> None:
    """Re-link the item's AI-assigned topics. A genuinely new direction may create a topic, but
    only when the model says so explicitly and only a few times per batch."""
    session.execute(item_topics.delete().where(item_topics.c.item_id == item.id, item_topics.c.origin == "ai"))
    for proposed in topics:
        name = proposed["name"]
        topic = match_topic(session, name)
        if topic is None and proposed.get("new") and budget["left"] > 0:
            topic = Topic(
                name=name,
                name_en=name if name.isascii() else "",
                origin="ai",
                status="proposed",
                description=proposed.get("reason") or "由 AI 分析提议新增，待确认",
            )
            session.add(topic)
            session.flush()
            budget["left"] -= 1
            outcome.new_topics.append(name)
        if topic is not None:
            session.execute(
                item_topics.insert().values(
                    item_id=item.id, topic_id=topic.id, confidence=0.8, origin="ai", reason=proposed.get("reason", "")
                )
            )
    session.flush()
    session.expire(item, ["topics"])  # the rows were written with Core statements


def apply_relations(session: Session, item: Item, relations: list[dict[str, Any]]) -> None:
    for relation in relations:
        target_id = relation["item_id"]
        if target_id == item.id or session.get(Item, target_id) is None:
            continue
        try:
            with session.begin_nested():  # a duplicate link must not undo the batch's pending work
                session.add(
                    ItemRelation(from_item_id=item.id, to_item_id=target_id, kind="ai", reason=relation["reason"])
                )
        except IntegrityError:
            pass


# -- entry points ------------------------------------------------------------------
def analyze_items(
    services: Any,
    session: Session,
    items: list[Item],
    *,
    emit: Callable[..., None] | None = None,
    force: bool = False,
    text_limit: int = 1800,
    run_id: str | None = None,
) -> AnalysisOutcome:
    """Analyze items that are not analyzed yet (demo mode: labelled rules; otherwise the model).

    With a model the batches are requested at the same time. One batch takes minutes, and accounts allow
    several concurrent requests, so this is what keeps a scan from waiting a quarter of an hour on analysis.
    ``run_id`` books the model calls to the run that collected the items."""
    outcome = AnalysisOutcome()
    todo = [item for item in items if force or item.analysis_status != "done"]
    if not todo:
        return outcome
    prefs = get_preferences(session)
    analyzer = "demo" if services.is_demo else "llm"
    model = "" if services.is_demo else str(services.analysis_llm.describe().get("model") or "")
    batch_size = max(1, services.settings.analysis_batch_size)
    batches = [todo[start : start + batch_size] for start in range(0, len(todo), batch_size)]
    if emit:
        emit(
            "analysis",
            f"分析 {len(todo)} 条，分 {len(batches)} 批同时进行"
            if len(batches) > 1
            else f"分析条目 1–{len(todo)}（共 {len(todo)} 条）",
        )
    # Prompts are built here. Only the requests run in the threads, because a session is not safe to share.
    prompts = [None if services.is_demo else _batch_prompt(session, batch, prefs, text_limit) for batch in batches]

    def analyse(batch: list[Item], prompt: str | None) -> dict[str, dict]:
        if prompt is None:
            from app.services import demo  # here: demo reads this module's normaliser, so one of them waits

            return {item.id: demo.analyze_item(item) for item in batch}
        return _entries(services.analysis_llm.complete_json(ANALYSIS_SYSTEM, prompt))

    # What the run collected and proposed so far is written before the model is asked. The calls take minutes, and
    # while one connection holds its write, neither another run nor a request from the page can write. Each item's
    # analysis is committed as it comes in, for the same reason.
    session.commit()
    workers = 1 if services.is_demo else min(services.settings.analysis_workers, len(batches))
    with (
        services.usage.scope("analysis", run_id),
        ThreadPoolExecutor(max_workers=workers, thread_name_prefix="hub-analysis") as pool,
    ):
        # A pool thread starts with an empty context, so the scope is copied in for these calls to be booked.
        queued = [
            (batch, pool.submit(contextvars.copy_context().run, analyse, batch, prompt))
            for batch, prompt in zip(batches, prompts, strict=True)
        ]
        for batch, future in queued:
            try:
                results = future.result()
            except LLMError as exc:
                logger.warning("analysis failed: %s", exc)
                for item in batch:
                    item.analysis_status = "failed"
                    outcome.failed.append(item.id)
                if emit:
                    emit("warn", f"条目分析失败：{exc}")
                session.commit()
                continue

            budget = {"left": MAX_NEW_TOPICS_PER_BATCH}
            proposed = len(outcome.new_topics)
            for item in batch:
                raw = results.get(item.id)
                if not isinstance(raw, dict):
                    item.analysis_status = "failed"
                    outcome.failed.append(item.id)
                    continue
                data = normalize_entry(raw)
                stored = _store(
                    session, item, data, analyzer=analyzer, model=model, force=force, budget=budget, outcome=outcome
                )
                if stored:
                    outcome.done.append(item.id)
            # What is left of the batch (an item the model left out) is written with the batch before it.
            session.commit()
            if len(outcome.new_topics) > proposed and emit:  # only the batch that added one announces it
                emit("proposal", f"AI 建议新增技术分类：{'、'.join(outcome.new_topics)}")

    update_attention(session, todo, prefs["weights"], prefs["half_life_days"], affinity_map(session))
    session.flush()
    return outcome


def _store(
    session: Session,
    item: Item,
    data: dict[str, Any],
    *,
    analyzer: str,
    model: str,
    force: bool,
    budget: dict[str, int],
    outcome: AnalysisOutcome,
) -> bool:
    """Write one item's analysis and commit it. Returns whether this analysis is the one that stands.

    An answer from the model takes minutes, and two runs started together collect the same items. By the time the
    answer comes back, another run may have analysed the item, while this session still holds the row as it read
    it earlier. So the row is read again here. Should the other run write it in the moment between that read and
    this write, the database refuses the second analysis of one item, and the other run's stands.
    """
    proposed = len(outcome.new_topics)
    new_topics = budget["left"]
    session.refresh(item)
    if item.analysis_status == "done" and not force:
        return False
    try:
        _write(item, data, analyzer=analyzer, model=model)
        apply_topics(session, item, data["topics"], budget, outcome)
        apply_relations(session, item, data["relations"])
        session.commit()
    except IntegrityError:
        session.rollback()
        del outcome.new_topics[proposed:]
        budget["left"] = new_topics
        logger.info("item %s was analysed by another run meanwhile; that analysis stands", item.id)
        return False
    return True


def analyze_collected(
    services: Any,
    session: Session,
    item_ids: list[str],
    *,
    emit: Callable[..., None] | None = None,
    prioritize: list[str] | None = None,
    run_id: str | None = None,
) -> AnalysisOutcome:
    """Analyze what a run collected. Rule-based analysis is free, so demo mode covers everything;
    model analysis is capped per run, most first-hand and most cited items first.

    Everything collected is judged first (services/kb.py): an item about neither 搭建 nor 测评 stays with its
    title and snippet. A paper or repository the signal keeps out stays there too (services/signal.py), and
    takes no slot. What was analysed and is first-hand has its page read when it holds nothing but a snippet,
    then yields its points to the cards, and one round of tidying follows on the tree (``kb.tidy``)."""
    from app.services import kb, signal

    items = list(session.execute(select(Item).where(Item.id.in_(item_ids))).scalars())
    kb.judge_items(services, session, items, emit=emit, run_id=run_id)
    pending = [item for item in items if item.analysis_status != "done" and item.focus in kb.FOCUS]
    outcome = AnalysisOutcome()
    left, limit, refused = 0, 0, 0
    if not services.is_demo:
        prefs = get_preferences(session)
        # The gate: too few citations or stars, and no wanted team behind it, and the source waits in the library
        # until its number rises.
        let_in = signal.check(services, session, pending, prefs, emit=emit)
        refused = outcome.refused = len(pending) - len(let_in)
        pending = let_in
    if pending:
        if not services.is_demo:
            limit = prefs["max_items_per_scan"]
            rank = {item_id: index for index, item_id in enumerate(prioritize or [])}
            pending.sort(
                key=lambda item: (
                    rank.get(item.id, len(rank)),
                    0 if item.first_hand else 1,
                    PRIMARY_RANK.get(item.source_type, 9),
                    -min(item.mention_count or 1, 5),
                )
            )
            left = max(0, len(pending) - limit)
            pending = pending[:limit]
        if emit:
            others = len(items) - len(pending) - left - refused
            emit(
                "status",
                f"开始分析 {len(pending)} 条（本次共收录 {len(items)} 条）"
                + (f"，{others} 条是背景或已经分析过，不再分析" if others > 0 else "")
                + (f"，{refused} 条的 star 或引用没到门槛，留在资料库里不分析" if refused else ""),
            )
        outcome = analyze_items(services, session, pending, emit=emit, run_id=run_id)
        outcome.refused = refused
        if left > 0 and emit:
            emit("status", f"{left} 条未分析（单次上限 {limit} 条），可在知识库中按需分析")
    if not services.is_demo:
        if pending:
            articles = [item for item in pending if item.analysis_status == "done"]
            # The page is read before the tree asks, so what it takes comes from the article and not its snippet.
            outcome.text = kb.fetch_text(services, session, kb.to_extract(session, articles), emit=emit)
            taken = kb.extract_items(services, session, articles, emit=emit, run_id=run_id)
            outcome.knowledge = {**taken.summary(), "failed": len(taken.failed)}
            if taken.stale:
                outcome.knowledge["stale"] = taken.stale
        outcome.tidy = kb.tidy(services, session, emit=emit, run_id=run_id)
    return outcome


def _batch_prompt(session: Session, batch: list[Item], prefs: dict, text_limit: int) -> str:
    """One analysis request: the items, the topic catalog and recent items that relations may point at."""
    contents = {
        row.item_id: row
        for row in session.execute(
            select(ItemContent).where(ItemContent.item_id.in_([item.id for item in batch]))
        ).scalars()
    }
    catalog = session.execute(select(Topic).where(Topic.status == "active").order_by(Topic.sort_order)).scalars()
    catalog_text = "\n".join(
        f"- {topic.name}"
        + (f"（{topic.name_en}）" if topic.name_en else "")
        + (f" 别名：{'、'.join(topic.aliases[:4])}" if topic.aliases else "")
        for topic in catalog
    )
    recent = session.execute(select(Item).order_by(Item.created_at.desc()).limit(60)).scalars()
    recent_text = "\n".join(f"- {item.id}：{truncate(item.title, 90)}" for item in recent)
    payloads = []
    for item in batch:
        basis, text = material_for(item, contents.get(item.id), text_limit)
        payloads.append(
            {
                "id": item.id,
                "title": item.title,
                "source": f"{item.source_name}（{item.source_type}）",
                "url": item.url,
                "published_at": iso(item.published_at),
                "signals": _signals(item),
                "material_basis": basis,
                "text": text,
            }
        )
    return (
        f"今天日期：{utcnow():%Y-%m-%d}\n用户关注点：{_focus_text(session, prefs)}\n\n"
        f"现有分类：\n{catalog_text or '（暂无）'}\n\n近期条目（可用于 relations）：\n{recent_text or '（暂无）'}\n\n"
        "待分析信息：\n" + json.dumps(payloads, ensure_ascii=False)
    )


def _entries(data: Any) -> dict[str, dict]:
    """Analysed entries by item id, whatever wrapper the model used."""
    entries = data.get("items") if isinstance(data, dict) else data
    return {str(entry.get("id")): entry for entry in (entries or []) if isinstance(entry, dict) and entry.get("id")}

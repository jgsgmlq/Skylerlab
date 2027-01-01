"""Turn ORM objects into plain JSON for the API."""

from __future__ import annotations

from typing import Any

from app.base.utils import iso, truncate
from app.collect.publishers import feed_publisher, publisher_name
from app.models import (
    ActivityLog,
    AgentQuestion,
    Deck,
    Explainer,
    Feed,
    Item,
    ItemRelation,
    Lead,
    Run,
    RunEvent,
    Slide,
    Topic,
)

_CARD_ANALYSIS = ("title_zh", "summary", "ai_analysis", "key_points", "flags", "confidence", "source_nature")


def _analysis(item: Item, detail: bool) -> dict[str, Any] | None:
    if item.analysis is None:
        return None
    data = item.analysis.data or {}
    public = {key: data.get(key) for key in _CARD_ANALYSIS}
    if detail:
        public.update(
            {key: data.get(key) for key in ("evidence", "popularity", "technical", "relevance", "follow_ups", "kind")}
        )
    public["analyzer"] = item.analysis.analyzer
    public["model"] = item.analysis.model
    public["created_at"] = iso(item.analysis.created_at)
    return public


def item_card(item: Item, *, detail: bool = False) -> dict[str, Any]:
    card: dict[str, Any] = {
        "id": item.id,
        "title": item.title,
        "url": item.url,
        "source_name": item.source_name,
        "publisher": item.publisher or None,
        "publisher_name": publisher_name(item.publisher),
        "source_type": item.source_type,
        "kind": item.kind,
        "author": item.author,
        "lang": item.lang,
        "published_at": iso(item.published_at),
        "event_at": iso(item.event_at),
        "fetched_at": iso(item.fetched_at),
        "created_at": iso(item.created_at),
        "mention_count": item.mention_count,
        "is_demo": item.is_demo,
        "status": item.status,
        "starred": item.starred,
        "rating": item.rating,
        "user_note": item.user_note,
        "opened_at": iso(item.opened_at),
        "analysis_status": item.analysis_status,
        "analyzer": item.analyzer,
        "analyzed_at": iso(item.analyzed_at),
        "content_status": item.content_status,
        "tech_level": item.tech_level,
        "pop_level": item.pop_level,
        "relevance_level": item.relevance_level,
        "attention_score": item.attention_score,
        "focus": item.focus or None,
        "first_hand": item.first_hand,
        "snippet": item.snippet if detail else truncate(item.snippet, 600),
        "topics": [{"id": topic.id, "name": topic.name, "name_en": topic.name_en} for topic in item.topics],
        "signals": {key: value for key, value in (item.extra or {}).items() if isinstance(value, (int, float))},
        "analysis": _analysis(item, detail),
    }
    if detail:
        card["extra"] = {key: value for key, value in (item.extra or {}).items() if not isinstance(value, (int, float))}
    return card


def item_detail(
    item: Item, content: Any, mentions: list[Any], relations: list[Any], explainer: Explainer | None
) -> dict[str, Any]:
    data = item_card(item, detail=True)
    data["content"] = (
        {
            "status": content.status,
            "method": content.method,
            "format": content.format,
            "char_count": len(content.text),
            "error": content.error,
            "fetched_at": iso(content.fetched_at),
        }
        if content is not None
        else None
    )
    data["mentions"] = [
        {
            "url": row.url,
            "provider": row.provider,
            "source_name": row.source_name,
            "found_at": iso(row.found_at),
            "query": row.query,
        }
        for row in sorted(mentions, key=lambda row: row.found_at, reverse=True)[:12]
    ]
    data["relations"] = [
        {
            "target_id": row.to_item_id if row.from_item_id == item.id else row.from_item_id,
            "kind": row.kind,
            "reason": row.reason,
        }
        for row in relations
    ]
    data["explainer_id"] = explainer.id if explainer is not None else None
    return data


def run_brief(run: Run) -> dict[str, Any]:
    result = run.result or {}
    stats = run.stats or {}
    brief: dict[str, Any] = {
        "id": run.id,
        "type": run.type,
        "scope": run.scope,
        "question": run.question,
        "status": run.status,
        "depth": run.depth,
        "time_range": run.time_range,
        "preset_id": run.preset_id,
        "question_id": run.question_id,
        # the 课题 a dig, a report or a synthesis belongs to
        "topic_id": run.topic_id,
        # set on the scan the scheduler starts
        "trigger": (run.params or {}).get("trigger"),
        "scheduled_for": (run.params or {}).get("scheduled_for"),
        "late_minutes": (run.params or {}).get("late_minutes"),
        "error": run.error,
        "created_at": iso(run.created_at),
        "started_at": iso(run.started_at),
        "finished_at": iso(run.finished_at),
        "mode": result.get("mode") or stats.get("mode"),
        "items": stats.get("items"),
        "analyzed": stats.get("analyzed"),
        "sources": len(result.get("sources") or []),
        "cited": (result.get("validation") or {}).get("cited"),
        "steps": stats.get("steps"),
        "has_report": bool(run.report_md),
        "report_chars": len(run.report_md or ""),
        "prompt_tokens": run.prompt_tokens,
        "completion_tokens": run.completion_tokens,
        "total_tokens": run.total_tokens,
        # what the run did step by step: searches, pages read, full texts, … (counters only)
        "stats": run.stats or {},
    }
    if run.type == "radar":
        brief["digest"] = truncate(result.get("digest") or "", 300)
        brief["highlights"] = len(result.get("highlights") or [])
        brief["proposals"] = len(result.get("proposals") or [])
        brief["previous"] = result.get("previous") or None
        brief["delta"] = result.get("delta") or None
        # what the daily brief counted (ADR 0009); absent on a scan of a tracked question
        brief["brief"] = (result.get("brief") or {}).get("counts") or None
        # the headline of its article (ADR 0011); absent until the model wrote one
        brief["headline"] = ((result.get("brief") or {}).get("article") or {}).get("title") or None
    if run.type == "slide":
        # set when the run completes; until then the request that queued it says which page it is for
        brief["deck_id"] = result.get("deck_id") or (run.params or {}).get("deck_id")
        brief["slide_id"] = result.get("slide_id") or (run.params or {}).get("slide_id")
    return brief


def slide_dict(slide: Slide) -> dict[str, Any]:
    return {
        "id": slide.id,
        "deck_id": slide.deck_id,
        "position": slide.position,
        "question": slide.question,
        "instruction": slide.instruction,
        "status": slide.status,
        "error": slide.error,
        "spec": slide.spec or None,
        "sources": slide.sources or [],
        "run_id": slide.run_id,
        "mode": slide.mode or None,
        "flags": slide.flags or [],
        "created_at": iso(slide.created_at),
        "updated_at": iso(slide.updated_at),
    }


def deck_brief(deck: Deck) -> dict[str, Any]:
    meta = deck.meta or {}
    return {
        "id": deck.id,
        "title": deck.title,
        "template_name": deck.template_name,
        "ratio": meta.get("ratio"),
        "pages": meta.get("pages", 0),
        "keep_template_slides": deck.keep_template_slides,
        "count": len(deck.slides),
        "done": sum(1 for slide in deck.slides if slide.status == "completed" and slide.spec),
        "created_at": iso(deck.created_at),
        "updated_at": iso(deck.updated_at),
    }


def deck_dict(deck: Deck) -> dict[str, Any]:
    meta = deck.meta or {}
    return {
        **deck_brief(deck),
        # what a page is drawn with; the layout list is the template's own and long, so only names and kinds go out
        "theme": meta.get("theme") or {},
        "fonts": meta.get("fonts") or {},
        "size": {"width": meta.get("width"), "height": meta.get("height")},
        "layouts": [{"name": row.get("name"), "kind": row.get("kind")} for row in meta.get("layouts") or []],
        "slides": [slide_dict(slide) for slide in deck.slides],
    }


def active_run(run: Run, last_event: RunEvent | None) -> dict[str, Any]:
    """A run that is queued or running, as the status dock lists it: what it is and where it is."""
    return {
        "id": run.id,
        "type": run.type,
        "scope": run.scope,
        "question": run.question,
        "status": run.status,
        "depth": run.depth,
        "trigger": (run.params or {}).get("trigger"),
        "created_at": iso(run.created_at),
        "started_at": iso(run.started_at),
        "last_event": (
            {
                "seq": last_event.seq,
                "kind": last_event.kind,
                "message": last_event.message,
                "created_at": iso(last_event.created_at),
            }
            if last_event is not None
            else None
        ),
    }


def run_detail(run: Run, events: list[Any]) -> dict[str, Any]:
    data = run_brief(run)
    data.update(
        {
            "result": run.result if run.result else None,
            "stats": run.stats or {},
            "report_md": run.report_md or "",
            "report_path": run.report_path or None,
            "events": [
                {
                    "seq": event.seq,
                    "kind": event.kind,
                    "message": event.message,
                    "data": event.data or {},
                    "created_at": iso(event.created_at),
                }
                for event in events
            ],
        }
    )
    return data


def topic_dict(topic: Topic, counts: dict[str, dict[str, int]] | None = None) -> dict[str, Any]:
    count = (counts or {}).get(topic.id, {"total": 0, "recent": 0})
    return {
        "id": topic.id,
        "name": topic.name,
        "name_en": topic.name_en,
        "parent_id": topic.parent_id,
        "description": topic.description,
        "aliases": topic.aliases or [],
        "origin": topic.origin,
        "status": topic.status,
        "sort_order": topic.sort_order,
        "total": count["total"],
        "recent": count["recent"],
    }


def question_dict(question: AgentQuestion, last_run: Run | None = None) -> dict[str, Any]:
    return {
        "id": question.id,
        "question": question.question,
        "rationale": question.rationale,
        "topic_id": question.topic_id,
        "topic_name": question.topic.name if question.topic is not None else None,
        "origin": question.origin,
        "status": question.status,
        "last_run_id": question.last_run_id,
        "last_checked_at": iso(question.last_checked_at),
        "created_at": iso(question.created_at),
        "last_run": run_brief(last_run) if last_run is not None else None,
    }


def lead_dict(lead: Lead) -> dict[str, Any]:
    return {
        "id": lead.id,
        "title": lead.title,
        "reason": lead.reason,
        "origin": lead.origin,
        "status": lead.status,
        "source_run_id": lead.source_run_id,
        "evidence": lead.evidence or [],
        "target_type": lead.target_type,
        "target_id": lead.target_id,
        "created_at": iso(lead.created_at),
        "resolved_at": iso(lead.resolved_at),
    }


def feed_dict(feed: Feed) -> dict[str, Any]:
    return {
        "id": feed.id,
        "url": feed.url,
        "name": feed.name,
        "publisher": publisher_name(feed_publisher(feed.url)) or None,
        "enabled": feed.enabled,
        "origin": feed.origin,
        "last_status": feed.last_status,
        "last_error": feed.last_error,
        "last_fetched_at": iso(feed.last_fetched_at),
    }


def relation_dict(row: ItemRelation) -> dict[str, Any]:
    return {"from": row.from_item_id, "to": row.to_item_id, "kind": row.kind, "reason": row.reason}


def activity_dict(row: ActivityLog) -> dict[str, Any]:
    return {
        "id": row.id,
        "kind": row.kind,
        "message": row.message,
        "data": row.data or {},
        "created_at": iso(row.created_at),
    }

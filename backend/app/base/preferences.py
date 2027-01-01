"""The single user's research preferences, plus the lightweight interest learning derived
from stars, ignores and explicit feedback. The learned part is deliberately bounded so it
reorders things without ever hiding anything."""

from __future__ import annotations

import re
from datetime import time
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.base.registry import preferences_changed
from app.base.utils import clamp, utcnow
from app.models import Item, Preference, TagAffinity

DEFAULT_ENTITIES = [
    "OpenAI",
    "Anthropic",
    "Google DeepMind",
    "智谱 GLM",
    "DeepSeek",
    "Qwen 通义千问",
    "Meta AI",
    "Mistral",
    "LangChain / LangGraph",
    "Cursor",
    "Claude Code",
    "OpenAI Codex",
    "Model Context Protocol",
]
_TIME_RANGES = {"day", "week", "month", "year", None}
_FEEDBACK_DELTA = {"star": 1.0, "useful": 2.0, "not_useful": -2.0, "ignore": -1.0}
_CLOCK = re.compile(r"(\d{1,2}):(\d{2})")
DEFAULT_DONE_BY = "07:00"  # the daily scan is finished by this local time
# The four ranked dimensions and the share of each in a fresh setup. A default of a setting lives with the setting;
# the ranking that computes with them (collect) reads it from here.
DEFAULT_WEIGHTS = {"technical": 35, "popularity": 15, "relevance": 20, "recency": 30}


def parse_clock(value: object) -> time | None:
    """ "07:30" as a time of day. Anything else is None."""
    match = _CLOCK.fullmatch(str(value or "").strip())
    if not match:
        return None
    hour, minute = int(match[1]), int(match[2])
    return time(hour, minute) if hour < 24 and minute < 60 else None


def default_preferences() -> dict[str, Any]:
    return {
        "focus_topic_ids": [],  # empty: no narrowed focus, every topic counts as relevant
        "tracked_entities": list(DEFAULT_ENTITIES),
        "default_time_range": "week",
        "weights": dict(DEFAULT_WEIGHTS),
        "half_life_days": 10.0,
        "exploration_ratio": 0.2,  # share of dashboard slots reserved for items outside the focus
        "auto_scan": False,
        "daily_scan_by": DEFAULT_DONE_BY,
        "max_items_per_scan": 25,
        # What a paper or a repository needs to be analysed and carded when no wanted team is behind it
        "repo_min_stars": 500,
        "paper_min_citations": 30,
        "enabled_providers": [],  # empty: every configured provider
    }


def get_preferences(session: Session) -> dict[str, Any]:
    row = session.get(Preference, 1)
    return {**default_preferences(), **(row.data if row else {})}


def save_preferences(session: Session, patch: dict[str, Any]) -> dict[str, Any]:
    current = get_preferences(session)
    merged = {**current, **{key: value for key, value in patch.items() if key in current}}
    merged["weights"] = {**current["weights"], **(patch.get("weights") or {})}
    merged["focus_topic_ids"] = [str(v) for v in merged["focus_topic_ids"] if v][:30]
    merged["tracked_entities"] = [str(v).strip() for v in merged["tracked_entities"] if str(v).strip()][:60]
    merged["enabled_providers"] = [str(v) for v in merged["enabled_providers"] if v]
    merged["weights"] = {key: clamp(merged["weights"].get(key, 0), 0, 100) for key in DEFAULT_WEIGHTS}
    merged["exploration_ratio"] = clamp(merged["exploration_ratio"], 0, 1)
    merged["half_life_days"] = clamp(merged["half_life_days"], 1, 90)
    merged["max_items_per_scan"] = int(clamp(merged["max_items_per_scan"], 5, 60))
    for key, ceiling in (("repo_min_stars", 1_000_000), ("paper_min_citations", 1_000_000)):
        try:
            merged[key] = int(merged[key])
        except (TypeError, ValueError):
            merged[key] = default_preferences()[key]
        merged[key] = int(clamp(merged[key], 0, ceiling))
    merged["default_time_range"] = (
        merged["default_time_range"] if merged["default_time_range"] in _TIME_RANGES else "week"
    )
    merged["auto_scan"] = bool(merged["auto_scan"])
    clock = parse_clock(merged["daily_scan_by"])
    if clock is None:
        raise ValueError("每日扫描的时间格式应为 HH:MM")
    merged["daily_scan_by"] = f"{clock.hour:02d}:{clock.minute:02d}"
    row = session.get(Preference, 1) or Preference(id=1)
    row.data = merged
    session.add(row)
    session.flush()
    if patch.get("weights") or patch.get("half_life_days"):
        preferences_changed(session, merged)  # the scores follow, by whoever registered for it
    return merged


def record_feedback(session: Session, item: Item, signal: str) -> None:
    """Nudge the interest score of the item's topics. Signals: star, useful, not_useful, ignore."""
    delta = _FEEDBACK_DELTA.get(signal)
    if not delta:
        return
    for topic in item.topics:
        row = session.get(TagAffinity, topic.id) or TagAffinity(topic_id=topic.id, score=0.0)
        row.score = clamp(row.score + delta, -20.0, 20.0)
        row.updated_at = utcnow()
        session.add(row)
    session.flush()


def affinity_map(session: Session) -> dict[str, float]:
    return {
        row.topic_id: row.score for row in session.execute(select(TagAffinity).where(TagAffinity.score != 0)).scalars()
    }


def reset_learning(session: Session) -> None:
    for row in session.execute(select(TagAffinity)).scalars():
        session.delete(row)
    session.flush()


__all__ = [
    "DEFAULT_WEIGHTS",
    "affinity_map",
    "default_preferences",
    "get_preferences",
    "parse_clock",
    "save_preferences",
]

"""The base's own tables: runs and their events, the token ledger, the preference store and what it learns, the
activity log. ``app.models`` re-exports every table."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import (
    JSON,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.base.db import Base
from app.base.utils import new_id, utcnow


class TimestampMixin:
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow, nullable=False)


class Run(TimestampMixin, Base):
    """A background job: a radar scan, a deep-research task or one slide of a deck."""

    __tablename__ = "runs"

    id: Mapped[str] = mapped_column(String(26), primary_key=True, default=new_id)
    type: Mapped[str] = mapped_column(String(16), nullable=False, index=True)  # radar | research | slide | synthesis
    scope: Mapped[str] = mapped_column(String(16), default="industry")  # industry | agent
    question: Mapped[str] = mapped_column(Text, nullable=False)
    preset_id: Mapped[str | None] = mapped_column(String(26))
    question_id: Mapped[str | None] = mapped_column(String(26), ForeignKey("agent_questions.id", ondelete="SET NULL"))
    # the 课题 a dig, a report or a synthesis belongs to; a plain reference, so deleting a run leaves the topic
    topic_id: Mapped[str | None] = mapped_column(String(26))
    status: Mapped[str] = mapped_column(String(16), default="queued", nullable=False, index=True)
    # queued | running | completed | failed | cancelled
    depth: Mapped[str] = mapped_column(String(16), default="standard")  # quick | standard | deep
    time_range: Mapped[str] = mapped_column(String(16), default="week")
    params: Mapped[dict] = mapped_column(JSON, default=dict)
    stats: Mapped[dict] = mapped_column(JSON, default=dict)
    result: Mapped[dict] = mapped_column(JSON, default=dict)
    report_md: Mapped[str] = mapped_column(Text, default="")
    report_path: Mapped[str] = mapped_column(Text, default="")
    error: Mapped[str] = mapped_column(Text, default="")
    started_at: Mapped[datetime | None] = mapped_column(DateTime)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime)
    # What every model call made for the run used, the per-item analysis included. Written when the run ends.
    prompt_tokens: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    completion_tokens: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    total_tokens: Mapped[int] = mapped_column(Integer, default=0, nullable=False)


class RunEvent(Base):
    """The visible trace of a run: searches, pages read, findings, warnings."""

    __tablename__ = "run_events"

    id: Mapped[str] = mapped_column(String(26), primary_key=True, default=new_id)
    run_id: Mapped[str] = mapped_column(String(26), ForeignKey("runs.id", ondelete="CASCADE"), index=True)
    seq: Mapped[int] = mapped_column(Integer, nullable=False)
    kind: Mapped[str] = mapped_column(String(16), nullable=False)
    # status | search | read | save | insight | proposal | analysis | warn | error
    message: Mapped[str] = mapped_column(Text, default="")
    data: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False, index=True)


class ModelCall(Base):
    """One request to the model: what it was for and what it used. A task's cost is the sum of its rows.

    ``run_id`` is a plain reference, not a foreign key: deleting a run must not take its account with it."""

    __tablename__ = "model_calls"

    id: Mapped[str] = mapped_column(String(26), primary_key=True, default=new_id)
    kind: Mapped[str] = mapped_column(String(16), nullable=False, index=True)
    # radar | research | slide | analysis | explainer | tutor | other
    run_id: Mapped[str | None] = mapped_column(String(26), index=True)
    model: Mapped[str] = mapped_column(String(128), default="")
    prompt_tokens: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    completion_tokens: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    total_tokens: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    latency_ms: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False, index=True)


class Preference(Base):
    """Single-row store for the user's research preferences."""

    __tablename__ = "preferences"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, default=1)
    data: Mapped[dict] = mapped_column(JSON, default=dict)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow, nullable=False)


class TagAffinity(Base):
    """Learned interest per topic, adjusted from stars, ignores and explicit feedback."""

    __tablename__ = "tag_affinity"

    topic_id: Mapped[str] = mapped_column(String(26), ForeignKey("topics.id", ondelete="CASCADE"), primary_key=True)
    score: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow, nullable=False)


class ActivityLog(Base):
    __tablename__ = "activity_log"

    id: Mapped[str] = mapped_column(String(26), primary_key=True, default=new_id)
    kind: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    message: Mapped[str] = mapped_column(Text, default="")
    data: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False, index=True)

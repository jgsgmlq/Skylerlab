"""The tables of 我的: conversations, tutoring, explainers, trails, and the home page's own visit record.
``app.models`` re-exports every table."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    ForeignKey,
    Integer,
    String,
    Text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.base.db import Base
from app.base.utils import new_id, utcnow


class TutorSession(Base):
    __tablename__ = "tutor_sessions"

    id: Mapped[str] = mapped_column(String(26), primary_key=True, default=new_id)
    item_id: Mapped[str] = mapped_column(String(26), ForeignKey("items.id", ondelete="CASCADE"), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow, nullable=False)


class TutorMessage(Base):
    __tablename__ = "tutor_messages"

    id: Mapped[str] = mapped_column(String(26), primary_key=True, default=new_id)
    session_id: Mapped[str] = mapped_column(String(26), ForeignKey("tutor_sessions.id", ondelete="CASCADE"), index=True)
    role: Mapped[str] = mapped_column(String(16), nullable=False)  # user | assistant
    content: Mapped[str] = mapped_column(Text, nullable=False)
    citations: Mapped[list] = mapped_column(JSON, default=list)
    meta: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False, index=True)


class Explainer(Base):
    """A structured technical walkthrough generated for one document."""

    __tablename__ = "explainers"

    id: Mapped[str] = mapped_column(String(26), primary_key=True, default=new_id)
    item_id: Mapped[str] = mapped_column(String(26), ForeignKey("items.id", ondelete="CASCADE"), index=True)
    markdown: Mapped[str] = mapped_column(Text, default="")
    basis: Mapped[str] = mapped_column(String(16), default="snippet")  # fulltext | snippet
    generated_by: Mapped[str] = mapped_column(String(16), default="llm")  # llm | demo
    model: Mapped[str] = mapped_column(String(128), default="")
    citations: Mapped[list] = mapped_column(JSON, default=list)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)


class Conversation(Base):
    """A conversation with no one article to read along with: over the whole library, or over one card.

    ``context_type`` and ``context_id`` are empty for the library. A conversation about one article stays a
    ``TutorSession``, which keeps its messages and its explainer.
    """

    __tablename__ = "conversations"

    id: Mapped[str] = mapped_column(String(26), primary_key=True, default=new_id)
    context_type: Mapped[str | None] = mapped_column(String(16), index=True)  # None | card
    context_id: Mapped[str | None] = mapped_column(String(26), default=None)
    title: Mapped[str] = mapped_column(String(200), default="")  # the first question
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow, nullable=False)


class ConversationMessage(Base):
    __tablename__ = "conversation_messages"

    id: Mapped[str] = mapped_column(String(26), primary_key=True, default=new_id)
    session_id: Mapped[str] = mapped_column(String(26), ForeignKey("conversations.id", ondelete="CASCADE"), index=True)
    role: Mapped[str] = mapped_column(String(16), nullable=False)  # user | assistant
    content: Mapped[str] = mapped_column(Text, nullable=False)
    citations: Mapped[list] = mapped_column(JSON, default=list)
    meta: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False, index=True)


class Trail(Base):
    """A walk through the knowledge tree the reader made: the cards, sources and cases visited in turn.

    Every walk of two steps or more is recorded as it grows; one the reader asked to keep (``saved``) stays, the
    others are pruned after 30 days.
    """

    __tablename__ = "trails"

    id: Mapped[str] = mapped_column(String(26), primary_key=True, default=new_id)
    name: Mapped[str] = mapped_column(String(200), default="")  # first › … › last, written when saved
    saved: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    page: Mapped[str] = mapped_column(
        String(8), default=""
    )  # map | text: the page the walk was last written from, to go back there
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow, nullable=False, index=True)


class TrailStop(Base):
    __tablename__ = "trail_stops"

    id: Mapped[str] = mapped_column(String(26), primary_key=True, default=new_id)
    trail_id: Mapped[str] = mapped_column(String(26), ForeignKey("trails.id", ondelete="CASCADE"), index=True)
    position: Mapped[int] = mapped_column(Integer, nullable=False)
    kind: Mapped[str] = mapped_column(String(16), nullable=False)  # card | source | case | other
    label: Mapped[str] = mapped_column(String(160), default="")
    ref: Mapped[dict] = mapped_column(JSON, default=dict)  # what opens the stop again: id, or n and issue
    via: Mapped[str] = mapped_column(String(160), default="")  # why the reader went there, as the page said it


class HomeVisit(Base):
    """When the reader opened the home page. One row: the visit going on and the one before it."""

    __tablename__ = "home_visits"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, default=1)
    started_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)
    previous_at: Mapped[datetime | None] = mapped_column(DateTime)
    seen_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)

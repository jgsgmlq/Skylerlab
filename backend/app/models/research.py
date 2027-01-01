"""The tables of 课题: the topics and their research status, claims and evidence, cards, notes, leads and the
tracked questions. ``app.models`` re-exports every table."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import (
    JSON,
    Boolean,
    Column,
    DateTime,
    ForeignKey,
    Integer,
    String,
    Table,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.base.db import Base
from app.base.utils import new_id, utcnow
from app.models.base import TimestampMixin
from app.models.collect import Topic


class AgentQuestion(Base):
    """A technical question the Agent radar keeps tracking, or one proposed for tracking."""

    __tablename__ = "agent_questions"

    id: Mapped[str] = mapped_column(String(26), primary_key=True, default=new_id)
    question: Mapped[str] = mapped_column(Text, nullable=False)
    rationale: Mapped[str] = mapped_column(Text, default="")
    topic_id: Mapped[str | None] = mapped_column(String(26), ForeignKey("topics.id", ondelete="SET NULL"))
    origin: Mapped[str] = mapped_column(String(16), default="user")  # seed | user | ai
    status: Mapped[str] = mapped_column(String(16), default="active", index=True)
    # active | paused | archived | proposed
    last_run_id: Mapped[str | None] = mapped_column(String(26))
    last_checked_at: Mapped[datetime | None] = mapped_column(DateTime)
    queries_hint: Mapped[list] = mapped_column(JSON, default=list)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow, nullable=False)

    topic: Mapped[Topic | None] = relationship(lazy="selectin")


class Lead(Base):
    """A research direction the system noticed: an AI suggestion awaiting a decision, or one
    the user wrote down. Accepting turns it into a research run or a tracked question."""

    __tablename__ = "leads"

    id: Mapped[str] = mapped_column(String(26), primary_key=True, default=new_id)
    title: Mapped[str] = mapped_column(Text, nullable=False)
    reason: Mapped[str] = mapped_column(Text, default="")
    origin: Mapped[str] = mapped_column(String(16), default="ai")  # ai | user
    status: Mapped[str] = mapped_column(String(16), default="new", index=True)  # new | accepted | dismissed
    source_run_id: Mapped[str | None] = mapped_column(String(26))
    evidence: Mapped[list] = mapped_column(JSON, default=list)
    target_type: Mapped[str] = mapped_column(String(16), default="")  # research | question
    target_id: Mapped[str] = mapped_column(String(26), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime)


class ResearchTopic(TimestampMixin, Base):
    """A question the reader follows for long. Its 研究现状 is what is held to be true about it now, written by
    the machine in versions and checked by the reader."""

    __tablename__ = "research_topics"

    id: Mapped[str] = mapped_column(String(26), primary_key=True, default=new_id)
    question: Mapped[str] = mapped_column(Text, nullable=False)
    # why the reader follows it
    why: Mapped[str] = mapped_column(Text, default="")
    # tracking | archived
    status: Mapped[str] = mapped_column(String(16), default="tracking", nullable=False, index=True)
    # new (typed by the reader) | lead (跟一跟) | report (a research saved as a topic)
    # | migrated (a tracked question of the old model)
    origin: Mapped[str] = mapped_column(String(16), default="new", nullable=False)
    lead_id: Mapped[str | None] = mapped_column(String(26))
    # the tracked question this was made from, as long as the old tables exist
    legacy_question_id: Mapped[str | None] = mapped_column(String(26))
    archived_at: Mapped[datetime | None] = mapped_column(DateTime)
    # when the last dig or report on it finished, and when 研究现状 was last written
    last_run_at: Mapped[datetime | None] = mapped_column(DateTime)
    synthesized_at: Mapped[datetime | None] = mapped_column(DateTime)


topic_cards = Table(
    "topic_cards",
    Base.metadata,
    Column("topic_id", String(26), ForeignKey("research_topics.id", ondelete="CASCADE"), primary_key=True),
    Column("node_id", String(26), ForeignKey("kb_nodes.id", ondelete="CASCADE"), primary_key=True),
    # reader | machine: who linked the card
    Column("added_by", String(16), default="reader", nullable=False),
    Column("created_at", DateTime, default=utcnow, nullable=False),
)


class TopicVersion(Base):
    """研究现状 at one moment: what is held to be true after one update, and what became of each statement of
    the version before."""

    __tablename__ = "topic_versions"

    id: Mapped[str] = mapped_column(String(26), primary_key=True, default=new_id)
    topic_id: Mapped[str] = mapped_column(
        String(26), ForeignKey("research_topics.id", ondelete="CASCADE"), nullable=False, index=True
    )
    number: Mapped[int] = mapped_column(Integer, nullable=False)
    # dig | report | weekly | manual | migration: what made this update worth while
    trigger: Mapped[str] = mapped_column(String(16), default="manual", nullable=False)
    run_id: Mapped[str | None] = mapped_column(String(26))
    # the lead: what changed and what matters now
    summary: Mapped[str] = mapped_column(Text, default="")
    # 争议: [{text, claims: [claim ids]}]
    disputes: Mapped[list] = mapped_column(JSON, default=list)
    # 未解: [{id, text, done, added_by: model | reader}]
    open: Mapped[list] = mapped_column(JSON, default=list)
    prompt_tokens: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    completion_tokens: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    total_tokens: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    model: Mapped[str] = mapped_column(String(128), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)


class TopicClaim(TimestampMixin, Base):
    """One statement of 研究现状 with its nature, its evidence state and what the reader said about it."""

    __tablename__ = "topic_claims"

    id: Mapped[str] = mapped_column(String(26), primary_key=True, default=new_id)
    topic_id: Mapped[str] = mapped_column(
        String(26), ForeignKey("research_topics.id", ondelete="CASCADE"), nullable=False, index=True
    )
    # the version that wrote it
    version_id: Mapped[str] = mapped_column(
        String(26), ForeignKey("topic_versions.id", ondelete="CASCADE"), nullable=False, index=True
    )
    # fact | mechanism | measurement | practice | prediction; one statement, one nature
    nature: Mapped[str] = mapped_column(String(16), default="fact", nullable=False)
    # unverified | single | cross | consensus
    evidence_state: Mapped[str] = mapped_column(String(16), default="unverified", nullable=False)
    # some evidence of it was marked 过时 since it was written
    stale: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    text: Mapped[str] = mapped_column(Text, nullable=False)
    # on what it rests, in words
    why: Mapped[str] = mapped_column(Text, default="")
    # new | kept | revised | retired: what the version that wrote it did with it
    disposition: Mapped[str] = mapped_column(String(16), default="new", nullable=False)
    # for a revised statement: the one it replaces
    replaces_id: Mapped[str | None] = mapped_column(String(26))
    # why it was kept, revised or retired
    reason: Mapped[str] = mapped_column(Text, default="")
    # for a revised statement: {from, what, evidence}
    change: Mapped[dict] = mapped_column(JSON, default=dict)
    # what the reader said: "" | confirmed | still | corrected | rejected
    reader_state: Mapped[str] = mapped_column(String(16), default="", nullable=False)
    reader_at: Mapped[datetime | None] = mapped_column(DateTime)
    # the reader's own wording after a correction
    reader_text: Mapped[str] = mapped_column(Text, default="")
    sort_order: Mapped[int] = mapped_column(Integer, default=0, nullable=False)


class TopicClaimEvidence(Base):
    """What one statement rests on: the numbered source the model cited, and whether its own words support it."""

    __tablename__ = "topic_claim_evidence"

    id: Mapped[str] = mapped_column(String(26), primary_key=True, default=new_id)
    claim_id: Mapped[str] = mapped_column(
        String(26), ForeignKey("topic_claims.id", ondelete="CASCADE"), nullable=False, index=True
    )
    # the number the model cited
    n: Mapped[int] = mapped_column(Integer, nullable=False)
    # item | point | case | doc
    kind: Mapped[str] = mapped_column(String(16), nullable=False)
    item_id: Mapped[str | None] = mapped_column(String(26))
    point_id: Mapped[str | None] = mapped_column(String(26))
    case_id: Mapped[str | None] = mapped_column(String(26))
    doc_id: Mapped[str | None] = mapped_column(String(26))
    # fulltext | snippet | none: how much of the source was read
    read_depth: Mapped[str] = mapped_column(String(16), default="")
    # whether the source is the author's own account of their work
    original: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    quote: Mapped[str] = mapped_column(Text, default="")
    # whether the quote supports the statement, as the model checked it; None when there was nothing to check
    supported: Mapped[bool | None] = mapped_column(Boolean)

    __table_args__ = (UniqueConstraint("claim_id", "n"),)


class TopicNote(Base):
    """The reader's own thought on a topic, in time order. The machine reads it as background, never as evidence,
    and never changes it."""

    __tablename__ = "topic_notes"

    id: Mapped[str] = mapped_column(String(26), primary_key=True, default=new_id)
    topic_id: Mapped[str] = mapped_column(
        String(26), ForeignKey("research_topics.id", ondelete="CASCADE"), nullable=False, index=True
    )
    text: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False, index=True)

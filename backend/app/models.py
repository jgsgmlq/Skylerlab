"""ORM models. Dates are naive UTC (see ``utils.utcnow``); JSON columns hold provider payloads
and structured LLM output that does not warrant dedicated tables."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import (
    JSON,
    Boolean,
    Column,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Table,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db import Base
from app.utils import new_id, utcnow


class TimestampMixin:
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow, nullable=False)


item_topics = Table(
    "item_topics",
    Base.metadata,
    Column("item_id", String(26), ForeignKey("items.id", ondelete="CASCADE"), primary_key=True),
    Column("topic_id", String(26), ForeignKey("topics.id", ondelete="CASCADE"), primary_key=True),
    Column("confidence", Float, default=0.8),
    Column("origin", String(16), default="ai"),
    Column("reason", Text, default=""),
)


class Topic(TimestampMixin, Base):
    """A node of the technology taxonomy. Seeds are only a starting point; the AI and the user
    add, rename, move and archive nodes over time."""

    __tablename__ = "topics"

    id: Mapped[str] = mapped_column(String(26), primary_key=True, default=new_id)
    name: Mapped[str] = mapped_column(String(128), unique=True, nullable=False)
    name_en: Mapped[str] = mapped_column(String(128), default="")
    slug: Mapped[str] = mapped_column(String(128), default="", index=True)
    parent_id: Mapped[str | None] = mapped_column(String(26), ForeignKey("topics.id", ondelete="SET NULL"))
    description: Mapped[str] = mapped_column(Text, default="")
    aliases: Mapped[list] = mapped_column(JSON, default=list)
    origin: Mapped[str] = mapped_column(String(16), default="seed")  # seed | user | ai
    status: Mapped[str] = mapped_column(String(16), default="active", index=True)  # active | proposed | archived
    sort_order: Mapped[int] = mapped_column(Integer, default=0)

    parent: Mapped[Topic | None] = relationship(remote_side="Topic.id")
    items: Mapped[list[Item]] = relationship(secondary=item_topics, back_populates="topics")


class Item(TimestampMixin, Base):
    """One collected document: news post, paper, repository, model card, blog article…"""

    __tablename__ = "items"

    id: Mapped[str] = mapped_column(String(26), primary_key=True, default=new_id)
    url: Mapped[str] = mapped_column(Text, nullable=False)
    url_key: Mapped[str] = mapped_column(String(1024), unique=True, nullable=False)
    title: Mapped[str] = mapped_column(Text, nullable=False)
    title_key: Mapped[str] = mapped_column(String(512), default="", index=True)
    source_name: Mapped[str] = mapped_column(String(255), default="")
    # A followed company the document comes from first-hand (publishers.py); empty for everyone else
    publisher: Mapped[str] = mapped_column(String(32), default="", nullable=False, index=True)
    # paper | repo | model | blog | news | community | web
    source_type: Mapped[str] = mapped_column(String(32), default="web", index=True)
    # model_release | product | paper | repo | model | engineering_practice | opinion | benchmark | business | other
    kind: Mapped[str] = mapped_column(String(32), default="other", index=True)
    author: Mapped[str | None] = mapped_column(Text)
    lang: Mapped[str | None] = mapped_column(String(8))
    published_at: Mapped[datetime | None] = mapped_column(DateTime, index=True)
    event_at: Mapped[datetime | None] = mapped_column(DateTime)
    fetched_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)
    snippet: Mapped[str] = mapped_column(Text, default="")
    provider: Mapped[str] = mapped_column(String(64), default="")
    extra: Mapped[dict] = mapped_column(JSON, default=dict)
    mention_count: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    is_demo: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False, index=True)

    status: Mapped[str] = mapped_column(
        String(16), default="inbox", nullable=False, index=True
    )  # inbox | reading | read | ignored
    starred: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False, index=True)
    rating: Mapped[int | None] = mapped_column(Integer)
    user_note: Mapped[str] = mapped_column(Text, default="")
    # When the reader first opened the item. Kept, so that a list can leave out what was seen.
    # Opening does not change the reading status, which is the reader's own choice.
    opened_at: Mapped[datetime | None] = mapped_column(DateTime)

    # pending | done | failed | skipped
    analysis_status: Mapped[str] = mapped_column(String(16), default="pending", nullable=False, index=True)
    analyzer: Mapped[str] = mapped_column(String(128), default="")
    analyzed_at: Mapped[datetime | None] = mapped_column(DateTime)
    content_status: Mapped[str] = mapped_column(String(16), default="none")  # none | snippet | fulltext | failed
    tech_level: Mapped[int | None] = mapped_column(Integer)
    pop_level: Mapped[int | None] = mapped_column(Integer)
    relevance_level: Mapped[int | None] = mapped_column(Integer)
    attention_score: Mapped[float] = mapped_column(Float, default=0.0, nullable=False, index=True)

    first_run_id: Mapped[str | None] = mapped_column(String(26))
    first_query: Mapped[str] = mapped_column(Text, default="")

    # The judgement made when the item was taken in (services/kb.py): build | eval | background,
    # empty until judged. Only the first two are analysed and feed the knowledge layer.
    focus: Mapped[str] = mapped_column(String(16), default="", nullable=False)
    # Whether the author writes about work they did themselves.
    first_hand: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    judged_at: Mapped[datetime | None] = mapped_column(DateTime)

    analysis: Mapped[ItemAnalysis | None] = relationship(
        back_populates="item", cascade="all, delete-orphan", lazy="selectin"
    )
    topics: Mapped[list[Topic]] = relationship(secondary=item_topics, back_populates="items", lazy="selectin")


class ItemAnalysis(Base):
    __tablename__ = "item_analyses"

    item_id: Mapped[str] = mapped_column(String(26), ForeignKey("items.id", ondelete="CASCADE"), primary_key=True)
    analyzer: Mapped[str] = mapped_column(String(128), default="")
    model: Mapped[str] = mapped_column(String(128), default="")
    data: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)

    item: Mapped[Item] = relationship(back_populates="analysis")


class ItemContent(Base):
    """Full text obtained by reading the page; absent when only a search snippet exists."""

    __tablename__ = "item_contents"

    item_id: Mapped[str] = mapped_column(String(26), ForeignKey("items.id", ondelete="CASCADE"), primary_key=True)
    text: Mapped[str] = mapped_column(Text, default="")
    char_count: Mapped[int] = mapped_column(Integer, default=0)
    status: Mapped[str] = mapped_column(String(16), default="ok")  # ok | partial | failed
    method: Mapped[str] = mapped_column(String(32), default="")
    format: Mapped[str] = mapped_column(String(16), default="text")  # text | markdown
    error: Mapped[str] = mapped_column(Text, default="")
    fetched_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)


class ItemMention(Base):
    """Each place a document was seen (provider, query, run). Feeds de-duplication and popularity."""

    __tablename__ = "item_mentions"

    id: Mapped[str] = mapped_column(String(26), primary_key=True, default=new_id)
    item_id: Mapped[str] = mapped_column(String(26), ForeignKey("items.id", ondelete="CASCADE"), index=True)
    url: Mapped[str] = mapped_column(Text, default="")
    provider: Mapped[str] = mapped_column(String(64), default="")
    source_name: Mapped[str] = mapped_column(String(255), default="")
    found_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)
    run_id: Mapped[str | None] = mapped_column(String(26), index=True)
    query: Mapped[str] = mapped_column(Text, default="")
    extra: Mapped[dict] = mapped_column(JSON, default=dict)


class ItemRelation(Base):
    """Links between documents: found by the AI, computed from shared topics, or added by the user."""

    __tablename__ = "item_relations"
    __table_args__ = (UniqueConstraint("from_item_id", "to_item_id", "kind", name="uq_relation"),)

    id: Mapped[str] = mapped_column(String(26), primary_key=True, default=new_id)
    from_item_id: Mapped[str] = mapped_column(String(26), ForeignKey("items.id", ondelete="CASCADE"), index=True)
    to_item_id: Mapped[str] = mapped_column(String(26), ForeignKey("items.id", ondelete="CASCADE"), index=True)
    kind: Mapped[str] = mapped_column(String(16), default="ai")  # ai | topic_overlap | same_source | user
    reason: Mapped[str] = mapped_column(Text, default="")
    score: Mapped[float] = mapped_column(Float, default=0.0)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)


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


class RadarPreset(Base):
    __tablename__ = "radar_presets"

    id: Mapped[str] = mapped_column(String(26), primary_key=True, default=new_id)
    scope: Mapped[str] = mapped_column(String(16), default="industry", index=True)
    label: Mapped[str] = mapped_column(String(128), nullable=False)
    question: Mapped[str] = mapped_column(Text, nullable=False)
    queries_hint: Mapped[list] = mapped_column(JSON, default=list)  # English queries for demo strategy
    origin: Mapped[str] = mapped_column(String(16), default="seed")
    sort_order: Mapped[int] = mapped_column(Integer, default=0)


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


class Feed(Base):
    """An official blog or release feed that is swept on every scan."""

    __tablename__ = "feeds"

    id: Mapped[str] = mapped_column(String(26), primary_key=True, default=new_id)
    url: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    name: Mapped[str] = mapped_column(String(255), default="")
    enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    topic_id: Mapped[str | None] = mapped_column(String(26), ForeignKey("topics.id", ondelete="SET NULL"))
    origin: Mapped[str] = mapped_column(String(16), default="seed")
    last_status: Mapped[str] = mapped_column(String(16), default="unknown")
    last_error: Mapped[str] = mapped_column(Text, default="")
    last_fetched_at: Mapped[datetime | None] = mapped_column(DateTime)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)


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


class Preference(Base):
    """Single-row store for the user's research preferences."""

    __tablename__ = "preferences"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, default=1)
    data: Mapped[dict] = mapped_column(JSON, default=dict)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow, nullable=False)


class HomeVisit(Base):
    """When the reader opened the home page. One row: the visit going on and the one before it."""

    __tablename__ = "home_visits"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, default=1)
    started_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)
    previous_at: Mapped[datetime | None] = mapped_column(DateTime)
    seen_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)


class TagAffinity(Base):
    """Learned interest per topic, adjusted from stars, ignores and explicit feedback."""

    __tablename__ = "tag_affinity"

    topic_id: Mapped[str] = mapped_column(String(26), ForeignKey("topics.id", ondelete="CASCADE"), primary_key=True)
    score: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow, nullable=False)


class Deck(TimestampMixin, Base):
    """One uploaded PowerPoint template and the pages made from it, in order."""

    __tablename__ = "decks"

    id: Mapped[str] = mapped_column(String(26), primary_key=True, default=new_id)
    title: Mapped[str] = mapped_column(String(200), default="")
    # The name the template was uploaded under; the file itself is kept under the data directory.
    template_name: Mapped[str] = mapped_column(Text, default="")
    # What the template holds, read once when it was uploaded: page size, layouts, theme colours and fonts.
    meta: Mapped[dict] = mapped_column(JSON, default=dict)
    # Whether the pages the template came with stay in the exported file, ahead of the generated ones.
    keep_template_slides: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)

    slides: Mapped[list[Slide]] = relationship(
        back_populates="deck", cascade="all, delete-orphan", order_by="Slide.position", lazy="selectin"
    )


class Slide(TimestampMixin, Base):
    """One page of a deck: the question it answers, the content chosen for it and the run that made it."""

    __tablename__ = "slides"

    id: Mapped[str] = mapped_column(String(26), primary_key=True, default=new_id)
    deck_id: Mapped[str] = mapped_column(
        String(26), ForeignKey("decks.id", ondelete="CASCADE"), nullable=False, index=True
    )
    position: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    question: Mapped[str] = mapped_column(Text, nullable=False)
    # What the reader asked to change when the page was made again; empty for a first version.
    instruction: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(String(16), default="completed", nullable=False, index=True)
    # queued | running | completed | failed | cancelled
    error: Mapped[str] = mapped_column(Text, default="")
    # The page in a form both the preview and the PowerPoint writer draw from (``services/slides/spec.py``).
    spec: Mapped[dict] = mapped_column(JSON, default=dict)
    # The documents the page cites, numbered as in its text.
    sources: Mapped[list] = mapped_column(JSON, default=list)
    run_id: Mapped[str | None] = mapped_column(String(26))
    mode: Mapped[str] = mapped_column(String(8), default="")  # demo | live
    # What the reader should check before showing the page, e.g. ``unverified_values``.
    flags: Mapped[list] = mapped_column(JSON, default=list)

    deck: Mapped[Deck] = relationship(back_populates="slides")


kb_node_items = Table(
    "kb_node_items",
    Base.metadata,
    Column("node_id", String(26), ForeignKey("kb_nodes.id", ondelete="CASCADE"), primary_key=True),
    Column("item_id", String(26), ForeignKey("items.id", ondelete="CASCADE"), primary_key=True),
)

kb_case_cards = Table(
    "kb_case_cards",
    Base.metadata,
    Column("case_id", String(26), ForeignKey("kb_cases.id", ondelete="CASCADE"), primary_key=True),
    Column("node_id", String(26), ForeignKey("kb_nodes.id", ondelete="CASCADE"), primary_key=True),
)

kb_node_tags = Table(
    "kb_node_tags",
    Base.metadata,
    Column("node_id", String(26), ForeignKey("kb_nodes.id", ondelete="CASCADE"), primary_key=True),
    Column("tag", String(32), primary_key=True),
)


class KbNode(TimestampMixin, Base):
    """One node of the knowledge tree: a branch, a category that sums up what hangs under it, or a card, a leaf
    that has facets.

    The two roots are the 关注点 搭建 and 测评. The first two levels are designed (``app/taxonomy.py``); below them
    the machine grows branches. Cards hang under a sub-category. A few cards the reader nested hang under a card."""

    __tablename__ = "kb_nodes"

    id: Mapped[str] = mapped_column(String(26), primary_key=True, default=new_id)
    parent_id: Mapped[str | None] = mapped_column(
        String(26), ForeignKey("kb_nodes.id", ondelete="SET NULL"), index=True
    )
    # build | eval: the root the node hangs under, kept on every node so a subtree can be read in one query
    focus: Mapped[str] = mapped_column(String(16), default="", nullable=False)
    # branch | card
    kind: Mapped[str] = mapped_column(String(16), default="branch", nullable=False)
    # architecture | method | tool | benchmark; empty for a branch
    card_kind: Mapped[str] = mapped_column(String(16), default="", nullable=False)
    # The name of a branch that never changes: that of a designed category, or g-<id> for any other. Empty on a card.
    key: Mapped[str] = mapped_column(String(48), default="", nullable=False, index=True)
    # On a branch: what belongs under it, one sentence. Written by hand on the designed levels, by the model below.
    definition: Mapped[str] = mapped_column(Text, default="")
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    name_en: Mapped[str] = mapped_column(String(128), default="")
    aliases: Mapped[list] = mapped_column(JSON, default=list)
    # active | archived. An archived card is out of the tree and is not created again by the machine.
    status: Mapped[str] = mapped_column(String(16), default="active", nullable=False, index=True)
    # "" on the tree; reader when the reader took the node out; signal when its sources were refused
    retired_by: Mapped[str] = mapped_column(String(16), default="", nullable=False)
    # seed | ai | user
    origin: Mapped[str] = mapped_column(String(16), default="seed", nullable=False)
    lead: Mapped[str] = mapped_column(Text, default="")
    # What the 导语 was written from and what the children were when the model last checked them: the names
    # under the branch. Either changes, and the branch is asked about again.
    lead_signature: Mapped[str] = mapped_column(Text, default="")
    check_signature: Mapped[str] = mapped_column(Text, default="")
    starred: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    # A card or a machine-grown branch the machine made is 新增 until the reader opens it.
    opened_at: Mapped[datetime | None] = mapped_column(DateTime)
    sort_order: Mapped[int] = mapped_column(Integer, default=0)
    # For a card: who put it where it hangs, ai | user. The machine does not move a card the reader placed.
    placed_by: Mapped[str] = mapped_column(String(16), default="", nullable=False)


class KbCase(Base):
    """A team's own practice, as one first-hand article reports it. Its fields hold points like a card's facets."""

    __tablename__ = "kb_cases"

    id: Mapped[str] = mapped_column(String(26), primary_key=True, default=new_id)
    # The 一手作者 the case is recorded under, by its name
    team: Mapped[str] = mapped_column(String(128), default="", nullable=False, index=True)
    title: Mapped[str] = mapped_column(String(300), nullable=False)
    item_id: Mapped[str | None] = mapped_column(String(26), ForeignKey("items.id", ondelete="CASCADE"))
    published_at: Mapped[datetime | None] = mapped_column(DateTime)
    focus: Mapped[str] = mapped_column(String(16), default="")
    # The branch under 具体案例 the case hangs under in the tree, by the kind of agent it is about
    branch_id: Mapped[str | None] = mapped_column(
        String(26), ForeignKey("kb_nodes.id", ondelete="SET NULL"), index=True
    )
    # active | rejected: the reader can say an article is not a case, and so does the model's review below
    status: Mapped[str] = mapped_column(String(16), default="active", nullable=False, index=True)
    starred: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    # When the model last said whether the article reports practice, and why
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime)
    review: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)
    # The 成稿 that records the case, when it is not one article's (ADR 0010)
    doc_id: Mapped[str | None] = mapped_column(String(26), ForeignKey("kb_docs.id", ondelete="CASCADE"))


class KbPoint(Base):
    """One statement with its source: the atom of the knowledge layer.

    It belongs to one facet of a card (``node_id``) or to one field of a case (``case_id``), never both."""

    __tablename__ = "kb_points"

    id: Mapped[str] = mapped_column(String(26), primary_key=True, default=new_id)
    node_id: Mapped[str | None] = mapped_column(String(26), ForeignKey("kb_nodes.id", ondelete="CASCADE"), index=True)
    case_id: Mapped[str | None] = mapped_column(String(26), ForeignKey("kb_cases.id", ondelete="CASCADE"), index=True)
    # A facet key of FACETS, or of CASE_FACETS (services/kb.py)
    facet: Mapped[str] = mapped_column(String(24), nullable=False)
    text: Mapped[str] = mapped_column(Text, nullable=False)
    # The article the statement comes from, and the passage it rests on
    item_id: Mapped[str | None] = mapped_column(String(26), ForeignKey("items.id", ondelete="CASCADE"), index=True)
    quote: Mapped[str] = mapped_column(Text, default="")
    # single | cross | unverified
    state: Mapped[str] = mapped_column(String(16), default="single", nullable=False)
    # reader: a sentence the reader sank onto the card by hand, with the article it rests on as evidence. The machine
    # never reads it as something an article said
    origin: Mapped[str] = mapped_column(String(16), default="", nullable=False)
    starred: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    sort_order: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)
    # 过时: the newer first-hand article that disagrees with the statement or replaces it, the passage it says so
    # in, and why. The statement itself is never changed. A reader who removed a mark has the last word.
    stale_by: Mapped[str | None] = mapped_column(String(26), index=True)
    stale_quote: Mapped[str] = mapped_column(Text, default="")
    stale_why: Mapped[str] = mapped_column(Text, default="")
    stale_at: Mapped[datetime | None] = mapped_column(DateTime)
    stale_kept: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)


class KbSighting(Base):
    """A named thing that a first-hand article used without being about it.

    The points about it go to the card it was mentioned in for now. A second team using it makes it a card,
    and the points recorded here move onto that card."""

    __tablename__ = "kb_sightings"
    __table_args__ = (UniqueConstraint("name_key", "item_id", name="uq_kb_sighting"),)

    id: Mapped[str] = mapped_column(String(26), primary_key=True, default=new_id)
    name_key: Mapped[str] = mapped_column(String(160), nullable=False, index=True)
    item_id: Mapped[str | None] = mapped_column(String(26), ForeignKey("items.id", ondelete="CASCADE"))
    team: Mapped[str] = mapped_column(String(128), default="")
    # The concept as the model wrote it, and the points first written from it
    payload: Mapped[dict] = mapped_column(JSON, default=dict)
    point_ids: Mapped[list] = mapped_column(JSON, default=list)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)


class KbExtraction(Base):
    """That a first-hand article's knowledge was taken into the knowledge layer, and how much of it."""

    __tablename__ = "kb_extractions"

    item_id: Mapped[str] = mapped_column(String(26), ForeignKey("items.id", ondelete="CASCADE"), primary_key=True)
    stats: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)


class KbDoc(Base):
    """A 成稿: a long text the reader wrote and finished, such as 《怎么做好评测-Harness》 (ADR 0010).

    It is not a 条目. Its claims go onto the cards like any other statement, and each one keeps the section it
    was read in and the reference it cites, so a 过时 mark on it says which section of the text is out of date.
    A new edition is imported in place of the old one."""

    __tablename__ = "kb_docs"

    id: Mapped[str] = mapped_column(String(26), primary_key=True, default=new_id)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    # Where the reader keeps it
    url: Mapped[str] = mapped_column(String(500), default="", nullable=False)
    # What the text says of itself: a revision or a date
    edition: Mapped[str] = mapped_column(String(60), default="", nullable=False)
    # The day this edition stands for: what its statements are dated by
    dated_at: Mapped[datetime | None] = mapped_column(DateTime)
    chars: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    # What the last import wrote: statements, merged, cards, cases
    stats: Mapped[dict] = mapped_column(JSON, default=dict)
    imported_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)


class KbDocSection(Base):
    """One heading of a 成稿 and the text under it, down to the next heading."""

    __tablename__ = "kb_doc_sections"

    id: Mapped[str] = mapped_column(String(26), primary_key=True, default=new_id)
    doc_id: Mapped[str] = mapped_column(
        String(26), ForeignKey("kb_docs.id", ondelete="CASCADE"), nullable=False, index=True
    )
    # "9", "9.2", "G.1"; empty on a part or an opening that is not numbered
    number: Mapped[str] = mapped_column(String(24), default="", nullable=False)
    title: Mapped[str] = mapped_column(String(200), default="", nullable=False)
    level: Mapped[int] = mapped_column(Integer, default=2, nullable=False)
    sort_order: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    # left out of the import: a reference list, a glossary, a change log
    skipped: Mapped[str] = mapped_column(String(200), default="", nullable=False)
    text: Mapped[str] = mapped_column(Text, default="")


class KbDocRef(Base):
    """One entry of a 成稿's reference list: what citation number n names."""

    __tablename__ = "kb_doc_refs"

    doc_id: Mapped[str] = mapped_column(String(26), ForeignKey("kb_docs.id", ondelete="CASCADE"), primary_key=True)
    n: Mapped[int] = mapped_column(Integer, primary_key=True)
    title: Mapped[str] = mapped_column(String(300), default="", nullable=False)
    url: Mapped[str] = mapped_column(String(1000), default="", nullable=False)
    # Who published it and when, as the reference list says it
    note: Mapped[str] = mapped_column(String(300), default="", nullable=False)
    # The same page in the library, when it is there
    item_id: Mapped[str | None] = mapped_column(String(26), ForeignKey("items.id", ondelete="SET NULL"))


class KbDocPlace(Base):
    """Where a statement is written in a 成稿: the section, the sentence, and the reference it cites.

    A statement two 成稿 make is one point with two places. A statement an article made first gets a place
    when a 成稿 says it in the same words."""

    __tablename__ = "kb_doc_places"

    id: Mapped[str] = mapped_column(String(26), primary_key=True, default=new_id)
    point_id: Mapped[str] = mapped_column(
        String(26), ForeignKey("kb_points.id", ondelete="CASCADE"), nullable=False, index=True
    )
    doc_id: Mapped[str] = mapped_column(
        String(26), ForeignKey("kb_docs.id", ondelete="CASCADE"), nullable=False, index=True
    )
    section_id: Mapped[str] = mapped_column(
        String(26), ForeignKey("kb_doc_sections.id", ondelete="CASCADE"), nullable=False
    )
    ref: Mapped[int | None] = mapped_column(Integer)
    quote: Mapped[str] = mapped_column(Text, default="")


class KbProposal(TimestampMixin, Base):
    """Something the machine proposes to do to the tree, and does only when the reader clicks 应用.

    ``split`` cuts a category with too many cards into sub-categories; ``merge`` folds one sub-category into
    its sibling; ``rename`` gives a sub-category a name that covers what is under it; ``remove`` takes out a
    machine-grown branch that stayed empty. ``payload`` holds the sub-categories and where each card goes, or
    the other branch and the reason."""

    __tablename__ = "kb_proposals"

    id: Mapped[str] = mapped_column(String(26), primary_key=True, default=new_id)
    # split | merge | rename | remove
    kind: Mapped[str] = mapped_column(String(16), default="split", nullable=False)
    node_id: Mapped[str | None] = mapped_column(String(26), ForeignKey("kb_nodes.id", ondelete="CASCADE"), index=True)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    why: Mapped[str] = mapped_column(Text, default="")
    payload: Mapped[dict] = mapped_column(JSON, default=dict)
    # open | applied | dismissed
    status: Mapped[str] = mapped_column(String(16), default="open", nullable=False, index=True)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime)


class ActivityLog(Base):
    __tablename__ = "activity_log"

    id: Mapped[str] = mapped_column(String(26), primary_key=True, default=new_id)
    kind: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    message: Mapped[str] = mapped_column(Text, default="")
    data: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False, index=True)


# 课题 and its 研究现状 live in their own module but belong to this metadata (create_all must see them)
from app import models_topics  # noqa: E402,F401

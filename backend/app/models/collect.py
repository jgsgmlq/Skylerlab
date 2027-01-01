"""The tables of 收集: sources, items and what is read off them, the presets and the feeds. ``app.models`` re-
exports every table."""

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

from app.base.db import Base
from app.base.utils import new_id, utcnow
from app.models.base import TimestampMixin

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

    # The judgement made when the item was taken in (app/collect/judge.py): build | eval | background,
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


class RadarPreset(Base):
    __tablename__ = "radar_presets"

    id: Mapped[str] = mapped_column(String(26), primary_key=True, default=new_id)
    scope: Mapped[str] = mapped_column(String(16), default="industry", index=True)
    label: Mapped[str] = mapped_column(String(128), nullable=False)
    question: Mapped[str] = mapped_column(Text, nullable=False)
    queries_hint: Mapped[list] = mapped_column(JSON, default=list)  # English queries for demo strategy
    origin: Mapped[str] = mapped_column(String(16), default="seed")
    sort_order: Mapped[int] = mapped_column(Integer, default=0)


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

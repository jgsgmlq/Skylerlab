"""The tables of 知识: the tree, cards, cases, points, the reader's proposals, and the finished texts read into the
tree. ``app.models`` re-exports every table."""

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
from sqlalchemy.orm import Mapped, mapped_column

from app.base.db import Base
from app.base.utils import new_id, utcnow
from app.models.base import TimestampMixin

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

    The two roots are the 关注点 搭建 and 测评. The first two levels are designed (``knowledge/taxonomy.py``); below
    them the machine grows branches. Cards hang under a sub-category. A few cards the reader nested hang under a
    card."""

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
    # A facet key of FACETS, or of CASE_FACETS (knowledge/nodes.py)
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

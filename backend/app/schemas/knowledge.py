"""What the knowledge tree answers: the tree, a card's detail, statements, cases, authors and proposals.

A node of the tree (``services/kb.node_dict`` plus its counts) is a branch, a card, or a practice case drawn
as a leaf; the three differ only in ``kind`` and, for a case, in ``team``, so ``TreeNode`` and
``CaseTreeNode`` are the two shapes and a list of children holds either. A statement (知识点) is ``Point``.
"""

from __future__ import annotations

from typing import Annotated, Any, Literal

from pydantic import Field

from app.schemas._base import Shape


# -- references ----------------------------------------------------------------------------------------
class ItemRef(Shape):
    """An entry as the tree refers to it."""

    id: str
    title: str
    url: str
    source_name: str
    publisher_name: str
    source_type: str
    published_at: str | None  # ISO time


class DocRef(Shape):
    """A 成稿 as the tree refers to it."""

    id: str
    title: str
    url: str


class SectionRef(Shape):
    id: str
    number: str
    title: str


class DocReference(Shape):
    """A reference a 成稿 cites, with the entry it points to when the library holds it."""

    n: int | None
    title: str | None
    url: str | None
    note: str | None
    item_id: str | None


class PointPlace(Shape):
    """Where a 成稿 writes a statement."""

    doc: DocRef
    section: SectionRef
    quote: str
    ref: DocReference | None


class StaleMark(Shape):
    """Why a statement is 过时, by the newer entry that shows it."""

    item: ItemRef | None
    quote: str
    why: str
    at: str | None  # ISO time


# -- statements ----------------------------------------------------------------------------------------
class Point(Shape):
    id: str
    facet: str
    text: str
    quote: str
    state: str
    state_label: str
    starred: bool
    origin: str  # reader | model | doc, as the service records it; empty on the oldest
    created_at: str  # ISO time
    item: ItemRef | None  # the entry the statement comes from
    docs: list[PointPlace]
    stale: StaleMark | None


class PointCardRef(Shape):
    id: str
    name: str
    path: list[str]


class ReaderPoint(Point):
    """A statement the reader wrote, with the card it sits on."""

    card: PointCardRef


class PointsResponse(Shape):
    points: list[ReaderPoint]


# -- nodes ---------------------------------------------------------------------------------------------
class NodeBase(Shape):
    """What every node of the tree carries (``services/kb.node_dict``): a branch, a card, or a case's leaf."""

    id: str
    parent_id: str | None
    kind: str
    card_kind: str | None
    card_kind_label: str
    name: str
    name_en: str
    focus: str
    key: str
    definition: str
    origin: str
    starred: bool
    fresh: bool
    new: bool
    lead: str
    source: str | None  # hand | paper | repo: where what a card says comes from
    placed_by: str | None  # ai | user: who put a card where it hangs
    opened_at: str | None  # ISO time
    created_at: str  # ISO time
    is_root: bool


class NodeSources(Shape):
    hand: int
    paper: int
    repo: int


class TreeNode(NodeBase):
    """A branch or a card as the tree draws it. ``children`` hold branches, cards and cases.

    ``kind`` tells the three apart: the validator reads it and goes straight to the right shape, which is what
    keeps checking the whole tree (hundreds of nodes) at a few milliseconds. A new kind of node is written
    here first."""

    kind: Literal["branch", "card"]
    points: int
    items: int
    cases: int
    stale: int
    publishers: dict[str, int]
    children: list[TreeChild]
    cards: int
    sources: NodeSources
    has_fresh: bool
    has_new: bool


class CaseTreeNode(NodeBase):
    """A practice case as a leaf of the tree, under the kind of agent it is about."""

    kind: Literal["case"]
    team: str
    points: int
    items: int
    cases: int
    cards: int
    has_fresh: bool
    has_new: bool
    stale: int
    publishers: dict[str, int]
    sources: NodeSources
    children: list[TreeChild]


TreeChild = Annotated[TreeNode | CaseTreeNode, Field(discriminator="kind")]
TreeNode.model_rebuild()
CaseTreeNode.model_rebuild()


class TreeCounts(Shape):
    branches: int
    cards: int
    points: int
    cases: int
    stale: int
    fresh: int
    new: int
    sources: NodeSources
    retired: dict[str, int]


class Proposal(Shape):
    """A proposal of the round of tidying: a split, a cleanup or a removal, and what became of it."""

    id: str
    kind: str
    node_id: str | None
    branch: str
    path: list[str]
    title: str
    why: str
    payload: dict[str, Any]  # the plan, by kind of proposal
    status: str
    created_at: str  # ISO time
    decided_at: str | None  # ISO time


class TreeResponse(Shape):
    roots: list[TreeChild]
    proposals: list[Proposal]
    counts: TreeCounts


class ProposalsResponse(Shape):
    proposals: list[Proposal]


class Facet(Shape):
    key: str
    label: str
    points: list[Point]


class FacetOption(Shape):
    value: str
    label: str


class CardPlace(Shape):
    """A 成稿 that writes on a card, with where."""

    id: str
    name: str
    path: str


class CardDetail(NodeBase):
    """A card: its statements by facet, what it rests on and where it is written up."""

    path: list[str]
    aliases: list[str]
    facets: list[Facet]
    facet_options: list[FacetOption]
    tags: list[str]
    articles: list[ItemRef]
    docs: list[DocRef]
    used_in: list[CaseRow]
    children: list[NodeBase]
    places: list[CardPlace]


# -- cases and authors ---------------------------------------------------------------------------------
class CaseRow(Shape):
    """A practice case, as the lists and a card's ``used_in`` show it. ``cards`` is empty where they were not
    asked for."""

    id: str
    team: str
    title: str
    focus: str
    status: str
    starred: bool
    review: str
    reviewed_at: str | None  # ISO time
    published_at: str | None  # ISO time
    created_at: str  # ISO time
    item: ItemRef | None
    doc: DocRef | None
    cards: list[NodeBase]


class CasesResponse(Shape):
    cases: list[CaseRow]
    total: int
    teams: list[list[str | int]]  # a team's name and how many cases, newest first


class Author(Shape):
    key: str
    name: str
    articles: int
    recent: int


class AuthorsResponse(Shape):
    authors: list[Author]

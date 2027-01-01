"""What the research-topic answers: the list of 课题, one topic's page, a version of its 研究现状, the diff
between two versions, what a run is likely to cost, and the cards that can be linked.

A research topic (课题) is a brief in the list and a detail on its page; the detail carries the 研究现状 as it
stands (``TopicVersion``) and one line per earlier version. A statement of the 研究现状 is ``TopicClaim``;
what it rests on is numbered evidence whose ``ref`` is an entry, a card statement, a case or a 成稿.
"""

from __future__ import annotations

from typing import Any

from pydantic import Field

from app.schemas._base import Shape
from app.schemas.base import AnyRun
from app.schemas.knowledge import PointPlace


# -- statements and their evidence ---------------------------------------------------------------------
class EvidenceItemRef(Shape):
    id: str
    title: str
    url: str
    source_name: str
    published_at: str | None  # ISO time
    first_hand: bool


class EvidenceCardRef(Shape):
    id: str
    name: str
    card_kind_label: str


class EvidenceCaseRef(Shape):
    id: str
    title: str
    team: str


class EvidencePointRef(Shape):
    """A statement of the tree: its words, the card or case it is written on, and its own sources."""

    id: str
    text: str
    card: EvidenceCardRef | None
    case: EvidenceCaseRef | None
    item: EvidenceItemRef | None
    docs: list[PointPlace]


class EvidenceDocSection(Shape):
    number: str
    title: str


class EvidenceDocRef(Shape):
    id: str
    title: str
    section: EvidenceDocSection | None


EvidenceRef = EvidenceItemRef | EvidencePointRef | EvidenceCaseRef | EvidenceDocRef


class ClaimEvidence(Shape):
    n: int  # the number a statement cites it by
    kind: str  # item | point | case | doc
    item_id: str | None
    point_id: str | None
    case_id: str | None
    doc_id: str | None
    read_depth: str
    original: bool
    supported: bool | None  # set by the check that the quote backs the statement
    quote: str
    ref: EvidenceRef | None


class TopicClaim(Shape):
    """A statement of a 研究现状."""

    id: str
    nature: str
    evidence_state: str
    stale: bool
    text: str
    why: str
    disposition: str  # new | kept | revised | retired
    replaces_id: str | None
    reason: str
    change: dict[str, Any]  # how a revised statement differs from the one it replaces
    reader_state: str
    reader_at: str | None  # ISO time
    reader_text: str
    evidence: list[ClaimEvidence]


class RevisedClaim(TopicClaim):
    """A revised statement with the words of the one it replaced (in ``TopicDiff``)."""

    replaces_text: str


class Dispositions(Shape):
    new: int
    kept: int
    revised: int
    retired: int


# -- versions ------------------------------------------------------------------------------------------
class TopicVersion(Shape):
    """One update of a 研究现状. ``disputes`` and ``open`` are what the model wrote, kept as it wrote them."""

    id: str
    number: int
    trigger: str
    run_id: str | None
    created_at: str  # ISO time
    summary: str
    model: str | None
    total_tokens: int
    disputes: list[dict[str, Any]]
    open: list[dict[str, Any]]
    counts: Dispositions
    claims: list[TopicClaim]


class VersionSummary(Shape):
    """One line of a topic's history."""

    id: str
    number: int
    trigger: str
    created_at: str  # ISO time
    total_tokens: int
    counts: Dispositions


class TopicVersionBrief(Shape):
    id: str
    number: int
    trigger: str
    created_at: str  # ISO time


# -- a topic -------------------------------------------------------------------------------------------
class TopicClaimHead(Shape):
    """The first statements of a topic's 研究现状, as the list shows them."""

    id: str
    text: str
    nature: str
    evidence_state: str


class TopicBrief(Shape):
    id: str
    question: str
    why: str
    status: str
    origin: str
    created_at: str  # ISO time
    updated_at: str  # ISO time
    last_run_at: str | None  # ISO time
    synthesized_at: str | None  # ISO time
    version: TopicVersionBrief | None
    claims: list[TopicClaimHead]
    changes: int
    cards: int
    runs: int


class TopicCounts(Shape):
    tracking: int
    archived: int


class ResearchTopicsResponse(Shape):
    topics: list[TopicBrief]
    counts: TopicCounts


class TopicDetail(TopicBrief):
    lead_id: str | None
    legacy_question_id: str | None
    archived_at: str | None  # ISO time


class TopicNote(Shape):
    id: str
    text: str
    created_at: str  # ISO time


class TopicCardLink(Shape):
    """A card linked to the topic."""

    id: str
    name: str
    card_kind: str | None
    card_kind_label: str
    path: list[str]
    points: int
    added_by: str


class TopicDetailResponse(Shape):
    topic: TopicDetail
    version: TopicVersion | None
    versions: list[VersionSummary]
    notes: list[TopicNote]
    cards: list[TopicCardLink]
    runs: list[AnyRun]


class TopicVersionResponse(Shape):
    version: TopicVersion


class TopicDiff(Shape):
    """What changed between two versions of a 研究现状."""

    from_: int = Field(alias="from")
    to: int
    new: list[TopicClaim]
    revised: list[RevisedClaim]
    retired: list[TopicClaim]
    kept: list[TopicClaim]
    summary: str


class CardSearchResult(Shape):
    """A card of the tree found by name, with whether the topic links it already."""

    id: str
    name: str
    card_kind_label: str
    path: list[str]
    points: int
    linked: bool


class CardSearchResponse(Shape):
    cards: list[CardSearchResult]


class EstimateCost(Shape):
    runs: int
    tokens: int
    minutes: float


class EstimateEvidence(Shape):
    sources: int
    statements: int
    cases: int


class TopicEstimate(Shape):
    """What a dig, a report and a synthesis are likely to take (from earlier runs), and what there is to
    write a 研究现状 from."""

    dig: EstimateCost | None
    report: EstimateCost | None
    synthesis: EstimateCost | None
    evidence: EstimateEvidence

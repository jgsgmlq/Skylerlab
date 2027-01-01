"""What the collection answers: entries (the library's items), their text and relations, presets, tracked
questions, leads, feeds and the topics of the library.

An entry is serialised at two depths (``serializers.item_card`` with and without ``detail``); a related entry
is the row plus why it is related. ``ItemAnalysis`` is what the analyser wrote after ``normalize_entry``:
every field is a text or a list of texts. ``extra`` is what the source brought that is not a number.
"""

from __future__ import annotations

from typing import Any

from app.schemas._base import Shape
from app.schemas.base import AnyRun


# -- entries -------------------------------------------------------------------------------------------
class TopicRef(Shape):
    """A topic of the library an entry is filed under (领域)."""

    id: str
    name: str
    name_en: str


class ItemAnalysis(Shape):
    """What an analysis concluded, as a row shows it."""

    title_zh: str
    summary: str
    ai_analysis: str
    key_points: list[str]
    flags: list[str]
    confidence: str
    source_nature: str
    analyzer: str  # llm | demo | rule, as the service records it
    model: str
    created_at: str  # ISO time


class ItemRow(Shape):
    id: str
    title: str
    url: str
    source_name: str
    publisher: str | None
    publisher_name: str
    source_type: str
    kind: str
    author: str | None
    lang: str | None
    published_at: str | None  # ISO time
    event_at: str | None  # ISO time
    fetched_at: str | None  # ISO time
    created_at: str  # ISO time
    mention_count: int
    is_demo: bool
    status: str
    starred: bool
    rating: int | None
    user_note: str
    opened_at: str | None  # ISO time
    analysis_status: str
    analyzer: str
    analyzed_at: str | None  # ISO time
    content_status: str
    tech_level: int | None
    pop_level: int | None
    relevance_level: int | None
    attention_score: float
    focus: str | None
    first_hand: bool
    snippet: str
    topics: list[TopicRef]
    signals: dict[str, int | float]  # the numbers the source brought: stars, points, score, …
    analysis: ItemAnalysis | None


class ItemTreeCounts(Shape):
    """How much of the tree rests on an entry."""

    cards: int
    points: int
    cases: int


class ItemListedRow(ItemRow):
    """An entry as a list shows it: the row plus what the tree made of it."""

    tree: ItemTreeCounts


class ItemsResponse(Shape):
    items: list[ItemListedRow]
    total: int
    page: int
    page_size: int


class AnalysisEvidence(Shape):
    facts: list[str]
    opinions: list[str]
    community: list[str]


class JudgementLevel(Shape):
    level: int | None
    evidence: str


class TechnicalJudgement(Shape):
    level: int | None
    rationale: str


class RelevanceJudgement(Shape):
    level: int | None
    reason: str


class ItemAnalysisDetail(Shape):
    """The whole analysis, as an entry's detail shows it: what the row shows, then what the analysis rests on."""

    title_zh: str
    summary: str
    ai_analysis: str
    key_points: list[str]
    flags: list[str]
    confidence: str
    source_nature: str
    evidence: AnalysisEvidence
    popularity: JudgementLevel
    technical: TechnicalJudgement
    relevance: RelevanceJudgement
    follow_ups: list[str]
    kind: str
    analyzer: str
    model: str
    created_at: str  # ISO time


class ItemContentInfo(Shape):
    """What is kept of the entry's own text (a summary line, not the text: ``ItemText`` is what ``/content`` gives)."""

    status: str
    method: str
    format: str
    char_count: int
    error: str
    fetched_at: str | None  # ISO time


class ItemMention(Shape):
    url: str
    provider: str
    source_name: str
    found_at: str  # ISO time
    query: str


class ItemRelation(Shape):
    target_id: str
    kind: str
    reason: str


class PointBrief(Shape):
    """A statement of a card as an entry's detail lists it."""

    id: str
    facet: str
    facet_label: str
    text: str
    state: str
    state_label: str
    starred: bool
    stale: bool


class ItemCard(Shape):
    """A card the entry holds up, as the entry's detail lists it: the card without its children."""

    id: str
    parent_id: str | None
    kind: str
    card_kind: str | None
    card_kind_label: str
    name: str
    name_en: str
    focus: str | None
    key: str
    definition: str
    origin: str
    starred: bool
    fresh: bool
    new: bool
    lead: str
    source: str
    placed_by: str | None
    opened_at: str | None  # ISO time
    created_at: str  # ISO time
    is_root: bool
    path: list[str]
    point_count: int
    points: list[PointBrief]


class ItemKnowledge(Shape):
    cards: list[ItemCard]
    case: dict[str, Any] | None  # a practice case the entry reports, as the knowledge domain shapes it


class ItemDetail(ItemRow):
    analysis: ItemAnalysisDetail | None  # the whole analysis, in the place the row has it
    extra: dict[str, Any]  # what the source brought that is not a number
    content: ItemContentInfo | None
    mentions: list[ItemMention]
    relations: list[ItemRelation]
    explainer_id: str | None
    knowledge: ItemKnowledge


class ItemText(Shape):
    """A window of the entry's text. ``next_offset`` says whether there is more."""

    status: str
    method: str
    format: str
    error: str
    fetched_at: str | None  # ISO time
    text: str
    total_chars: int
    offset: int
    next_offset: int | None


class ItemTextMissing(Shape):
    """Nothing was kept of the text: why, in ``error``."""

    status: str
    format: str
    text: str
    total_chars: int
    error: str


class ItemRelated(ItemRow):
    reason: str
    score: float


class ItemRelatedResponse(Shape):
    related: list[ItemRelated]


# -- what is followed ----------------------------------------------------------------------------------
class Preset(Shape):
    id: str
    scope: str
    label: str
    question: str
    origin: str


class PresetsResponse(Shape):
    presets: list[Preset]


class AgentQuestion(Shape):
    """A question tracked over time (预设问题). ``last_run`` is the last dig made for it."""

    id: str
    question: str
    rationale: str
    topic_id: str | None
    topic_name: str | None
    origin: str
    status: str
    last_run_id: str | None
    last_checked_at: str | None  # ISO time
    created_at: str  # ISO time
    last_run: AnyRun | None


class QuestionsResponse(Shape):
    active: list[AgentQuestion]
    proposed: list[AgentQuestion]


class LeadEvidence(Shape):
    kind: str
    id: str


class Lead(Shape):
    """A lead (线索): a direction worth a research topic, and where it was resolved."""

    id: str
    title: str
    reason: str
    origin: str
    status: str
    source_run_id: str | None
    evidence: list[LeadEvidence]
    target_type: str
    target_id: str | None
    created_at: str  # ISO time
    resolved_at: str | None  # ISO time


class LeadsResponse(Shape):
    leads: list[Lead]


class Feed(Shape):
    id: str
    url: str
    name: str
    publisher: str | None
    enabled: bool
    origin: str
    last_status: str
    last_error: str
    last_fetched_at: str | None  # ISO time


class FeedsResponse(Shape):
    feeds: list[Feed]


class TopicSummary(Shape):
    """A topic of the library (领域), without what is under it."""

    id: str
    name: str
    name_en: str
    parent_id: str | None
    description: str
    aliases: list[str]
    origin: str
    status: str
    sort_order: int
    total: int
    recent: int


class TopicNode(TopicSummary):
    children: list[TopicNode]


class TopicsResponse(Shape):
    tree: list[TopicNode]
    proposed: list[TopicSummary]
    archived: list[TopicSummary]
    all: list[TopicSummary]

"""What 我的 answers: today's page, trails, conversations, an entry's explainer and tutor, the preferences,
and the list of briefs.

Everything here refers to objects of other domains (entries, leads, questions, runs, cited sources): the
pages of 我的 read them where they are defined once.
"""

from __future__ import annotations

from typing import Any

from app.schemas._base import Shape
from app.schemas.base import (
    AnyRun,
    CitedSource,
    LlmInfo,
    LlmInfoWithAnalysisModel,
    RadarRun,
    RunWrittenFields,
    SearchSource,
)
from app.schemas.collect import AgentQuestion, ItemRow, Lead, TopicSummary


# -- today ---------------------------------------------------------------------------------------------
class Weights(Shape):
    """How an entry's attention score weighs what it is: shares that sum to 100."""

    technical: float
    popularity: float
    relevance: float
    recency: float


class FocusItem(ItemRow):
    """An entry of today's focus, with the feed or source it came by."""

    feed: str


class DashboardSections(Shape):
    models: list[ItemRow]
    coding: list[ItemRow]
    agents: list[ItemRow]
    papers: list[ItemRow]
    repos: list[ItemRow]


class SinceVisit(Shape):
    """What happened since the reader last opened the home page (none on the first visit)."""

    at: str  # ISO time
    new_items: int
    briefs: int
    reports: int


class Dashboard(Shape):
    generated_at: str  # ISO time
    range_days: int
    weights: Weights
    has_focus: bool
    unopened: bool  # the page is showing only what was never opened
    unopened_total: int
    focus: list[FocusItem]
    sections: DashboardSections
    hidden_gems: list[ItemRow]
    leads: list[Lead]
    proposed_questions: list[AgentQuestion]
    reports: list[AnyRun]
    reading_list: list[ItemRow]
    topics: list[TopicSummary]
    last_scan: AnyRun | None
    since: SinceVisit | None


# -- trails --------------------------------------------------------------------------------------------
class TrailStep(Shape):
    """One stop of a stroll: what was opened (``ref``), its name, and from where."""

    kind: str
    label: str
    ref: dict[str, Any]  # what names the thing by its kind: an id at least
    via: str


class Trail(Shape):
    id: str
    name: str
    saved: bool
    page: str  # map | text: which stroll page it belongs to
    created_at: str  # ISO time
    updated_at: str  # ISO time
    steps: list[TrailStep]


class TrailsResponse(Shape):
    trails: list[Trail]


# -- conversations -------------------------------------------------------------------------------------
class Conversation(Shape):
    """A conversation with the reading layer, about the library or about one thing."""

    id: str
    context_type: str | None  # card | topic | report | doc, or none: the library
    context_id: str | None
    context_label: str
    title: str
    created_at: str  # ISO time
    updated_at: str  # ISO time


class ConversationRow(Shape):
    """A conversation as the list shows it."""

    id: str
    context_type: str | None
    context_id: str | None
    context_label: str
    title: str
    updated_at: str  # ISO time
    n: int  # messages


class ConversationsResponse(Shape):
    conversations: list[ConversationRow]


class ChatMessage(Shape):
    """A message of the reading layer: the reader's or the answer, with what it cites."""

    id: str
    role: str
    content: str
    citations: list[CitedSource]
    meta: dict[str, Any]  # how the answer was made: mode, what was checked, …
    created_at: str  # ISO time


class ConversationMessages(Shape):
    """One conversation with what was said in it."""

    conversation: Conversation
    messages: list[ChatMessage]


class CurrentConversation(Shape):
    """The conversation the reading layer answers in now; none until a first message was sent."""

    conversation: Conversation | None
    messages: list[ChatMessage]


# -- an entry's explainer and tutor --------------------------------------------------------------------
class Explainer(Shape):
    """The walkthrough of an entry (讲解)."""

    id: str
    item_id: str
    markdown: str
    basis: str
    generated_by: str  # demo | llm
    model: str | None
    citations: list[CitedSource]
    created_at: str  # ISO time


class ExplainerResponse(Shape):
    explainer: Explainer | None  # none until the first explanation was asked for


class TutorMessages(Shape):
    """The questions asked of an entry and their answers."""

    session_id: str
    messages: list[ChatMessage]


# -- preferences ---------------------------------------------------------------------------------------
class PreferencesMetaTopic(Shape):
    id: str
    name: str
    name_en: str
    parent_id: str | None


class LearnedInterest(Shape):
    topic_id: str | None
    topic: str
    score: float


class Preferences(Shape):
    """The reader's settings as the service keeps them."""

    focus_topic_ids: list[str]
    tracked_entities: list[str]
    default_time_range: str
    weights: Weights
    half_life_days: float
    exploration_ratio: float
    auto_scan: bool
    daily_scan_by: str
    max_items_per_scan: int
    repo_min_stars: int
    paper_min_citations: int
    enabled_providers: list[str]
    seeded_feeds: int


class PreferencesMeta(Shape):
    """What the settings page needs beside the settings: what there is to choose from."""

    topics: list[PreferencesMetaTopic]
    providers: list[SearchSource]
    provider_labels: dict[str, str]
    learned_interest: list[LearnedInterest]
    llm: LlmInfo | LlmInfoWithAnalysisModel
    demo_mode: bool
    scan_lead_minutes: int


class PreferencesResponse(Shape):
    preferences: Preferences
    meta: PreferencesMeta
    updated_at: str | None  # ISO time


# -- briefs --------------------------------------------------------------------------------------------
class BriefRow(RunWrittenFields, RadarRun):
    """An issue of the daily brief: a finished scan with its result, without the event log."""


class BriefRowTrimmed(BriefRow):
    """One of the older issues: ``result`` carries only the counts, the lines and the date."""

    trimmed: bool


class BriefsResponse(Shape):
    briefs: list[BriefRow | BriefRowTrimmed]

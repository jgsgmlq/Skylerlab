"""The base's answers: the system's status, the models, the usage, the backups, and runs with their events.

A run is serialised in two depths (``serializers.run_brief`` and ``run_detail``) and with four extra keys
when it is a scan, two when it is a slide. Those keys are not there on other runs, so they are their own
shapes: a list of runs is ``list[AnyRun]``, and the reader asks a run which of the three it is by its keys.
"""

from __future__ import annotations

from typing import Any

from app.schemas._base import Shape


# -- status --------------------------------------------------------------------------------------------
class AppInfo(Shape):
    name: str
    version: str
    today: str  # ISO date


class LlmInfo(Shape):
    mode: str
    provider: str
    model: str | None
    base_url: str | None


class LlmInfoWithAnalysisModel(LlmInfo):
    """Set when the analyses run on a model of their own (``Services.describe_llm``)."""

    analysis_model: str | None


class SearchHealth(Shape):
    calls: int
    last_success_at: str | None  # ISO time
    last_error: str | None


class SearchSource(Shape):
    name: str
    label: str
    kind: str
    configured: bool
    requires_key: bool
    notes: str
    health: SearchHealth


class SearchGroups(Shape):
    web: list[str]
    papers: list[str]
    code: list[str]
    models: list[str]
    community: list[str]
    feeds: list[str]
    wechat: list[str]


class StatusCounts(Shape):
    items: int
    items_7d: int
    pending_analysis: int
    opened: int
    reports: int


class RunEventBrief(Shape):
    """An event as a dock line shows it: no ``data``."""

    seq: int
    kind: str
    message: str
    created_at: str  # ISO time


class ActiveRun(Shape):
    id: str
    type: str
    scope: str
    question: str
    status: str
    depth: str
    trigger: str | None
    created_at: str  # ISO time
    started_at: str | None  # ISO time
    last_event: RunEventBrief | None


class SystemStatus(Shape):
    app: AppInfo
    llm: LlmInfo | LlmInfoWithAnalysisModel
    demo_mode: bool
    search: list[SearchSource]
    groups: SearchGroups
    auto_scan: bool
    daily_scan_by: str
    active_runs: list[ActiveRun]
    counts: StatusCounts


class ModelsResponse(Shape):
    models: list[str]


class CitedSource(Shape):
    """An entry as a report, a page, a message or an explainer cites it, numbered as it is cited."""

    n: int
    item_id: str
    title: str
    url: str
    source_name: str
    source_type: str
    published_at: str | None  # ISO time
    snippet: str
    read_depth: str


# -- what a written answer cites ---------------------------------------------------------------------------------


# -- usage and backups ---------------------------------------------------------------------------------------------
class UsageCall(Shape):
    day: str  # ISO date, in the reader's zone
    kind: str
    model: str
    count: int
    tokens: int


class UsageResponse(Shape):
    days: int
    calls: list[UsageCall]


class Backup(Shape):
    name: str
    mb: float
    at: str  # ISO time, the file's own


class BackupsResponse(Shape):
    backups: list[Backup]


# -- runs ----------------------------------------------------------------------------------------------
class Run(Shape):
    """A run of any kind, as the lists show it (``serializers.run_brief``)."""

    id: str
    type: str
    scope: str
    question: str
    status: str
    depth: str
    time_range: str
    preset_id: str | None
    question_id: str | None
    topic_id: str | None
    trigger: str | None
    scheduled_for: str | None  # ISO time
    late_minutes: int | None
    error: str
    created_at: str | None  # ISO time
    started_at: str | None  # ISO time
    finished_at: str | None  # ISO time
    mode: str | None
    items: int | None
    analyzed: int | None
    sources: int
    cited: int | None
    steps: int | None
    has_report: bool
    report_chars: int
    prompt_tokens: int
    completion_tokens: int
    total_tokens: int
    stats: dict[str, Any]


class RadarRun(Run):
    """A scan: the issue's digest and what the last one had (``result`` keys a scan carries)."""

    digest: str
    highlights: int
    proposals: int
    previous: dict[str, Any] | None
    delta: dict[str, Any] | None
    brief: dict[str, Any] | None
    headline: str | None


class SlideRun(Run):
    """One page of a deck being made: which deck and which page."""

    deck_id: str | None
    slide_id: str | None


AnyRun = Run | RadarRun | SlideRun


class RunEvent(Shape):
    seq: int
    kind: str
    message: str
    data: dict[str, Any]
    created_at: str  # ISO time


class RunWrittenFields:
    """What a finished run leaves behind (``serializers.run_detail``). A mixin, listed before the run's own
    class: its fields then follow that class's, which keeps the answer's key order."""

    result: dict[str, Any] | None
    report_md: str
    report_path: str | None


class RunDetailFields(RunWrittenFields):
    events: list[RunEvent]


class RunDetail(RunDetailFields, Run):
    """A run with everything about it."""


class RadarRunDetail(RunDetailFields, RadarRun):
    """A scan with everything about it."""


class SlideRunDetail(RunDetailFields, SlideRun):
    """A page's run with everything about it."""


AnyRunDetail = RunDetail | RadarRunDetail | SlideRunDetail


class RunsResponse(Shape):
    runs: list[AnyRun]


class RunEventsResponse(Shape):
    id: str
    status: str
    error: str
    events: list[RunEvent]

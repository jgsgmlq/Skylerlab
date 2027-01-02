"""What the studio answers: 成稿 read into the tree, decks and their pages, the plan cut from a report, and
the reviews.

A page's ``spec`` is what the editor wrote for the renderer: its keys depend on the kind of page, so it is an
open mapping. ``theme`` and ``fonts`` are what the template carried. Times are ISO strings in UTC.
"""

from __future__ import annotations

from typing import Any

from app.schemas._base import Shape
from app.schemas.base import CitedSource


# -- 成稿 ----------------------------------------------------------------------------------------------
class DocCounts(Shape):
    """What a 成稿 left on the tree."""

    points: int
    cards: int
    stale: int
    cases: int
    sections: int


class DocSectionHead(Shape):
    id: str
    number: str
    title: str
    level: int


class DocRow(Shape):
    """A 成稿 as the list shows it (services/docs.listing)."""

    id: str
    title: str
    url: str
    edition: str
    dated_at: str | None  # ISO date or time, as the document gives it
    imported_at: str  # ISO time
    chars: int
    counts: DocCounts
    sections: list[DocSectionHead]


class DocsResponse(Shape):
    docs: list[DocRow]


# -- decks ---------------------------------------------------------------------------------------------
class DeckBrief(Shape):
    id: str
    title: str
    template_name: str
    ratio: str | None
    pages: int
    keep_template_slides: bool
    count: int
    done: int
    created_at: str  # ISO time
    updated_at: str  # ISO time


class DecksResponse(Shape):
    decks: list[DeckBrief]


class DeckFont(Shape):
    latin: str
    east_asian: str


class DeckSize(Shape):
    width: int | None
    height: int | None


class DeckLayout(Shape):
    name: str | None
    kind: str | None


class DeckSlide(Shape):
    """One page of a deck: ``status`` until it is drawn, then what it says and what it rests on."""

    id: str
    deck_id: str
    position: int
    question: str
    instruction: str
    status: str
    error: str
    spec: dict[str, Any] | None  # what the editor wrote for the renderer; its keys depend on the kind of page
    sources: list[CitedSource]
    run_id: str | None
    mode: str | None
    flags: list[str]
    created_at: str  # ISO time
    updated_at: str  # ISO time


class DeckDetail(DeckBrief):
    theme: dict[str, str]
    fonts: dict[str, DeckFont]
    size: DeckSize
    layouts: list[DeckLayout]
    slides: list[DeckSlide]


class SlideDeck(Shape):
    """The deck a page belongs to, as the page's sheet needs it: what it is drawn with."""

    id: str
    title: str
    ratio: str | None
    theme: dict[str, str]
    fonts: dict[str, DeckFont]
    keep_template_slides: bool
    pages: int
    done: int


class SlideResponse(Shape):
    slide: DeckSlide
    deck: SlideDeck


class PlanPage(Shape):
    """A page the plan cuts from a report's section."""

    question: str
    instruction: str
    chars: int


class PlanTemplate(Shape):
    deck_id: str
    name: str
    ratio: str


class DeckPlan(Shape):
    report_id: str
    title: str
    pages: list[PlanPage]
    templates: list[PlanTemplate]


# -- reviews -------------------------------------------------------------------------------------------
class ReviewRow(Shape):
    """A 回顾: the article and its numbers, as the list shows it."""

    id: str
    days: int
    md: str
    preview: str
    cited: int
    dropped: int
    entries: int
    chars: int
    mode: str
    since: str | None  # ISO time
    until: str | None  # ISO time
    created_at: str | None  # ISO time
    started_at: str | None  # ISO time
    finished_at: str | None  # ISO time
    total_tokens: int
    secs: int | None


class ReviewsResponse(Shape):
    reviews: list[ReviewRow]


class ReviewsWithLatest(ReviewsResponse):
    """Asked with ``days``: the newest review of that range comes as ``latest`` (none if there is none)."""

    latest: ReviewRow | None


class MaterialLine(Shape):
    label: str
    text: str


class ReviewMaterial(Shape):
    """What a 回顾 would be written from: the period and numbered lines of record."""

    days: int
    since: str | None  # ISO time
    until: str | None  # ISO time
    lines: list[MaterialLine]
    entries: int
    notes: int
    chars: int

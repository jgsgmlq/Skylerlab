"""The studio domain over HTTP: the decks built on an uploaded template and their pages, the reviews, and the 成稿
the reader lists, reads and imports on the page. The 成稿 keep the address they always had, under ``/kb/docs``."""

from __future__ import annotations

import json
import re
import shutil
from typing import Any

from fastapi import APIRouter, Depends, File, Form, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api import get_services, get_session
from app.base.utils import squash_ws
from app.models import Deck, KbDoc, Run, Slide
from app.research.router import _guard_capacity
from app.serializers import deck_brief, deck_dict, run_brief, slide_dict
from app.studio import docs as docs_service
from app.studio import imports
from app.studio import reviews as review_service
from app.studio.schemas import (
    DeckDetail,
    DeckPlan,
    DecksResponse,
    DocsResponse,
    ReviewMaterial,
    ReviewsResponse,
    ReviewsWithLatest,
    SlideResponse,
)
from app.studio.slides import pipeline as slides_service
from app.studio.slides import plan as slides_plan

reviews = APIRouter(prefix="/reviews", tags=["reviews"])
decks = APIRouter(prefix="/slides/decks", tags=["slides"])
slides = APIRouter(prefix="/slides", tags=["slides"])
docs = APIRouter(prefix="/kb/docs", tags=["kb"])
# ``routers`` is mounted where api/reviews.py and api/slides.py stood; ``docs`` after the knowledge routers, where
# its four routes stood before they moved here (build_api_router() in app/api/__init__.py).
routers = (reviews, decks, slides)

_OPEN = ("queued", "running")
_ASSET = re.compile(r"^[A-Za-z0-9_-]+\.png$")
_UNSAFE_NAME = re.compile(r'[\\/:*?"<>|\x00-\x1f]+')


class DeckPatch(BaseModel):
    title: str | None = Field(default=None, max_length=200)
    keep_template_slides: bool | None = None


class SlideRequest(BaseModel):
    question: str = Field(min_length=4, max_length=500)
    # what the page should be like, alongside the question: the form to use, what to leave out
    instruction: str = Field(default="", max_length=1000)


class ReviseRequest(BaseModel):
    instruction: str = Field(min_length=2, max_length=1000)
    question: str | None = Field(default=None, max_length=500)


class SlidePatch(BaseModel):
    position: int = Field(ge=1)


def _load_deck(session: Session, deck_id: str) -> Deck:
    deck = session.get(Deck, deck_id)
    if deck is None:
        raise LookupError("这套幻灯片不存在")
    return deck


def _load_slide(session: Session, slide_id: str) -> Slide:
    slide = session.get(Slide, slide_id)
    if slide is None:
        raise LookupError("这一页不存在")
    return slide


# -- decks --------------------------------------------------------------------------
@decks.post("", status_code=201)
async def upload_deck(
    services: Any = Depends(get_services),
    session: Session = Depends(get_session),
    file: UploadFile = File(...),
    title: str | None = Form(default=None),
) -> dict[str, Any]:
    limit = services.settings.max_upload_mb * 1024 * 1024
    data = await file.read(limit + 1)
    if len(data) > limit:
        raise ValueError(f"模板太大，请上传 {services.settings.max_upload_mb} MB 以内的文件")
    deck = slides_service.create_deck(
        session, services, data=data, filename=file.filename or "template.pptx", title=title or ""
    )
    return deck_dict(deck)


@decks.get("/plan/{report_id}", response_model=DeckPlan)
def deck_plan(report_id: str, session: Session = Depends(get_session)) -> dict[str, Any]:
    """「做成演示」: the page plan cut from the report, and the templates the decks keep so far."""
    run = session.get(Run, report_id)
    if run is None:
        raise LookupError("报告不存在")
    templates, seen = [], set()
    for deck in session.execute(select(Deck).order_by(Deck.created_at.desc())).scalars():
        if deck.template_name and deck.template_name not in seen:
            seen.add(deck.template_name)
            templates.append(
                {"deck_id": deck.id, "name": deck.template_name, "ratio": (deck.meta or {}).get("ratio") or ""}
            )
    return {"report_id": run.id, **slides_plan.from_report(run), "templates": templates}


@decks.post("/from-report", status_code=202)
async def deck_from_report(
    services: Any = Depends(get_services),
    session: Session = Depends(get_session),
    report_id: str = Form(...),
    pages: str = Form(...),
    title: str | None = Form(default=None),
    template_deck_id: str | None = Form(default=None),
    file: UploadFile | None = File(default=None),
) -> dict[str, Any]:
    """Make a deck from a report: the template is an uploaded file or the one another deck keeps; each page
    chosen from the plan is one run, and they start together."""
    run = session.get(Run, report_id)
    if run is None:
        raise LookupError("报告不存在")
    try:
        chosen = json.loads(pages)
    except json.JSONDecodeError as exc:
        raise ValueError("页面计划的格式不对") from exc
    wanted = []
    for row in chosen if isinstance(chosen, list) else []:
        question = squash_ws(str((row or {}).get("question", ""))) if isinstance(row, dict) else ""
        if len(question) >= 4:
            wanted.append({"question": question[:500], "instruction": str(row.get("instruction", ""))[:1000]})
    if not wanted:
        raise ValueError("至少勾一页")
    wanted = wanted[: slides_plan.MAX_PAGES]
    _guard_capacity(services, session)
    upload, template_deck = None, None
    if file is not None and file.filename:
        limit = services.settings.max_upload_mb * 1024 * 1024
        data = await file.read(limit + 1)
        if len(data) > limit:
            raise ValueError(f"模板太大，请上传 {services.settings.max_upload_mb} MB 以内的文件")
        upload = (data, file.filename)
    elif template_deck_id:
        template_deck = session.get(Deck, template_deck_id)
        if template_deck is None:
            raise LookupError("那套演示不在了")
    else:
        raise ValueError("选一个模板，或者上传一个")
    deck, runs = slides_plan.make_deck(
        services,
        session,
        run=run,
        pages=wanted,
        title=squash_ws(title or "") or f"{slides_plan.from_report(run)['title']} · 演示",
        template_deck=template_deck,
        upload=upload,
    )
    return {"deck": deck_dict(deck), "runs": [run_brief(new) for new in runs]}


@decks.get("", response_model=DecksResponse)
def list_decks(session: Session = Depends(get_session)) -> dict[str, Any]:
    rows = session.execute(select(Deck).order_by(Deck.updated_at.desc())).scalars()
    return {"decks": [deck_brief(row) for row in rows]}


@decks.get("/{deck_id}", response_model=DeckDetail)
def get_deck(deck_id: str, session: Session = Depends(get_session)) -> dict[str, Any]:
    return deck_dict(_load_deck(session, deck_id))


@decks.patch("/{deck_id}")
def patch_deck(deck_id: str, body: DeckPatch, session: Session = Depends(get_session)) -> dict[str, Any]:
    deck = _load_deck(session, deck_id)
    if body.title is not None:
        deck.title = squash_ws(body.title)[:200]
    if body.keep_template_slides is not None:
        deck.keep_template_slides = body.keep_template_slides
    return deck_dict(deck)


@decks.delete("/{deck_id}", status_code=204)
def delete_deck(deck_id: str, services: Any = Depends(get_services), session: Session = Depends(get_session)) -> None:
    deck = _load_deck(session, deck_id)
    if any(slide.status in _OPEN for slide in deck.slides):
        raise ValueError("这套幻灯片里还有页面在生成，先取消再删除")
    session.delete(deck)
    session.commit()  # the files go only once the row is gone for good
    shutil.rmtree(slides_service.deck_dir(services.settings, deck_id), ignore_errors=True)


@decks.post("/{deck_id}/slides", status_code=202)
def add_slide(
    deck_id: str, body: SlideRequest, services: Any = Depends(get_services), session: Session = Depends(get_session)
) -> dict[str, Any]:
    """Make one more page for the deck. The run does the work; the page's row is there from the start."""
    _guard_capacity(services, session)
    deck = _load_deck(session, deck_id)
    run, slide = slides_service.request_slide(session, deck, question=body.question, instruction=body.instruction)
    slides_service.start(services, run)
    return {"run": run_brief(run), "slide": slide_dict(slide)}


@decks.get(
    "/{deck_id}/download",
    responses={
        200: {
            "content": {
                'application/vnd.openxmlformats-officedocument.presentationml.presentation': {
                    "schema": {"type": "string", "format": "binary"}
                }
            }
        }
    },
)
def download_deck(
    deck_id: str, services: Any = Depends(get_services), session: Session = Depends(get_session)
) -> FileResponse:
    """The deck as one PowerPoint file, written at the moment it is asked for."""
    deck = _load_deck(session, deck_id)
    path = slides_service.export_deck(services, deck)
    name = _UNSAFE_NAME.sub("-", deck.title or "幻灯片").strip(" .") or "幻灯片"
    return FileResponse(
        path,
        media_type="application/vnd.openxmlformats-officedocument.presentationml.presentation",
        filename=f"{name}.pptx",
    )


@decks.get(
    "/{deck_id}/assets/{name}",
    responses={200: {"content": {"image/png": {"schema": {"type": "string", "format": "binary"}}}}},
)
def deck_asset(deck_id: str, name: str, services: Any = Depends(get_services)) -> FileResponse:
    """A figure captured from a source page for a page of the deck."""
    if not _ASSET.match(name):
        raise LookupError("文件不存在")
    path = slides_service.assets_dir(services.settings, deck_id) / name
    if not path.is_file():
        raise LookupError("文件不存在")
    return FileResponse(path, media_type="image/png", headers={"Cache-Control": "private, max-age=86400"})


# -- pages --------------------------------------------------------------------------
@slides.get("/{slide_id}", response_model=SlideResponse)
def get_slide(slide_id: str, session: Session = Depends(get_session)) -> dict[str, Any]:
    """One page with what it is drawn with, for the sheet it is read in."""
    slide = _load_slide(session, slide_id)
    deck = _load_deck(session, slide.deck_id)
    meta = deck.meta or {}
    return {
        "slide": slide_dict(slide),
        "deck": {
            "id": deck.id,
            "title": deck.title,
            "ratio": meta.get("ratio"),
            "theme": meta.get("theme") or {},
            "fonts": meta.get("fonts") or {},
            "keep_template_slides": deck.keep_template_slides,
            "pages": meta.get("pages", 0),
            "done": sum(1 for row in deck.slides if row.status == "completed" and row.spec),
        },
    }


@slides.post("/{slide_id}/revise", status_code=202)
def revise_slide(
    slide_id: str, body: ReviseRequest, services: Any = Depends(get_services), session: Session = Depends(get_session)
) -> dict[str, Any]:
    """Make a page again, in its place, with ``instruction`` saying what should change."""
    _guard_capacity(services, session)
    slide = _load_slide(session, slide_id)
    deck = _load_deck(session, slide.deck_id)
    run, slide = slides_service.request_slide(
        session,
        deck,
        question=(body.question or slide.question),
        slide=slide,
        instruction=body.instruction,
    )
    slides_service.start(services, run)
    return {"run": run_brief(run), "slide": slide_dict(slide)}


@slides.patch("/{slide_id}")
def patch_slide(slide_id: str, body: SlidePatch, session: Session = Depends(get_session)) -> dict[str, Any]:
    """Move a page to ``position`` (counted from 1); the others make room."""
    slide = _load_slide(session, slide_id)
    deck = _load_deck(session, slide.deck_id)
    others = sorted((row for row in deck.slides if row.id != slide.id), key=lambda row: row.position)
    position = max(1, min(body.position, len(others) + 1))
    ordered = [*others[: position - 1], slide, *others[position - 1 :]]
    for index, row in enumerate(ordered, start=1):
        row.position = index
    session.flush()
    return slide_dict(slide)


@slides.delete("/{slide_id}", status_code=204)
def delete_slide(slide_id: str, session: Session = Depends(get_session)) -> None:
    slide = _load_slide(session, slide_id)
    if slide.status in _OPEN:
        raise ValueError("这一页正在生成，先取消再删除")
    deck = _load_deck(session, slide.deck_id)
    session.delete(slide)
    session.flush()
    # the deleted row is still in the relationship until the session refreshes, so it is left out by hand
    remaining = sorted((row for row in deck.slides if row.id != slide_id), key=lambda row: row.position)
    for index, row in enumerate(remaining, start=1):
        row.position = index


# -- reviews -------------------------------------------------------------------------
class ReviewRequest(BaseModel):
    days: int = 30


@reviews.get("", response_model=ReviewsResponse | ReviewsWithLatest)
def list_reviews(days: int | None = None, limit: int = 20, session: Session = Depends(get_session)) -> dict[str, Any]:
    """Finished reviews, newest first; with ``days``, the newest of that range as ``latest`` too."""
    listing = review_service.listing(session, limit)
    data: dict[str, Any] = {"reviews": listing}
    if days is not None:
        latest = review_service.latest(session, days)
        data["latest"] = review_service.review_dict(latest) if latest is not None else None
    return data


@reviews.get("/material", response_model=ReviewMaterial)
def material(days: int, session: Session = Depends(get_session)) -> dict[str, Any]:
    """What a review of ``days`` days would be written from: the numbered facts as the model sees them, and how
    many entries it may cite. No model call."""
    data = review_service.collect(session, days=days)
    return {
        "days": days,
        "since": data["since"],
        "until": data["until"],
        "lines": [{"label": label, "text": sentence} for label, sentence in data["lines"]],
        "entries": len(data["entries"]),
        "notes": len(data["notes"]),
        "chars": len(review_service.user_prompt(data)),
    }


@reviews.post("", status_code=202)
def start_review(
    body: ReviewRequest, services: Any = Depends(get_services), session: Session = Depends(get_session)
) -> dict[str, Any]:
    _guard_capacity(services, session)
    run = review_service.enqueue(services, session, days=body.days)
    return {"run": run_brief(run)}


# -- the 成稿 on the page --------------------------------------------------------------
@docs.get("", response_model=DocsResponse)
def get_docs(session: Session = Depends(get_session)) -> dict[str, Any]:
    return docs_service.listing(session)


@docs.get("/{doc_id}")
def get_doc(doc_id: str, session: Session = Depends(get_session)) -> dict[str, Any]:
    doc = session.get(KbDoc, doc_id)
    if doc is None:
        raise LookupError("成稿不存在")
    return docs_service.detail(session, doc)


class DocImport(BaseModel):
    markdown: str = Field(min_length=imports.MIN_CHARS, max_length=400_000)
    url: str = Field(default="", max_length=500)  # an address imported before is read again in place
    edition: str = Field(default="", max_length=60)


@docs.post("", status_code=202)
def import_doc(
    body: DocImport, services=Depends(get_services), session: Session = Depends(get_session)
) -> dict[str, Any]:
    """「导入成稿」: the text is put in the database and read with the model as a run the task panel follows."""
    _guard_capacity(services, session)
    run = imports.enqueue(services, session, markdown=body.markdown, url=body.url, edition=body.edition)
    return {"run": run_brief(run)}


@docs.get("/{doc_id}/text")
def get_doc_text(doc_id: str, session: Session = Depends(get_session)) -> dict[str, Any]:
    doc = session.get(KbDoc, doc_id)
    if doc is None:
        raise LookupError("成稿不存在")
    return docs_service.text(session, doc)

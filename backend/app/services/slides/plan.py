"""A deck made from a report: the page plan is cut from the report's sections — a section's heading is the
question its page answers, the section's first sentences are what the page should say — and the pages are made
one by one from a template onto a new deck. No model writes the plan; the reader ticks the pages to make."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from sqlalchemy.orm import Session

from app.base.events import log_activity
from app.base.utils import squash_ws, truncate
from app.models import Deck, Run
from app.services.slides import pipeline as slides_service

MAX_PAGES = 20
SKIP = ("参考来源", "引用", "reference", "references", "方法论", "方法说明", "附录", "说明")


def from_report(run: Run) -> dict[str, Any]:
    """The plan: the report's title and one page per section that says something."""
    if run.type != "research" or run.status != "completed" or not run.report_md:
        raise ValueError("这份报告还没有写成，做不了演示")
    title, sections = "", []
    head: str | None = None
    body: list[str] = []
    for line in run.report_md.splitlines():
        found = re.match(r"^(#{1,3})\s+(.+)$", line.strip())
        if found:
            if head is not None and body:
                sections.append((head, "\n".join(body).strip()))
            text = squash_ws(found.group(2))
            if found.group(1) == "#" and not title:
                title, head, body = text, None, []
            else:
                head, body = text, []
        elif head is not None:
            body.append(line)
    if head is not None and body:
        sections.append((head, "\n".join(body).strip()))
    title = title or run.question
    pages = []
    for head, text in sections:
        if not text or squash_ws(head).lower().startswith(SKIP):
            continue
        question = truncate(squash_ws(head).replace("#", ""), 500)
        if len(question) < 4:
            question = f"{question}：这一节讲了什么"
        excerpt = truncate(squash_ws(re.sub(r"[*_`#>|]", " ", text)), 600)
        pages.append(
            {
                "question": question,
                "instruction": truncate(f"按报告《{truncate(title, 40)}》这一节写的内容讲：{excerpt}", 1000),
                "chars": len(text),
            }
        )
    if not pages:
        excerpt = truncate(squash_ws(re.sub(r"[*_`#>|]", " ", run.report_md)), 600)
        pages = [
            {
                "question": truncate(run.question, 500),
                "instruction": truncate(f"按报告《{truncate(title, 40)}》的结论讲：{excerpt}", 1000),
                "chars": len(run.report_md),
            }
        ]
    return {"title": title, "pages": pages[:MAX_PAGES]}


def make_deck(
    services: Any,
    session: Session,
    *,
    run: Run,
    pages: list[dict[str, Any]],
    title: str,
    template_deck: Deck | None = None,
    upload: tuple[bytes, str] | None = None,
) -> tuple[Deck, list[Run]]:
    """A new deck on the template (an uploaded file, or the one another deck keeps), one run a page, all started
    at once so the pool makes them two at a time while the deck page shows them coming."""
    if upload is not None:
        data, filename = upload
    else:
        if template_deck is None:
            raise ValueError("选一个模板，或者上传一个")
        path: Path = slides_service.deck_dir(services.settings, template_deck.id) / "template.pptx"
        if not path.exists():
            raise LookupError("那套演示的模板文件不在了")
        data, filename = path.read_bytes(), template_deck.template_name
    deck = slides_service.create_deck(session, services, data=data, filename=filename, title=title)
    deck.meta = {**(deck.meta or {}), "report_id": run.id}
    session.flush()
    runs = []
    for page in pages:
        new, _slide = slides_service.request_slide(
            session, deck, question=page["question"], instruction=page.get("instruction", "")
        )
        slides_service.start(services, new)
        runs.append(new)
    log_activity(
        session,
        "slides",
        f"从报告做演示：{title[:80]}",
        {"deck_id": deck.id, "report_id": run.id, "pages": len(runs)},
    )
    session.commit()
    return deck, runs

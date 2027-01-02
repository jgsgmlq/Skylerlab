"""线索 (leads): a direction worth a closer look, proposed by the machine while a run works.

Leads are the research domain's to write (ADR 0014): the pipeline that runs a scan, and a research run when it
finishes, both ask here instead of adding the row themselves. A lead is written once: a new one whose title is
that of a lead still ``new``, capitalisation aside, is not a second row. A lead the reader writes by hand on the
page is the router's, with no such check."""

from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import Lead, Run


def add_lead(session: Session, title: str, reason: str, source_run_id: str) -> tuple[Lead, bool]:
    """A lead the machine proposes during a run: a new row, unless a lead with the same title (capitalisation
    aside) is still new. Returns the row and whether it was written now."""
    existing = (
        session.execute(select(Lead).where(func.lower(Lead.title) == title.lower(), Lead.status == "new"))
        .scalars()
        .first()
    )
    if existing is not None:
        return existing, False
    row = Lead(title=title, reason=reason, origin="ai", status="new", source_run_id=source_run_id)
    session.add(row)
    session.flush()
    return row, True


def add_proposals(session: Session, run: Run, proposals: list[dict[str, str]]) -> None:
    """The leads among what a research run's agent proposed: the ``extension`` ones, each through ``add_lead``. A
    title is cut to 500 characters and a reason to 1,000, what a lead holds."""
    for proposal in proposals:
        if proposal.get("type") != "extension":
            continue
        title = proposal.get("title", "")
        if title:
            add_lead(session, title[:500], proposal.get("reason", "")[:1000], run.id)
    session.flush()

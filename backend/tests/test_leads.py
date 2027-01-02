"""A lead the machine proposes is the research domain's to write (ADR 0014): the pipeline that runs a scan and a
research run both ask here instead of writing the row themselves."""

from __future__ import annotations

from sqlalchemy import select

from app.models import Lead, Run
from app.research.leads import add_lead, add_proposals


def test_a_lead_is_written_once_however_its_title_is_spelled(services):
    with services.db.session() as session:
        row, created = add_lead(session, "Memory for agents", "three teams built one", "01RUN")
        again, second = add_lead(session, "memory for AGENTS", "another reason", "01RUN2")
        assert created and not second, "the same title, capitalisation aside, is not a second lead"
        assert again.id == row.id and again.source_run_id == "01RUN"
        assert (row.status, row.origin) == ("new", "ai")

        # a lead that is no longer new does not hold its title
        row.status = "done"
        another, third = add_lead(session, "Memory for agents", "yet another reason", "01RUN3")
        assert third and another.id != row.id
        session.rollback()


def test_a_research_runs_proposals_become_leads_through_the_same_door(services):
    with services.db.session() as session:
        run = Run(type="research", question="Agent 记忆该怎么评测？", status="completed")
        session.add(run)
        session.flush()
        first, _ = add_lead(session, "Memory for agents", "an article said so", "01RUN")
        add_proposals(
            session,
            run,
            [
                # the same title as the scan's lead, in other capitalisation: not a second lead
                {"type": "extension", "title": "MEMORY FOR AGENTS", "reason": "the run says it too"},
                {"type": "extension", "title": "Forgetting curves", "reason": "nothing on the tree yet"},
                # what a lead holds: 500 characters of title, 1,000 of reason
                {"type": "extension", "title": "长" * 600, "reason": "理" * 1200},
                {"type": "question", "title": "Not a lead", "reason": "a tracked question instead"},
                {"type": "extension", "title": "", "reason": "nothing to name it by"},
            ],
        )
        leads = session.execute(select(Lead).order_by(Lead.created_at)).scalars().all()
        assert [lead.title for lead in leads] == ["Memory for agents", "Forgetting curves", "长" * 500]
        assert leads[0].id == first.id and [lead.source_run_id for lead in leads[1:]] == [run.id, run.id]
        assert leads[2].reason == "理" * 1000 and {lead.origin for lead in leads} == {"ai"}
        session.rollback()

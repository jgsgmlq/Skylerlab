"""A lead the machine proposes is the research domain's to write (ADR 0014): the pipeline that runs a scan asks
here instead of writing the row itself."""

from __future__ import annotations

from app.services.research import add_lead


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

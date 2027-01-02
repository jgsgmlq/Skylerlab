"""Which way the code may depend (ADR 0014). Since B5b no import goes against the direction (`docs/目标结构.md`
§6 kept the list of what was still the wrong way, batch by batch, until it was empty); one that appears is a
failure."""

from __future__ import annotations

from tests.architecture import commits_in_routers, violations

COMMITS_IN_ROUTERS: set[tuple[str, str]] = {
    # get_session commits once at the end of a request (the rule's first case); delete_deck's files go only once
    # the row is gone for good.
    ("app.api.__init__", "get_session"),
    ("app.studio.router", "delete_deck"),
}


def test_no_import_goes_against_the_direction():
    assert violations() == set(), "an import against the direction"


def test_a_router_does_not_commit():
    assert commits_in_routers() == COMMITS_IN_ROUTERS

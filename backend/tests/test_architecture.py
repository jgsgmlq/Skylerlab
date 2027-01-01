"""Which way the code may depend (ADR 0014). The list of exceptions is what is still the wrong way today and
shrinks batch by batch: a new entry is a failure, and so is one that no longer happens (`docs/目标结构.md` §6)."""

from __future__ import annotations

from tests.architecture import commits_in_routers, violations

EXCEPTIONS: set[str] = {
    # 8 today (2027-01-01), one group (docs/目标结构.md §6). The other three are empty since B4: the base depends
    # on no domain (the registries), no domain imports the demo stand-in or the seed (Services.demo), no service
    # takes a response shape (the response models).
    # 域依赖更高的域：8。一个域依赖比它高的域，都在每日扫描这条线上（B5 起搬后半段时解）
    "app.services.analysis -> app.services.kb",
    "app.services.analysis -> app.services.knowledge",
    "app.services.analysis -> app.services.signal",
    "app.services.backlog -> app.services.signal",
    "app.services.brief -> app.services.docs",
    "app.services.brief -> app.services.kb",
    "app.services.radar -> app.services.knowledge",
    "app.services.radar -> app.services.synthesis",
}


COMMITS_IN_ROUTERS: set[tuple[str, str]] = {
    # get_session commits once at the end of a request (the rule's first case); delete_deck's files go only once
    # the row is gone for good.
    ("app.api.__init__", "get_session"),
    ("app.api.slides", "delete_deck"),
}


def test_no_import_goes_against_the_direction_unless_it_is_on_the_list():
    found = violations()
    assert found - EXCEPTIONS == set(), "new imports against the direction"
    assert EXCEPTIONS - found == set(), "entries on the list that no longer happen: take them off"


def test_a_router_does_not_commit():
    assert commits_in_routers() == COMMITS_IN_ROUTERS

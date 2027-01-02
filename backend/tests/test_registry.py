"""The base's registries and what assembly puts into them (ADR 0014). The base reads; collect, the domains and the
pipeline register; a process that built its services finds every key filled."""

from __future__ import annotations

from collections.abc import Iterator

import pytest

from app import registration
from app.base.registry import (
    AFTER_PREFERENCES_CHANGE,
    AGENT_TOOLS,
    RUN_KINDS,
    SITES,
    Registry,
    host_publisher,
    site_of,
)
from app.collect.publishers import PUBLISHERS
from app.container import Services
from app.pipeline import demo
from app.research import tools

WECHAT = "mp.weixin.qq.com"


@pytest.fixture
def assembled() -> Iterator[None]:
    """Registration as a running server has it, also after an earlier test took it apart."""
    registration.register_all()
    yield


def test_a_key_holds_one_thing():
    registry: Registry[object] = Registry("试")
    registry.register("a", len)
    registry.register("a", len)  # the same thing again: assembly runs on every build of the services
    with pytest.raises(ValueError, match="试里「a」登记过了另一样东西"):
        registry.register("a", print)
    assert registry.get("missing") is None and registry.names() == ["a"]
    with pytest.raises(LookupError, match="先运行 app.registration.register_all()"):
        registry.require("missing")


def test_a_publisher_is_found_by_its_host_and_its_subdomains(assembled):
    owner = next(publisher for publisher in PUBLISHERS if publisher.hosts)
    host = owner.hosts[0]
    assert host_publisher(f"https://{host}/post") == owner.key
    assert host_publisher(f"https://blog.{host}/post") == owner.key
    assert host_publisher("https://example.org/post") == ""
    assert {name for name in SITES.names() if SITES.get(name).publisher} == {
        host for publisher in PUBLISHERS for host in publisher.hosts
    }


def test_the_wechat_site_is_found_by_its_address_or_by_its_markup(assembled):
    by_address = site_of(f"https://{WECHAT}/s/abc")
    by_markup = site_of("", '<html><div id="js_content">正文</div></html>')
    assert by_address is by_markup is SITES.require(WECHAT)
    assert site_of("https://example.org/post") is None
    assert site_of("", "<html><body>别的站</body></html>") is None


def test_a_site_that_only_belongs_to_a_publisher_answers_the_rest_with_nothing(assembled):
    host = next(publisher for publisher in PUBLISHERS if publisher.hosts).hosts[0]
    site = SITES.require(host)
    assert site.page_account("<html></html>") == "" and site.page_date("<html></html>") is None
    assert site.page_complete("x") and site.swept() == [] and site.account_publisher("anyone") == ""


def test_what_assembly_registers(assembled):
    assert set(RUN_KINDS.names()) == {"radar", "research", "synthesis", "review", "slide"}
    assert all(RUN_KINDS.require(name).retry is not None for name in RUN_KINDS.names())
    assert AGENT_TOOLS.names() == ["default"] and AGENT_TOOLS.require("default") is tools.tools_for
    assert AFTER_PREFERENCES_CHANGE.names() == ["ranking"]
    wechat = SITES.require(WECHAT)
    assert {p.key for p in wechat.swept()} == {p.key for p in PUBLISHERS if p.swept}
    with_accounts = next(publisher for publisher in PUBLISHERS if publisher.accounts)
    assert wechat.account_publisher(with_accounts.accounts[0]) == with_accounts.key
    assert wechat.account_publisher("") == "" and wechat.account_publisher(None) == ""


def test_without_assembly_nothing_is_registered():
    registration.forget_all()
    try:
        assert RUN_KINDS.names() == AGENT_TOOLS.names() == SITES.names() == AFTER_PREFERENCES_CHANGE.names() == []
        assert host_publisher("https://openai.com/") == ""
        with pytest.raises(LookupError):
            AGENT_TOOLS.require("default")
    finally:
        registration.register_all()


def test_the_services_hand_out_the_demo_stand_in(services: Services):
    assert services.demo is demo and callable(services.demo.analyze_item)
    assert services.is_demo  # the stand-in is what the demo mode runs with

from __future__ import annotations

import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.base.config import Settings, load_settings
from app.base.llm.base import BaseLLM
from app.container import Services
from app.main import create_app
from app.models import Feed
from app.registration import register_all
from tests.fixtures import MockWeb

TEST_FEED = "https://blog.example.com/feed.xml"


def use_test_feeds(app: Any) -> None:
    """Replace the seeded real feeds with one mocked feed so tests never touch the network."""
    with app.state.services.db.session() as session:
        for feed in session.execute(select(Feed)).scalars():
            feed.enabled = False
        session.add(Feed(url=TEST_FEED, name="Example AI Blog", enabled=True, origin="user"))
        session.commit()


@pytest.fixture(autouse=True, scope="session")
def registered() -> None:
    """Building the services fills the base's registries (``Services.build()``); a test that builds a base module by
    hand finds them filled too, as a server or a command would."""
    register_all()


@pytest.fixture(autouse=True)
def fast_network(monkeypatch) -> None:
    """arXiv asks for a 3 s pause between requests and every source waits before a retry; tests reach neither."""
    monkeypatch.setattr("app.base.search.arxiv.ArxivProvider.min_interval", 0)
    monkeypatch.setattr("app.base.search.base.SearchProvider.retry_delay", 0)
    monkeypatch.setattr("app.base.llm.openai_compat.AFTER_TIMEOUT", 0.0)


@pytest.fixture
def web() -> MockWeb:
    return MockWeb()


@pytest.fixture
def settings(tmp_path) -> Settings:
    return load_settings(
        data_dir=tmp_path / "data",
        database_path=tmp_path / "data" / "hub.db",
        frontend_dist=tmp_path / "no-dist",
        log_level="WARNING",
        llm_provider="demo",
        tavily_api_key=None,
        tavily_fallback_key=None,
        zhipu_search_api_key=None,
        github_token=None,
        chrome_path="off",  # no browser is started from a test
    )


@pytest.fixture
def services(settings: Settings, web: MockWeb) -> Services:
    built = Services.build(settings, http=web.client(), url_resolver=web.resolver)
    built.db.ensure_schema()
    yield built
    built.close()


@pytest.fixture
def client(settings: Settings, web: MockWeb) -> Iterator[TestClient]:
    app = create_app(
        settings, services=Services.build(settings, http=web.client(), url_resolver=web.resolver), start_scheduler=False
    )
    with TestClient(app) as test_client:
        use_test_feeds(app)
        yield test_client
    app.state.services.close()


@pytest.fixture
def make_client(settings: Settings, web: MockWeb) -> Callable[..., Any]:
    """Build an app around a model double supplied by the test."""

    @contextmanager
    def factory(llm: BaseLLM) -> Iterator[tuple[TestClient, BaseLLM]]:
        app = create_app(
            settings,
            services=Services.build(settings, http=web.client(), llm=llm, url_resolver=web.resolver),
            start_scheduler=False,
        )
        with TestClient(app) as test_client:
            use_test_feeds(app)
            yield test_client, llm
        app.state.services.close()

    return factory


def start_scan(client: TestClient, **body: Any) -> dict[str, Any]:
    """Start a scan the way the scheduler and 深挖 do. Since ADR 0009 the API has no route that starts one by
    hand, so a test goes to the service."""
    from app.collect import radar
    from app.pipeline import scan
    from app.serializers import run_brief

    services = client.app.state.services
    with services.db.session() as session:
        run = radar.create_scan(session, **body)
        scan.start_scan(services, run)
        return run_brief(run)


def wait_run(client: TestClient, run_id: str, timeout: float = 30.0) -> dict[str, Any]:
    deadline = time.time() + timeout
    status: dict[str, Any] = {}
    while time.time() < deadline:
        status = client.get(f"/api/runs/{run_id}/events").json()
        if status["status"] not in ("queued", "running"):
            return status
        time.sleep(0.1)
    raise AssertionError(f"run {run_id} did not finish: {status}")

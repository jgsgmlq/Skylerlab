"""Opening the Hub fetches the followed feeds: what it brings in, what it leaves alone, and how the
home page counts it."""

from __future__ import annotations

import time
from datetime import timedelta

import pytest
from sqlalchemy import select

from app.base.utils import utcnow
from app.models import Feed, HomeVisit, Item, ItemMention
from app.services import poll
from tests.conftest import TEST_FEED


@pytest.fixture(autouse=True)
def fresh():
    poll.reset()
    yield
    poll.reset()


def test_opening_the_hub_brings_in_what_the_feeds_published(client):
    first = client.post("/api/feeds/poll").json()
    assert first["skipped"] is False and first["added"] == 1 and first["found"] == 1 and first["feeds"] == 1
    assert first["timed_out"] == [] and first["failed"] == {}
    with client.app.state.services.db.session() as session:
        assert [item.title for item in session.execute(select(Item)).scalars()] == ["Introducing Example Model 3"]
        feed = session.execute(select(Feed).where(Feed.url == TEST_FEED)).scalar_one()
        assert feed.last_status == "ok" and feed.last_fetched_at is not None

    again = client.post("/api/feeds/poll").json()  # the same opening, or one a moment later
    assert again["skipped"] is True and again["reason"] == "recent"


def test_what_the_library_already_has_is_not_counted_again(client):
    assert client.post("/api/feeds/poll").json()["added"] == 1
    poll.reset()
    again = client.post("/api/feeds/poll").json()
    assert again["added"] == 0 and again["found"] == 1  # seen, and left as it was


def test_the_poll_leaves_no_sighting_on_an_article_the_library_holds(client):
    client.post("/api/feeds/poll")
    poll.reset()
    client.post("/api/feeds/poll")
    poll.reset()
    client.post("/api/feeds/poll")
    with client.app.state.services.db.session() as session:
        item = session.execute(select(Item)).scalars().one()
        sightings = session.execute(select(ItemMention).where(ItemMention.item_id == item.id)).scalars()
        # one sighting, from the poll that brought it in: the two after it left nothing
        assert [mention.query for mention in sightings] == ["poll"]
        assert item.mention_count == 1


def test_the_home_page_counts_what_the_poll_brought_in(client):
    assert client.get("/api/dashboard").json()["since"] is None  # the first visit has nothing before it
    with client.app.state.services.db.session() as session:
        visit = session.execute(select(HomeVisit).where(HomeVisit.id == 1)).scalar_one()
        visit.seen_at = utcnow() - timedelta(minutes=31)  # the reader was away for half an hour
        session.commit()

    assert client.post("/api/feeds/poll").json()["added"] == 1
    since = client.get("/api/dashboard").json()["since"]
    assert since["new_items"] == 1 and since["briefs"] == 0


def test_the_poll_does_nothing_when_feeds_are_switched_off(client):
    client.put("/api/preferences", json={"enabled_providers": ["arxiv"]})
    answer = client.post("/api/feeds/poll").json()
    assert answer["skipped"] is True and answer["reason"] == "off"


def test_a_feed_that_does_not_answer_in_time_is_left_for_next_time(client, monkeypatch):
    with client.app.state.services.db.session() as session:
        session.add(Feed(url="https://blog.example.com/slow.xml", name="Slow Blog", enabled=True, origin="user"))
        session.commit()
    provider = client.app.state.services.search.providers["feeds"]
    fetch = provider.fetch_feed

    def slow(url: str):
        if "slow" in url:
            time.sleep(0.5)
        return fetch(url)

    monkeypatch.setattr(provider, "fetch_feed", slow)
    with client.app.state.services.db.session() as session:
        answer = poll.poll_feeds(client.app.state.services, session, timeout=0.2)
    assert answer["added"] == 1 and answer["feeds"] == 1
    assert answer["timed_out"] == ["Slow Blog"] and answer["failed"] == {}
    with client.app.state.services.db.session() as session:
        slow_feed = session.execute(select(Feed).where(Feed.name == "Slow Blog")).scalar_one()
        assert slow_feed.last_status == "unknown" and slow_feed.last_fetched_at is None  # not judged on one slow answer


def test_a_feed_that_is_down_is_reported_and_keeps_its_error(client):
    with client.app.state.services.db.session() as session:
        session.add(Feed(url="https://blog.example.com/missing.xml", name="Gone Blog", enabled=True, origin="user"))
        session.commit()
    answer = client.post("/api/feeds/poll").json()
    assert answer["added"] == 1 and answer["failed"] == {"Gone Blog": "返回 HTTP 404"}
    with client.app.state.services.db.session() as session:
        gone = session.execute(select(Feed).where(Feed.name == "Gone Blog")).scalar_one()
        assert gone.last_status == "error" and gone.last_error == "返回 HTTP 404"

"""What the new front end reads: the item list's filters, the brief list, the model's account and backups."""

from __future__ import annotations

import re
import sqlite3
from datetime import timedelta
from pathlib import Path

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.base.utils import utcnow
from app.models import Item, KbCase, KbDoc, KbDocRef, KbDocSection, KbNode, KbPoint, KbProposal, ModelCall, Run


def _probe(session: Session, n: int, **columns) -> Item:
    row = Item(url=f"https://probe.example/{n}", url_key=f"probe-{n}", title=f"Filter probe {n}", **columns)
    session.add(row)
    session.flush()
    return row


def test_a_document_is_listed_by_its_sections_and_read_with_its_text_and_references(client, services):
    with services.db.session() as session:
        doc = KbDoc(title="怎么做好评测", url="https://example.org/eval")
        session.add(doc)
        session.flush()
        session.add_all(
            [
                KbDocSection(doc_id=doc.id, number="1", title="开头", level=1, sort_order=0, text="第一段的正文。"),
                KbDocSection(doc_id=doc.id, number="2", title="方法", level=2, sort_order=1, text="第二段的正文。"),
                KbDocRef(doc_id=doc.id, n=1, title="A source", url="https://example.org/a", note="某人，2026"),
            ]
        )
        session.commit()
        doc_id = doc.id

    listed = client.get("/api/kb/docs").json()["docs"][0]
    assert [section["title"] for section in listed["sections"]] == ["开头", "方法"]
    assert "text" not in listed["sections"][0]  # the list carries titles, the text is read when the 成稿 is opened

    page = client.get(f"/api/kb/docs/{doc_id}/text").json()
    assert page["title"] == "怎么做好评测"
    assert [(section["number"], section["text"]) for section in page["sections"]] == [
        ("1", "第一段的正文。"),
        ("2", "第二段的正文。"),
    ]
    assert (page["sections"][0]["points"], page["sections"][0]["cards"]) == (0, 0)
    assert page["refs"] == [
        {"n": 1, "title": "A source", "url": "https://example.org/a", "note": "某人，2026", "item_id": None}
    ]
    assert client.get("/api/kb/docs/none/text").status_code == 404


def _titles(client: TestClient, **params: str) -> set[str]:
    params.setdefault("q", "Filter probe")
    params["page_size"] = "100"
    return {row["title"] for row in client.get("/api/items", params=params).json()["items"]}


def test_the_item_list_filters_by_full_text_tree_focus_and_opening(client, services):
    with services.db.session() as session:
        full = _probe(session, 1, content_status="fulltext")
        snippet = _probe(session, 2, content_status="snippet")
        _probe(session, 3, focus="eval", opened_at=utcnow())
        _probe(session, 4, content_status="none", first_hand=True)
        card = KbNode(name="A card for the probe", kind="card", focus="build")
        session.add(card)
        session.flush()
        session.add(
            KbPoint(node_id=card.id, facet="principle", text="A statement from the article.", item_id=snippet.id)
        )
        session.add(KbCase(team="Acme", title="A case from the article", item_id=full.id, status="active"))
        session.commit()

    assert _titles(client, has_content="1") == {"Filter probe 1"}
    # a statement on a card or a case recorded from the article
    assert _titles(client, on_tree="1") == {"Filter probe 1", "Filter probe 2"}
    assert _titles(client, focus="eval") == {"Filter probe 3"}
    assert _titles(client, opened="1") == {"Filter probe 3"}
    assert _titles(client, first_hand="1") == {"Filter probe 4"}
    # the two can be combined with what the list had before
    assert _titles(client, has_content="1", on_tree="1", sort="newest") == {"Filter probe 1"}
    # each row of the list says what the tree holds from it: the cards it gave statements to, and its case
    rows = {row["title"]: row["tree"] for row in client.get("/api/items", params={"q": "Filter probe"}).json()["items"]}
    assert (rows["Filter probe 1"], rows["Filter probe 2"], rows["Filter probe 3"]) == (
        {"cards": 0, "points": 0, "cases": 1},
        {"cards": 1, "points": 1, "cases": 0},
        {"cards": 0, "points": 0, "cases": 0},
    )


def test_the_run_lists_carry_what_each_run_did(client, services):
    with services.db.session() as session:
        session.add(Run(type="radar", status="failed", question="A failed scan", stats={"searches": 3, "reads": 1}))
        session.commit()
    assert client.get("/api/runs", params={"type": "radar"}).json()["runs"][0]["stats"] == {"searches": 3, "reads": 1}


def test_the_preferences_say_when_they_were_last_saved(client):
    before = client.get("/api/preferences").json()["updated_at"]
    assert before  # the first run already saved them
    saved = client.put("/api/preferences", json={"auto_scan": True}).json()
    assert saved["preferences"]["auto_scan"] is True and saved["updated_at"] > before
    assert client.get("/api/preferences").json()["updated_at"] == saved["updated_at"]


def test_the_proposals_are_listed_by_status_and_the_authors_by_recency(client, services):
    with services.db.session() as session:
        session.add(
            KbProposal(
                kind="rename",
                title="A new name",
                why="It says what it is",
                payload={},
                status="applied",
                decided_at=utcnow(),
            )
        )
        session.add(
            KbProposal(kind="split", title="A crowded category", why="Too many cards", payload={}, status="open")
        )
        first_hand = {"publisher": "openai", "first_hand": True, "focus": "build"}
        _probe(session, 5, published_at=utcnow(), **first_hand)
        _probe(session, 6, published_at=utcnow() - timedelta(days=60), **first_hand)
        session.commit()

    listed = client.get("/api/kb/proposals", params={"status": "applied"}).json()["proposals"]
    assert [row["title"] for row in listed] == ["A new name"] and listed[0]["status"] == "applied"
    assert [row["title"] for row in client.get("/api/kb/proposals").json()["proposals"]] == [
        "A crowded category",
        "A new name",
    ]
    authors = {row["key"]: row for row in client.get("/api/kb/authors", params={"days": 30}).json()["authors"]}
    assert authors["openai"]["articles"] >= 2 and authors["openai"]["recent"] == 1


def test_the_brief_list_carries_what_a_finished_scan_wrote_and_nothing_else(client, services):
    article = {"title": "Claude 接入形态与 MCP 生态两端的新变化", "lead": "Lead", "sections": [], "closing": ""}
    brief = {
        "counts": {"card_new": 2, "case": 1},
        "lines": [{"kind": "card_new", "text": "A line"}],
        "article": article,
    }
    with services.db.session() as session:
        finished = Run(
            type="radar", scope="industry", status="completed", question="What changed?", stats={"items": 236},
            result={"brief": brief, "sources": [{"title": "A source"}]},
        )
        session.add(finished)
        session.add(Run(type="radar", scope="industry", status="failed", question="A failed scan", result={}))
        session.add(Run(type="radar", scope="agent", status="completed", question="A dig", result={"brief": brief}))
        session.add(Run(type="research", scope="industry", status="completed", question="A report", result={}))
        session.commit()
        finished_id = finished.id

    listed = client.get("/api/briefs", params={"scope": "industry"}).json()["briefs"]
    assert [row["id"] for row in listed] == [finished_id]
    only = listed[0]
    assert only["headline"] == article["title"]
    assert only["brief"] == brief["counts"]
    assert only["items"] == 236
    assert only["result"]["brief"]["lines"] == brief["lines"]
    assert only["result"]["sources"] == [{"title": "A source"}]
    assert "events" not in only and "trimmed" not in only
    # without the scope a finished dig of a tracked question is listed too
    assert len(client.get("/api/briefs").json()["briefs"]) == 2
    # only the newest carry the whole result when the page asks for less; the rest keep counts and lines
    both = client.get("/api/briefs", params={"full": 1}).json()["briefs"]
    assert "trimmed" not in both[0] and both[1]["trimmed"] is True
    assert both[1]["result"] == {"brief": {"counts": brief["counts"], "lines": brief["lines"], "since": None}}
    assert both[1]["headline"] == article["title"]


def test_the_account_lists_the_model_calls_of_each_day(client, services):
    with services.db.session() as session:
        session.add_all(
            [
                ModelCall(kind="analysis", model="m", total_tokens=10, created_at=utcnow()),
                ModelCall(kind="analysis", model="m", total_tokens=15, created_at=utcnow()),
                ModelCall(kind="research", model="m", total_tokens=7, created_at=utcnow()),
            ]
        )
        session.commit()

    calls = client.get("/api/usage").json()["calls"]
    assert {(row["kind"], row["count"], row["tokens"]) for row in calls} == {("analysis", 2, 25), ("research", 1, 7)}
    assert all(row["day"] and row["model"] == "m" for row in calls)
    assert client.get("/api/usage", params={"days": 1}).json()["days"] == 1


def test_a_backup_is_made_while_the_server_runs_and_listed_with_the_older_ones(client, services, tmp_path: Path):
    folder = tmp_path / "data" / "backups"
    folder.mkdir(parents=True)
    (folder / "hub-before-2026-12-22.db").write_bytes(b"not a database")
    with services.db.session() as session:
        _probe(session, 1)
        session.commit()

    listed = client.get("/api/backups").json()["backups"]
    assert [row["name"] for row in listed] == ["hub-before-2026-12-22.db"]

    made = client.post("/api/backups").json()["backup"]
    assert re.fullmatch(r"hub-\d{8}-\d{6}\.db", made["name"]), made["name"]
    listed = client.get("/api/backups").json()["backups"]
    assert [row["name"] for row in listed] == [made["name"], "hub-before-2026-12-22.db"]

    copy = sqlite3.connect(str(folder / made["name"]))
    try:
        assert copy.execute("select count(*) from items where title = 'Filter probe 1'").fetchone()[0] == 1
    finally:
        copy.close()

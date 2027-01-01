"""课题 over HTTP: starting one from the form, a lead or a report; what the list and the page read; what the
reader changes (cards, notes, unresolved questions, and what they say of a claim); the difference between two
versions; and the one-time migration of the old model."""

from __future__ import annotations

import re
import sqlite3
from datetime import timedelta
from pathlib import Path

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.base import backups
from app.base.utils import iso, utcnow
from app.models import (
    AgentQuestion,
    Item,
    KbCase,
    KbDoc,
    KbDocPlace,
    KbDocSection,
    KbNode,
    KbPoint,
    Lead,
    ResearchTopic,
    Run,
    TopicClaim,
    TopicClaimEvidence,
    TopicNote,
    TopicVersion,
    topic_cards,
)
from app.services import migrate_topics, synthesis

BASE = "/api/research-topics"
BRIEF_KEYS = [
    "id",
    "question",
    "why",
    "status",
    "origin",
    "created_at",
    "updated_at",
    "last_run_at",
    "synthesized_at",
    "version",
    "claims",
    "changes",
    "cards",
    "runs",
]
TOPIC_KEYS = [*BRIEF_KEYS, "lead_id", "legacy_question_id", "archived_at"]
VERSION_KEYS = [
    "id",
    "number",
    "trigger",
    "run_id",
    "created_at",
    "summary",
    "model",
    "total_tokens",
    "disputes",
    "open",
    "counts",
    "claims",
]
CLAIM_KEYS = [
    "id",
    "nature",
    "evidence_state",
    "stale",
    "text",
    "why",
    "disposition",
    "replaces_id",
    "reason",
    "change",
    "reader_state",
    "reader_at",
    "reader_text",
    "evidence",
]
EVIDENCE_KEYS = [
    "n",
    "kind",
    "item_id",
    "point_id",
    "case_id",
    "doc_id",
    "read_depth",
    "original",
    "supported",
    "quote",
    "ref",
]
CARD_KEYS = ["id", "name", "card_kind", "card_kind_label", "path", "points", "added_by"]
FOUND_CARD_KEYS = ["id", "name", "card_kind_label", "path", "points", "linked"]
NEW_TABLES = {
    "research_topics",
    "topic_cards",
    "topic_versions",
    "topic_claims",
    "topic_claim_evidence",
    "topic_notes",
}


def _probe(session: Session, n: int, **columns) -> Item:
    row = Item(url=f"https://probe.example/{n}", url_key=f"probe-{n}", title=f"Source {n}", **columns)
    session.add(row)
    session.flush()
    return row


def _claim(session: Session, **columns) -> TopicClaim:
    row = TopicClaim(**columns)
    session.add(row)
    session.flush()
    return row


def _seed(session: Session) -> dict:
    """A topic as the synthesis leaves it: two versions, statements with every kind of evidence, a linked card,
    two notes and two runs. An archived topic beside it."""
    ago = utcnow() - timedelta(days=10)
    item = _probe(session, 1, source_name="Acme Engineering", published_at=ago, first_hand=True)
    branch = KbNode(name="判分方式", kind="branch", focus="eval")
    session.add(branch)
    session.flush()
    card = KbNode(
        parent_id=branch.id,
        name="评审校准",
        name_en="Judge calibration",
        aliases=["judge calibration"],
        kind="card",
        card_kind="method",
        focus="eval",
    )
    session.add(card)
    session.flush()
    from_article = KbPoint(node_id=card.id, facet="principle", text="成对比较比打绝对分稳。", item_id=item.id)
    doc = KbDoc(title="怎么做好评测")
    session.add(doc)
    session.flush()
    section = KbDocSection(
        doc_id=doc.id, number="3.1", title="评审", text="评审和自己一致的比例是 81%。再多也不稳。", sort_order=1
    )
    session.add(section)
    session.flush()
    from_doc = KbPoint(node_id=card.id, facet="limit", text="评审和自己一致的比例是 81%。")
    session.add_all([from_article, from_doc])
    session.flush()
    session.add(KbDocPlace(point_id=from_doc.id, doc_id=doc.id, section_id=section.id, ref=1, quote="81%"))
    case = KbCase(team="Acme", title="给 400 段对话打分", item_id=item.id)
    topic = ResearchTopic(question="LLM 评审有多可靠？", why="决定能不能信评审的打分", updated_at=ago)
    old = ResearchTopic(
        question="旧课题",
        status="archived",
        archived_at=ago,
        created_at=ago - timedelta(days=30),
        updated_at=ago - timedelta(days=1),
    )
    session.add_all([case, topic, old])
    session.flush()
    session.execute(topic_cards.insert().values(topic_id=topic.id, node_id=card.id, added_by="machine"))
    dig = Run(
        type="radar", scope="agent", question=topic.question, status="completed", topic_id=topic.id, created_at=ago
    )
    report = Run(
        type="research",
        question=topic.question,
        status="completed",
        topic_id=topic.id,
        created_at=ago + timedelta(hours=1),
    )
    session.add_all([dig, report])
    session.flush()
    first = TopicVersion(
        topic_id=topic.id, number=1, trigger="dig", run_id=dig.id, summary="第一版。", total_tokens=120, created_at=ago
    )
    second = TopicVersion(
        topic_id=topic.id,
        number=2,
        trigger="report",
        run_id=report.id,
        summary="第二版。",
        model="m",
        total_tokens=900,
        created_at=ago + timedelta(hours=2),
        open=[{"id": "open-1", "text": "谁来复现？", "done": False, "added_by": "model"}],
    )
    session.add_all([first, second])
    session.flush()
    c1 = _claim(
        session,
        topic_id=topic.id,
        version_id=first.id,
        nature="fact",
        evidence_state="single",
        text="评审和人的一致率 81%。",
        sort_order=0,
    )
    c2 = _claim(
        session,
        topic_id=topic.id,
        version_id=first.id,
        nature="mechanism",
        evidence_state="single",
        text="成对比较更稳。",
        sort_order=1,
    )
    c6 = _claim(
        session, topic_id=topic.id, version_id=first.id, nature="prediction", text="一个月后分数会漂。", sort_order=2
    )
    c3 = _claim(
        session,
        topic_id=topic.id,
        version_id=second.id,
        nature="measurement",
        evidence_state="cross",
        stale=True,
        text="两个团队都量到一致率 81%。",
        disposition="revised",
        replaces_id=c1.id,
        reason="第二个团队量了",
        change={"from": "一个团队", "what": "两个团队", "evidence": [1, 2]},
        sort_order=0,
    )
    c4 = _claim(
        session,
        topic_id=topic.id,
        version_id=second.id,
        nature="mechanism",
        evidence_state="single",
        text="成对比较更稳。",
        disposition="kept",
        reason="仍然成立",
        sort_order=1,
    )
    c5 = _claim(
        session,
        topic_id=topic.id,
        version_id=second.id,
        nature="practice",
        evidence_state="single",
        text="校准 50 对就够。",
        disposition="new",
        sort_order=2,
    )
    second.disputes = [{"text": "一致率是不是够了", "claims": [c1.id, c2.id]}]
    topic.synthesized_at = second.created_at
    session.add_all(
        [
            TopicClaimEvidence(
                claim_id=c3.id,
                n=1,
                kind="item",
                item_id=item.id,
                read_depth="fulltext",
                original=True,
                supported=True,
                quote="81%",
            ),
            TopicClaimEvidence(
                claim_id=c3.id, n=2, kind="point", point_id=from_article.id, read_depth="snippet", supported=True
            ),
            TopicClaimEvidence(claim_id=c3.id, n=3, kind="case", case_id=case.id, original=True),
            TopicClaimEvidence(
                claim_id=c5.id,
                n=1,
                kind="point",
                point_id=from_doc.id,
                read_depth="fulltext",
                supported=False,
                quote="81%",
            ),
            TopicClaimEvidence(
                claim_id=c5.id, n=2, kind="doc", doc_id=doc.id, read_depth="fulltext", quote="和自己一致的比例是 81%"
            ),
            TopicClaimEvidence(claim_id=c5.id, n=3, kind="item", item_id="gone"),
        ]
    )
    thoughts = ["先看一致率", "再看漂移"]
    notes = [
        TopicNote(topic_id=topic.id, text=text, created_at=ago + timedelta(minutes=n))
        for n, text in enumerate(thoughts)
    ]
    session.add_all(notes)
    session.commit()
    return {
        "topic": topic.id,
        "old": old.id,
        "card": card.id,
        "item": item.id,
        "case": case.id,
        "doc": doc.id,
        "versions": [first.id, second.id],
        "runs": [report.id, dig.id],
        "notes": [note.id for note in notes],
        "thoughts": thoughts,
        "claims": {"c1": c1.id, "c2": c2.id, "c3": c3.id, "c4": c4.id, "c5": c5.id, "c6": c6.id},
    }


# -- starting a topic ----------------------------------------------------------------------
def test_a_topic_is_started_from_the_form_and_the_form_is_checked(client):
    made = client.post(BASE, json={"question": "  多智能体  上下文怎么共享？ ", "why": "选架构"})
    assert made.status_code == 201
    topic = made.json()["topic"]
    assert list(topic) == TOPIC_KEYS
    assert (topic["question"], topic["why"], topic["origin"], topic["status"]) == (
        "多智能体 上下文怎么共享？",
        "选架构",
        "new",
        "tracking",
    )
    assert topic["version"] is None and topic["claims"] == []
    assert (topic["changes"], topic["cards"], topic["runs"]) == (0, 0, 0)

    empty = client.post(BASE)
    assert empty.status_code == 400 and "问题" in empty.json()["detail"]
    assert client.post(BASE, json={}).status_code == 400
    assert client.post(BASE, json={"question": "？"}).status_code == 400
    assert client.post(BASE, json={"question": "长" * 501}).status_code == 400
    # the same question by its whitespace is already followed
    again = client.post(BASE, json={"question": "多智能体 上下文怎么共享？"})
    assert again.status_code == 400 and "在跟踪中" in again.json()["detail"]
    assert client.get(BASE).json()["counts"] == {"tracking": 1, "archived": 0}


def test_a_topic_is_started_from_a_lead_and_the_lead_is_accepted(client, services):
    with services.db.session() as session:
        lead = Lead(title="跟踪评审的漂移", reason="分数会随时间变", status="new")
        session.add(lead)
        session.commit()
        lead_id = lead.id

    made = client.post(BASE, json={"question": "评审的分数多久漂一次？", "lead_id": lead_id})
    assert made.status_code == 201
    topic = made.json()["topic"]
    assert (topic["origin"], topic["lead_id"], topic["why"]) == ("lead", lead_id, "分数会随时间变")
    with services.db.session() as session:
        lead = session.get(Lead, lead_id)
        assert (lead.status, lead.target_type, lead.target_id, lead.resolved_at is not None) == (
            "accepted",
            "topic",
            topic["id"],
            True,
        )
    said = client.post(BASE, json={"question": "怎么校准评审？", "lead_id": lead_id, "why": "自己写的"})
    assert said.json()["topic"]["why"] == "自己写的"
    assert client.post(BASE, json={"question": "线索去哪了", "lead_id": "none"}).status_code == 404


def test_a_finished_report_is_saved_as_a_topic_and_its_run_becomes_the_topic_s(client, services, monkeypatch):
    calls: list[tuple[str, str]] = []

    def spy(_services, _session, topic, trigger):
        # the service is in demo mode, where the synthesis starts nothing: the spy says the route asks all the same
        calls.append((topic.id, trigger))

    monkeypatch.setattr(synthesis, "enqueue", spy)
    with services.db.session() as session:
        finished = Run(type="research", question="怎么做上下文压缩？", status="completed", finished_at=utcnow())
        failed = Run(type="research", question="没做完的研究", status="failed")
        scan = Run(type="radar", scope="agent", question="一期深挖", status="completed")
        session.add_all([finished, failed, scan])
        session.commit()
        ids = {"finished": finished.id, "failed": failed.id, "scan": scan.id}

    made = client.post(BASE, json={"question": "怎么做上下文压缩？", "run_id": ids["finished"]})
    assert made.status_code == 201
    topic = made.json()["topic"]
    assert topic["origin"] == "report" and topic["last_run_at"] and topic["runs"] == 1
    assert calls == [(topic["id"], "report")]  # the first 研究现状 is asked for from the report, once
    with services.db.session() as session:
        assert session.get(Run, ids["finished"]).topic_id == topic["id"]
        assert session.execute(select(Run).where(Run.type == "synthesis")).scalars().all() == []  # demo mode
    for wrong in ("failed", "scan"):
        refused = client.post(BASE, json={"question": f"研究 {wrong}", "run_id": ids[wrong]})
        assert refused.status_code == 400 and "完成" in refused.json()["detail"]
    assert client.post(BASE, json={"question": "报告去哪了", "run_id": "none"}).status_code == 404
    # a topic typed by hand, or started from a lead, has no evidence yet: nothing is asked for
    assert client.post(BASE, json={"question": "手写的课题"}).status_code == 201
    with services.db.session() as session:
        lead = Lead(title="一条线索")
        session.add(lead)
        session.commit()
        lead_id = lead.id
    assert client.post(BASE, json={"question": "从线索来的课题", "lead_id": lead_id}).status_code == 201
    assert len(calls) == 1


# -- the list and the page -------------------------------------------------------------------
def test_the_list_shows_the_head_of_the_研究现状_and_the_page_all_of_it(client, services):
    with services.db.session() as session:
        seeded = _seed(session)

    listed = client.get(BASE).json()
    assert listed["counts"] == {"tracking": 1, "archived": 1}
    (brief,) = listed["topics"]
    assert list(brief) == BRIEF_KEYS
    assert brief["question"] == "LLM 评审有多可靠？"
    assert brief["version"] == {
        "id": seeded["versions"][1],
        "number": 2,
        "trigger": "report",
        "created_at": brief["version"]["created_at"],  # whatever it is, it is said once
    }
    # the first three statements held now, and how many of the last update were a change
    assert [(row["text"], row["nature"], row["evidence_state"]) for row in brief["claims"]] == [
        ("两个团队都量到一致率 81%。", "measurement", "cross"),
        ("成对比较更稳。", "mechanism", "single"),
        ("校准 50 对就够。", "practice", "single"),
    ]
    assert (brief["changes"], brief["cards"], brief["runs"]) == (2, 1, 2)
    assert brief["synthesized_at"] and brief["last_run_at"] is None
    assert [row["question"] for row in client.get(BASE, params={"status": "archived"}).json()["topics"]] == ["旧课题"]
    assert [row["question"] for row in client.get(BASE, params={"status": "all"}).json()["topics"]] == [
        "LLM 评审有多可靠？",
        "旧课题",
    ]
    assert client.get(BASE, params={"status": "deleted"}).status_code == 400

    page = client.get(f"{BASE}/{seeded['topic']}").json()
    assert list(page) == ["topic", "version", "versions", "notes", "cards", "runs"]
    assert list(page["topic"]) == TOPIC_KEYS and page["topic"]["question"] == brief["question"]
    version = page["version"]
    assert list(version) == VERSION_KEYS
    assert (version["number"], version["trigger"], version["run_id"], version["summary"]) == (
        2,
        "report",
        seeded["runs"][0],
        "第二版。",
    )
    assert version["counts"] == {"new": 1, "kept": 1, "revised": 1, "retired": 0}
    assert version["disputes"] == [
        {"text": "一致率是不是够了", "claims": [seeded["claims"]["c1"], seeded["claims"]["c2"]]}
    ]
    assert version["open"] == [{"id": "open-1", "text": "谁来复现？", "done": False, "added_by": "model"}]
    # every version, newest first, with how it disposed of the statements of the one before
    assert [(row["number"], row["id"]) for row in page["versions"]] == [
        (2, seeded["versions"][1]),
        (1, seeded["versions"][0]),
    ]
    assert [row["counts"] for row in page["versions"]] == [
        {"new": 1, "kept": 1, "revised": 1, "retired": 0},
        {"new": 3, "kept": 0, "revised": 0, "retired": 0},
    ]
    assert [(row["id"], row["text"]) for row in page["notes"]] == list(
        zip(seeded["notes"], seeded["thoughts"], strict=True)
    )
    assert [row["id"] for row in page["runs"]] == seeded["runs"]  # newest first
    (linked,) = page["cards"]
    assert list(linked) == CARD_KEYS
    assert (linked["name"], linked["card_kind"], linked["card_kind_label"], linked["path"], linked["points"]) == (
        "评审校准",
        "method",
        "方法卡",
        ["判分方式"],
        2,
    )
    assert linked["added_by"] == "machine"
    assert client.get(f"{BASE}/none").status_code == 404

    older = client.get(f"{BASE}/{seeded['topic']}/versions/1").json()["version"]
    assert older["number"] == 1 and len(older["claims"]) == 3
    assert client.get(f"{BASE}/{seeded['topic']}/versions/9").status_code == 404


def test_each_statement_carries_what_it_rests_on_and_enough_to_show_the_source(client, services):
    with services.db.session() as session:
        seeded = _seed(session)
        published = iso(session.get(Item, seeded["item"]).published_at)

    claims = {row["id"]: row for row in client.get(f"{BASE}/{seeded['topic']}").json()["version"]["claims"]}
    revised = claims[seeded["claims"]["c3"]]
    assert list(revised) == CLAIM_KEYS
    assert (revised["stale"], revised["disposition"], revised["replaces_id"], revised["change"]) == (
        True,
        "revised",
        seeded["claims"]["c1"],
        {"from": "一个团队", "what": "两个团队", "evidence": [1, 2]},
    )
    by_n = {row["n"]: row for row in revised["evidence"]}
    assert list(by_n[1]) == EVIDENCE_KEYS
    # an article: its title, address, source, date and whether it is first-hand
    assert by_n[1]["ref"] == {
        "id": seeded["item"],
        "title": "Source 1",
        "url": "https://probe.example/1",
        "source_name": "Acme Engineering",
        "published_at": published,
        "first_hand": True,
    }
    assert (by_n[1]["read_depth"], by_n[1]["original"], by_n[1]["supported"]) == ("fulltext", True, True)
    # a statement of a card: its words, the card, and the article it comes from
    assert by_n[2]["ref"]["text"] == "成对比较比打绝对分稳。" and by_n[2]["ref"]["item"]["id"] == seeded["item"]
    assert by_n[2]["ref"]["card"] == {"id": seeded["card"], "name": "评审校准", "card_kind_label": "方法卡"}
    assert by_n[2]["ref"]["docs"] == [] and by_n[2]["supported"] is True
    # a practice case: its title and team
    assert by_n[3]["ref"] == {"id": seeded["case"], "title": "给 400 段对话打分", "team": "Acme"}
    assert by_n[3]["supported"] is None
    new = claims[seeded["claims"]["c5"]]
    first, second, gone = new["evidence"]
    # a statement no article made: the 成稿 that writes it, with the section
    assert first["ref"]["item"] is None and first["ref"]["card"]["id"] == seeded["card"]
    written = first["ref"]["docs"][0]
    assert (written["doc"]["title"], written["section"]["number"]) == ("怎么做好评测", "3.1")
    assert first["supported"] is False
    # a 成稿 itself: its title, and the section the quoted passage is in
    assert second["ref"] == {
        "id": seeded["doc"],
        "title": "怎么做好评测",
        "section": {"number": "3.1", "title": "评审"},
    }
    # a source that is gone is not an error: there is nothing to show
    assert gone["ref"] is None


def test_a_topic_can_be_changed_archived_and_brought_back(client, services):
    with services.db.session() as session:
        seeded = _seed(session)
        session.add(ResearchTopic(question="另一课题"))
        session.commit()
    url = f"{BASE}/{seeded['topic']}"

    changed = client.patch(url, json={"question": " LLM 评审可靠吗？ ", "why": "换了个问法"}).json()["topic"]
    assert (changed["question"], changed["why"]) == ("LLM 评审可靠吗？", "换了个问法")
    taken = client.patch(url, json={"question": "另一课题"})
    assert taken.status_code == 400 and "在跟踪中" in taken.json()["detail"]
    archived = client.patch(url, json={"status": "archived"}).json()["topic"]
    assert archived["status"] == "archived" and archived["archived_at"]
    assert client.get(BASE).json()["counts"] == {"tracking": 1, "archived": 2}
    back = client.patch(url, json={"status": "tracking"}).json()["topic"]
    assert back["status"] == "tracking" and back["archived_at"] is None
    assert client.patch(url, json={"status": "deleted"}).status_code == 400
    assert client.patch(url).status_code == 400


# -- cards -------------------------------------------------------------------------------------
def test_a_card_on_the_tree_is_linked_and_unlinked_and_found_by_its_names(client, services):
    with services.db.session() as session:
        item = _probe(session, 1)
        branch = KbNode(name="记忆", kind="branch", focus="build")
        session.add(branch)
        session.flush()
        card = KbNode(
            parent_id=branch.id,
            name="记忆压缩",
            name_en="Memory compression",
            aliases=["上下文压缩"],
            kind="card",
            card_kind="method",
            focus="build",
        )
        gone = KbNode(
            parent_id=branch.id, name="已归档的卡", kind="card", card_kind="tool", focus="build", status="archived"
        )
        other = KbNode(parent_id=branch.id, name="记忆检索", kind="card", card_kind="method", focus="build")
        topic = ResearchTopic(question="记忆怎么压缩？")
        session.add_all([card, gone, other, topic])
        session.flush()
        session.add(KbPoint(node_id=card.id, facet="principle", text="先摘要再截断。", item_id=item.id))
        session.commit()
        ids = {"topic": topic.id, "card": card.id, "branch": branch.id, "gone": gone.id}
    url = f"{BASE}/{ids['topic']}"
    search = f"{url}/card-search"

    assert client.get(search).json() == {"cards": []}  # an empty q answers nothing
    (found,) = client.get(search, params={"q": "COMPRESS"}).json()["cards"]
    assert (found["name"], found["linked"]) == ("记忆压缩", False)  # by the English name, not minding case
    assert list(found) == FOUND_CARD_KEYS
    assert [row["name"] for row in client.get(search, params={"q": "压缩"}).json()["cards"]] == ["记忆压缩"]
    names = [row["name"] for row in client.get(search, params={"q": "记忆"}).json()["cards"]]
    assert names == ["记忆压缩", "记忆检索"]
    names = {row["name"] for row in client.get(search, params={"q": "卡"}).json()["cards"]}
    assert "已归档的卡" not in names  # a card off the tree is not offered

    linked = client.post(f"{url}/cards", json={"node_id": ids["card"]})
    assert linked.status_code == 201
    (entry,) = linked.json()["cards"]
    assert list(entry) == CARD_KEYS
    assert (entry["id"], entry["path"], entry["points"], entry["added_by"]) == (ids["card"], ["记忆"], 1, "reader")
    assert client.get(url).json()["topic"]["cards"] == 1
    assert len(client.post(f"{url}/cards", json={"node_id": ids["card"]}).json()["cards"]) == 1  # once is enough
    assert client.get(search, params={"q": "压缩"}).json()["cards"][0]["linked"] is True
    for wrong in ("branch", "gone"):
        refused = client.post(f"{url}/cards", json={"node_id": ids[wrong]})
        assert refused.status_code == 400 and "卡片" in refused.json()["detail"]
    assert client.post(f"{url}/cards", json={"node_id": "none"}).status_code == 404
    assert client.post(f"{url}/cards").status_code == 400

    assert client.delete(f"{url}/cards/{ids['card']}").json() == {"cards": []}
    assert client.delete(f"{url}/cards/{ids['card']}").status_code == 404


# -- notes and unresolved questions -------------------------------------------------------------
def test_the_reader_writes_notes_that_stay_in_time_order(client, services):
    with services.db.session() as session:
        topic = ResearchTopic(question="工具调用怎么评测？")
        other = ResearchTopic(question="别的课题")
        session.add_all([topic, other])
        session.flush()
        theirs = TopicNote(topic_id=other.id, text="别的课题的笔记")
        session.add(theirs)
        session.commit()
        ids = {"topic": topic.id, "theirs": theirs.id}
    url = f"{BASE}/{ids['topic']}"

    first = client.post(f"{url}/notes", json={"text": "  先看工具选择  "})
    assert first.status_code == 201 and [row["text"] for row in first.json()["notes"]] == ["先看工具选择"]
    kept = first.json()["notes"][0]
    added = client.post(f"{url}/notes", json={"text": "再看参数"}).json()["notes"]
    assert [row["text"] for row in added] == ["先看工具选择", "再看参数"]  # in time order
    mine = added[-1]["id"]
    assert client.get(url).json()["notes"] == added
    assert client.delete(f"{url}/notes/{mine}").json()["notes"] == [kept]
    assert client.delete(f"{url}/notes/{ids['theirs']}").status_code == 404  # another topic's note
    assert client.delete(f"{url}/notes/{mine}").status_code == 404
    assert client.post(f"{url}/notes").status_code == 400
    assert client.post(f"{url}/notes", json={"text": "  "}).status_code == 400
    assert client.post(f"{url}/notes", json={"text": "长" * 5001}).status_code == 400


def test_the_reader_adds_an_unresolved_question_and_ticks_it(client, services):
    with services.db.session() as session:
        topic = ResearchTopic(question="轨迹数据怎么存？")
        bare = ResearchTopic(question="还没有版本的课题")
        session.add_all([topic, bare])
        session.flush()
        machine = {"id": "open-1", "text": "机器收的", "done": False, "added_by": "model"}
        version = TopicVersion(topic_id=topic.id, number=1, open=[machine])
        session.add(version)
        session.commit()
        ids = {"topic": topic.id, "bare": bare.id, "version": version.id}
    url = f"{BASE}/{ids['topic']}"

    refused = client.post(f"{BASE}/{ids['bare']}/open", json={"text": "太早了"})
    assert refused.status_code == 400 and "研究现状" in refused.json()["detail"]
    added = client.post(f"{url}/open", json={"text": " 存多久 ？"})
    assert added.status_code == 201
    mine = added.json()["open"][1]["id"]
    assert added.json()["open"] == [machine, {"id": mine, "text": "存多久 ？", "done": False, "added_by": "reader"}]
    assert client.post(f"{url}/open").status_code == 400
    assert client.post(f"{url}/open", json={"text": ""}).status_code == 400
    done = client.patch(f"{url}/open/{mine}", json={"done": True}).json()["open"]
    assert [(row["id"], row["done"]) for row in done] == [("open-1", False), (mine, True)]
    with services.db.session() as session:
        assert session.get(TopicVersion, ids["version"]).open[1]["done"] is True  # written, not only said
    assert client.patch(f"{url}/open/open-9", json={"done": True}).status_code == 404
    assert client.patch(f"{url}/open/{mine}").status_code == 400


# -- what the reader says of a statement ----------------------------------------------------------
def test_the_reader_confirms_corrects_and_rejects_and_the_rejected_statement_stays(client, services):
    with services.db.session() as session:
        seeded = _seed(session)
    url = f"{BASE}/{seeded['topic']}"
    claims = seeded["claims"]

    refused = client.patch(f"{BASE}/claims/{claims['c3']}", json={"state": "corrected"})
    assert refused.status_code == 400 and "修正" in refused.json()["detail"]
    corrected = client.patch(
        f"{BASE}/claims/{claims['c3']}", json={"state": "corrected", "text": " 两个团队量到 80%。 "}
    ).json()["claim"]
    assert list(corrected) == CLAIM_KEYS
    # the reader's wording goes beside the machine's, which stays as it was written
    assert (corrected["text"], corrected["reader_state"], corrected["reader_text"]) == (
        "两个团队都量到一致率 81%。",
        "corrected",
        "两个团队量到 80%。",
    )
    assert corrected["reader_at"] and corrected["evidence"][0]["ref"]["id"] == seeded["item"]
    confirmed = client.patch(f"{BASE}/claims/{claims['c4']}", json={"state": "confirmed"}).json()["claim"]
    said = (confirmed["reader_state"], confirmed["reader_text"], bool(confirmed["reader_at"]))
    assert said == ("confirmed", "", True)
    still = client.patch(f"{BASE}/claims/{claims['c4']}", json={"state": "still"}).json()["claim"]
    assert still["reader_state"] == "still"
    rejected = client.patch(f"{BASE}/claims/{claims['c5']}", json={"state": "rejected"}).json()["claim"]
    assert rejected["reader_state"] == "rejected"

    page = client.get(url).json()
    # the rejected statement is still there, with its words; it is not shown as what is held now
    assert [row["id"] for row in page["version"]["claims"]] == [claims["c3"], claims["c4"], claims["c5"]]
    assert [row["id"] for row in page["topic"]["claims"]] == [claims["c3"], claims["c4"]]
    assert page["topic"]["changes"] == 2  # a change is a change, whatever the reader said of it

    assert client.patch(f"{BASE}/claims/{claims['c1']}", json={"state": "maybe"}).status_code == 400
    assert client.patch(f"{BASE}/claims/none", json={"state": "confirmed"}).status_code == 404
    assert client.patch(f"{BASE}/claims/{claims['c1']}").status_code == 400


# -- how the statements changed --------------------------------------------------------------------
def test_the_difference_between_two_versions_says_what_was_added_revised_kept_and_let_go(client, services):
    with services.db.session() as session:
        seeded = _seed(session)
    claims = seeded["claims"]
    url = f"{BASE}/{seeded['topic']}/diff"

    assert client.get(url).status_code == 400
    assert client.get(url, params={"from": 1, "to": 9}).status_code == 404
    diff = client.get(url, params={"from": 1, "to": 2}).json()
    assert list(diff) == ["from", "to", "new", "revised", "retired", "kept", "summary"]
    assert (diff["from"], diff["to"], diff["summary"]) == (1, 2, "第二版。")
    assert [row["id"] for row in diff["new"]] == [claims["c5"]]
    (revised,) = diff["revised"]
    assert revised["id"] == claims["c3"] and revised["replaces_text"] == "评审和人的一致率 81%。"
    assert revised["change"]["what"] == "两个团队" and revised["evidence"][0]["ref"]["title"] == "Source 1"
    # kept by its words, since a kept statement does not change them; let go: nobody keeps, revises or replaces it
    assert [row["id"] for row in diff["kept"]] == [claims["c4"]]
    assert [row["id"] for row in diff["retired"]] == [claims["c6"]]
    back = client.get(url, params={"from": 2, "to": 1}).json()
    assert [row["id"] for row in back["new"]] == [claims["c1"], claims["c2"], claims["c6"]]


def test_a_kept_statement_that_names_the_one_it_keeps_is_matched_by_that(client, services):
    with services.db.session() as session:
        topic = ResearchTopic(question="跟踪问题怎么去重？")
        session.add(topic)
        session.flush()
        before = TopicVersion(topic_id=topic.id, number=1)
        after = TopicVersion(topic_id=topic.id, number=2)
        session.add_all([before, after])
        session.flush()
        old = _claim(session, topic_id=topic.id, version_id=before.id, text="旧说法一", disposition="new")
        second = _claim(session, topic_id=topic.id, version_id=before.id, text="旧说法二", disposition="new")
        # kept with a word changed, but naming the statement it keeps
        kept = _claim(
            session,
            topic_id=topic.id,
            version_id=after.id,
            text="旧说法一（改了一点）",
            disposition="kept",
            replaces_id=old.id,
        )
        session.commit()
        ids = {"topic": topic.id, "second": second.id, "kept": kept.id}

    diff = client.get(f"{BASE}/{ids['topic']}/diff", params={"from": 1, "to": 2}).json()
    assert [row["id"] for row in diff["kept"]] == [ids["kept"]]
    assert [row["id"] for row in diff["retired"]] == [ids["second"]]


# -- backups -----------------------------------------------------------------------------------------
def test_a_copy_is_made_with_the_backup_api_and_never_over_another(tmp_path: Path):
    source = tmp_path / "hub.db"
    base = sqlite3.connect(source)
    base.execute("create table t (x integer)")
    base.execute("insert into t values (1)")
    base.commit()
    base.close()
    folder = tmp_path / "backups"

    first = backups.create_backup(source, folder)
    assert re.fullmatch(r"hub-\d{8}-\d{6}\.db", first.name)
    named = backups.create_backup(source, folder, "hub-before-topics-20261230")
    assert named.name == "hub-before-topics-20261230.db"
    again = backups.create_backup(source, folder, "hub-before-topics-20261230")
    assert re.fullmatch(r"hub-before-topics-20261230-\d{6}\.db", again.name)
    assert [row["name"] for row in backups.list_backups(folder)] == [again.name, named.name, first.name]
    assert all(row["mb"] == 0.0 for row in backups.list_backups(folder))
    copy = sqlite3.connect(again)
    assert copy.execute("select count(*) from t").fetchone()[0] == 1
    copy.close()
    assert backups.list_backups(tmp_path / "nowhere") == []
    with pytest.raises(FileNotFoundError):
        backups.create_backup(tmp_path / "missing.db", folder)


# -- the migration --------------------------------------------------------------------------------------
def _dump(path: Path) -> str:
    """Everything a database holds, to compare it before and after."""
    base = sqlite3.connect(path)
    try:
        return "\n".join(base.iterdump())
    finally:
        base.close()


def _seed_old_style(session: Session) -> dict:
    """The old model: tracked, paused and proposed questions, a lead that says what a proposed one says, and the
    runs a dig and a research left."""
    grade = AgentQuestion(
        question="How do teams grade LLM judges?",
        rationale="决定能不能信评审",
        status="active",
        last_checked_at=utcnow() - timedelta(days=2),
        created_at=utcnow() - timedelta(days=40),
    )
    drift = AgentQuestion(
        question="Judge drift: how fast?",
        status="active",
        created_at=utcnow() - timedelta(days=30),
        updated_at=utcnow() - timedelta(days=3),
    )
    paused = AgentQuestion(
        question="Do rubrics help?", rationale="先放一放", status="paused", created_at=utcnow() - timedelta(days=20)
    )
    proposed = AgentQuestion(
        question="Calibrate judges with 50 pairs?",
        rationale="一手文章这么说",
        status="proposed",
        created_at=utcnow() - timedelta(days=10),
    )
    repeated = AgentQuestion(
        question="Share memory across agents?", status="proposed", created_at=utcnow() - timedelta(days=5)
    )
    same = Lead(title="Share memory across agents", reason="早就提过", origin="ai", status="new")
    session.add_all([grade, drift, paused, proposed, repeated, same])
    session.flush()  # the dig below names its question by the id
    preset_dig = Run(
        type="radar",
        scope="agent",
        question="Judge drift: how fast",
        preset_id="preset-1",
        status="completed",
        finished_at=utcnow() - timedelta(days=1),
    )
    dig = Run(
        type="radar",
        scope="agent",
        question=grade.question,
        question_id=grade.id,
        status="completed",
        finished_at=utcnow() - timedelta(days=1),
    )
    research = Run(
        type="research",
        question="how do teams  grade llm judges",
        status="completed",
        finished_at=utcnow() - timedelta(days=3),
    )
    nowhere = Run(type="research", question="What is new in vector databases?", status="failed")
    daily = Run(type="radar", scope="industry", question="每日简报", status="completed")
    session.add_all([preset_dig, dig, research, nowhere, daily])
    session.commit()
    return {
        "grade": grade.id,
        "drift": drift.id,
        "paused": paused.id,
        "proposed": proposed.id,
        "repeated": repeated.id,
        "dig": dig.id,
        "preset_dig": preset_dig.id,
        "research": research.id,
        "nowhere": nowhere.id,
    }


def _assert_migrated(session: Session, old: dict) -> None:
    topics = {row.legacy_question_id: row for row in session.execute(select(ResearchTopic)).scalars()}
    assert set(topics) == {old["grade"], old["drift"], old["paused"]}
    graded = topics[old["grade"]]
    assert (graded.question, graded.why, graded.origin, graded.status, graded.archived_at) == (
        "How do teams grade LLM judges?",
        "决定能不能信评审",
        "migrated",
        "tracking",
        None,
    )
    # the dig hung on it now finished later than the question remembered
    assert graded.last_run_at == session.get(Run, old["dig"]).finished_at
    assert topics[old["drift"]].last_run_at == session.get(Run, old["preset_dig"]).finished_at
    # 「最近有事」不把迁移算作一件事：是旧问题最后一次有事的时刻，或挂上来的任务完成的那一刻
    for key in ("drift", "paused"):
        seen, last_run = session.get(AgentQuestion, old[key]).updated_at, topics[old[key]].last_run_at
        assert topics[old[key]].updated_at == max(moment for moment in (seen, last_run) if moment is not None)
    assert topics[old["drift"]].updated_at <= utcnow() - timedelta(days=1)  # not the moment of the migration
    assert (topics[old["paused"]].status, topics[old["paused"]].archived_at is not None) == ("archived", True)
    leads = {row.title: row for row in session.execute(select(Lead)).scalars()}
    assert set(leads) == {"Share memory across agents", "Calibrate judges with 50 pairs?"}
    made = leads["Calibrate judges with 50 pairs?"]
    assert (made.reason, made.origin, made.status, made.evidence) == (
        "一手文章这么说",
        "question",
        "new",
        [{"kind": "legacy_question", "id": old["proposed"]}],
    )
    # the lead that was there already is left as it was
    assert (leads["Share memory across agents"].origin, leads["Share memory across agents"].status) == ("ai", "new")
    questions = {row.id: row.status for row in session.execute(select(AgentQuestion)).scalars()}
    assert questions == {
        old["grade"]: "active",
        old["drift"]: "active",
        old["paused"]: "paused",
        old["proposed"]: "archived",
        old["repeated"]: "archived",
    }
    linked = {row.id: row.topic_id for row in session.execute(select(Run).where(Run.topic_id.isnot(None))).scalars()}
    assert linked == {old["dig"]: graded.id, old["research"]: graded.id, old["preset_dig"]: topics[old["drift"]].id}


def test_the_migration_makes_topics_leads_and_links_runs_once_after_a_backup(services, settings, capsys):
    path = settings.database_path
    with services.db.session() as session:
        old = _seed_old_style(session)
        before = _dump(path)

    assert migrate_topics.main(["--db", str(path)]) == 0  # the dry run says what it would do, and writes nothing
    assert _dump(path) == before and not (path.parent / "backups").exists()
    said = capsys.readouterr().out
    assert "跟踪中的问题 → 课题：2" in said and "暂停的问题 → 已归档的课题：1" in said
    assert "待定的跟踪问题 → 线索：1；另有 1 条已有同样的线索，不另立" in said
    assert f"没对上的任务：1\n  · {old['nowhere']} research「What is new in vector databases?」" in said
    assert "按 question_id 1 个，按问题文本 2 个" in said
    assert re.search(r"research_topics\s+0 → 3", said) and re.search(r"agent_questions\.proposed\s+2 → 0", said)

    assert migrate_topics.main(["--db", str(path), "--apply"]) == 0
    with services.db.session() as session:
        _assert_migrated(session, old)
    after = _dump(path)
    (name,) = [p.name for p in (path.parent / "backups").glob("*.db")]
    assert name == f"hub-before-topics-{utcnow():%Y%m%d}.db"
    copy = sqlite3.connect(path.parent / "backups" / name)
    assert copy.execute("select count(*) from agent_questions where status = 'proposed'").fetchone()[0] == 2
    copy.close()
    done = capsys.readouterr().out
    assert "建成课题 2 个（另有 1 个已归档），线索 1 条，归档待定问题 2 条；任务挂到课题 3 个" in done
    assert re.search(r"research_topics\s+0 → 3", done) and re.search(r"runs\.topic_id 已挂\s+0 → 3", done)

    # a second run changes nothing, and leaves the first copy as it is
    assert migrate_topics.main(["--db", str(path), "--apply"]) == 0
    assert _dump(path) == after
    with services.db.session() as session:
        _assert_migrated(session, old)
    again = capsys.readouterr().out
    assert "建成课题 0 个（另有 0 个已归档），线索 0 条，归档待定问题 0 条；任务挂到课题 0 个" in again
    names = {p.name for p in (path.parent / "backups").glob("*.db")}
    assert len(names) == 2 and name in names  # the first copy is left as it is
    assert re.fullmatch(rf"{re.escape(name[:-3])}-\d{{6}}\.db", (names - {name}).pop())  # the second got a time

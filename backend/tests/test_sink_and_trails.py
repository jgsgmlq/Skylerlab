"""The reader's own sentences on the tree (沉淀) and the walks through it (trails): what the page writes, what comes
back, and that the machine never reads a reader's sentence as something an article said."""

from __future__ import annotations

from datetime import timedelta

from sqlalchemy import select

from app.base.utils import utcnow
from app.knowledge import nodes, tree
from app.models import KbNode, KbPoint, Trail, TrailStop
from app.pipeline.seed import seed
from app.services import trails
from tests.test_kb import _judging


def _judging_card(session):
    return session.execute(select(KbNode).where(KbNode.name == "LLM-as-judge")).scalar_one()


def test_a_sentence_sunk_onto_a_card_is_the_readers_and_rests_on_an_article(client):
    session = client.app.state.services.db.session()
    seed(session)
    first, second = _judging(session)
    session.commit()
    card = _judging_card(session)
    before = len(session.execute(select(KbPoint).where(KbPoint.node_id == card.id)).scalars().all())
    # onto the card that is there, with the article as evidence; the facet may be the label the pages show
    made = client.post(
        "/api/kb/points",
        json={
            "text": "  让评审先各写理由再打分。 ",
            "card_id": card.id,
            "facet": "原理",
            "item_id": first.id,
            "quote": "让评审比较两份输出",
        },
    )
    assert made.status_code == 201, made.text
    point = made.json()["point"]
    assert point["text"] == "让评审先各写理由再打分。" and point["origin"] == "reader" and point["state"] == "single"
    assert point["facet"] == "principle" and point["quote"] == "让评审比较两份输出" and point["item"]["id"] == first.id
    assert made.json()["card"]["name"] == "LLM-as-judge" and made.json()["card"]["path"][0] == "测评"
    # the same words again are not written twice: the point already there comes back
    again = client.post("/api/kb/points", json={"text": "让评审先各写理由再打分。", "card_id": card.id}).json()
    assert again["point"]["id"] == point["id"]
    assert len(session.execute(select(KbPoint).where(KbPoint.node_id == card.id)).scalars().all()) == before + 1
    # the card shows it on its facet, marked as the reader's
    detail = client.get(f"/api/kb/nodes/{card.id}").json()
    mine = [p for f in detail["facets"] for p in f["points"] if p["origin"] == "reader"]
    assert [p["text"] for p in mine] == ["让评审先各写理由再打分。"]
    # the machine never reads it as what an article said: not among the statements a prompt is built from,
    # not found by the search tool, not listed as what the first article gave the card
    assert all(p.text != "让评审先各写理由再打分。" for p, _ in tree.card_statements(session, card.id))
    assert all(row["text"] != "让评审先各写理由再打分。" for row in tree.search_points(session, "评审 打分"))
    knowledge = client.get(f"/api/items/{first.id}").json()["knowledge"]
    judging = next(c for c in knowledge["cards"] if c["name"] == "LLM-as-judge")
    assert [p["text"] for p in judging["points"]] == ["让评审比较两份输出。"] and judging["point_count"] == 3
    # 「我的」 lists it with its card and its article
    listed = client.get("/api/kb/points").json()["points"]
    assert [(p["text"], p["card"]["name"], p["item"]["id"]) for p in listed] == [
        ("让评审先各写理由再打分。", "LLM-as-judge", first.id)
    ]
    assert client.get("/api/kb/points", params={"origin": "machine"}).status_code == 400
    # the articles' own statements are still the machine's
    assert {p.text for p, _ in tree.card_statements(session, card.id)} == {
        "让评审比较两份输出。",
        "多个评审取多数更稳。",
    }
    # what the route refuses
    assert (
        client.post(
            "/api/kb/points", json={"text": "x", "card_id": card.id, "new_card": {"parent_id": card.id, "name": "N"}}
        ).status_code
        == 400
    )
    assert client.post("/api/kb/points", json={"text": "   ", "card_id": card.id}).status_code == 400
    assert client.post("/api/kb/points", json={"text": "x"}).status_code == 400
    assert client.post("/api/kb/points", json={"text": "x", "card_id": "nope"}).status_code == 404


def test_a_sentence_can_make_a_new_card_where_the_reader_put_it(client):
    session = client.app.state.services.db.session()
    seed(session)
    location = nodes.find_parent(session, "判分方式") or nodes.find_parent(session, "离线测评")
    session.commit()
    made = client.post(
        "/api/kb/points",
        json={
            "text": "多人独立打分再取中位数。",
            "new_card": {"parent_id": location.id, "card_kind": "method", "name": "Median judging"},
            "facet": "steps",
        },
    )
    assert made.status_code == 201, made.text
    card = made.json()["card"]
    assert card["name"] == "Median judging" and card["path"][-1] == location.name
    # a card made this way has nothing but the sentence, and it is on the tree like any other
    node = nodes.find_card(session, "Median judging")
    assert node is not None and node.card_kind == "method"
    detail = client.get(f"/api/kb/nodes/{node.id}").json()
    assert [(p["text"], p["facet"], p["origin"]) for f in detail["facets"] for p in f["points"]] == [
        ("多人独立打分再取中位数。", "steps", "reader")
    ]
    assert client.get("/api/kb/points").json()["points"][0]["card"]["id"] == node.id
    # a facet the kind has no room for lands in the first one; a bad kind or place is refused
    odd = client.post("/api/kb/points", json={"text": "x。", "card_id": node.id, "facet": "scores"}).json()["point"]
    assert odd["facet"] == "principle"
    assert (
        client.post(
            "/api/kb/points",
            json={"text": "x。", "new_card": {"parent_id": location.id, "card_kind": "nope", "name": "Z"}},
        ).status_code
        == 400
    )
    assert (
        client.post(
            "/api/kb/points",
            json={"text": "x。", "new_card": {"parent_id": "nope", "card_kind": "method", "name": "Z"}},
        ).status_code
        == 404
    )


def test_trails_are_recorded_kept_and_pruned(client):
    steps = [
        {"kind": "card", "label": "LLM-as-judge", "ref": {"id": "c1"}, "via": ""},
        {"kind": "card", "label": "Robustness", "ref": {"id": "c2"}, "via": "从这里出发"},
        {"kind": "source", "label": "[3] Another take", "ref": {"n": 3, "issue": "i1"}, "via": "在条上点到的"},
    ]
    assert client.post("/api/trails", json={"steps": steps[:1]}).status_code == 422  # a walk is two steps or more
    made = client.post("/api/trails", json={"steps": steps}).json()
    assert (
        made["name"] == ""
        and made["saved"] is False
        and [s["kind"] for s in made["steps"]] == ["card", "card", "source"]
    )
    assert made["steps"][2]["ref"] == {"n": 3, "issue": "i1"} and made["steps"][1]["via"] == "从这里出发"
    # it grows: the whole walk is sent again and replaces what it held
    grown = client.put(f"/api/trails/{made['id']}", json={"steps": steps[:2]}).json()
    assert [s["label"] for s in grown["steps"]] == ["LLM-as-judge", "Robustness"]
    # 「保存足迹」 keeps it for good and names it from its stops
    kept = client.patch(f"/api/trails/{made['id']}", json={"saved": True}).json()
    assert kept["saved"] is True and kept["name"] == "LLM-as-judge › Robustness"
    other = client.post("/api/trails", json={"steps": steps}).json()
    listed = client.get("/api/trails").json()["trails"]
    assert [t["id"] for t in listed] == [made["id"], other["id"]]  # kept walks first, then the most recent
    # nothing kept that stopped 30 days ago goes; a kept one stays however old
    session = client.app.state.services.db.session()
    session.execute(select(Trail))  # the session sees what the routes wrote
    for trail in session.execute(select(Trail)).scalars():
        trail.updated_at = utcnow() - timedelta(days=31)
    session.commit()
    assert trails.prune(session) == 1
    assert [t.id for t in session.execute(select(Trail)).scalars()] == [made["id"]]
    assert session.execute(select(TrailStop)).scalars().all() and len(trails.stops_of(session, made["id"])) == 2
    session.commit()
    session.close()  # the hand-held session must commit and let go before the routes write again (one SQLite file)
    # unkept again, and gone for good by hand
    assert client.patch(f"/api/trails/{made['id']}", json={"saved": False}).json()["saved"] is False
    assert client.delete(f"/api/trails/{made['id']}").status_code == 204
    assert client.get("/api/trails").json()["trails"] == []
    assert client.delete("/api/trails/nope").status_code == 404
    assert client.put("/api/trails/nope", json={"steps": steps}).status_code == 404


def test_a_trail_keeps_the_newest_fifteen_stops_like_the_text_page(client):
    stops = [{"kind": "card", "label": f"卡 {i}", "ref": {"id": f"c{i}"}, "via": "在条上点到的"} for i in range(1, 17)]
    assert client.post("/api/trails", json={"steps": stops[:15]}).status_code == 201
    assert client.post("/api/trails", json={"steps": stops}).status_code == 422  # the page sends fifteen at most


def test_a_trail_remembers_the_page_the_walk_was_last_written_from(client):
    # 漫游的地形图和文字页共用一次漫游；「我的 › 足迹」回到最后用的那一页
    steps = [
        {"kind": "card", "label": "甲", "ref": {"id": "c1"}, "via": ""},
        {"kind": "card", "label": "乙", "ref": {"id": "c2"}, "via": "随风来到"},
    ]
    made = client.post("/api/trails", json={"steps": steps, "page": "map"}).json()
    assert made["page"] == "map"
    assert client.put(f"/api/trails/{made['id']}", json={"steps": steps, "page": "text"}).json()["page"] == "text"
    assert client.put(f"/api/trails/{made['id']}", json={"steps": steps}).json()["page"] == "text"  # not given: kept
    plain = client.post("/api/trails", json={"steps": steps}).json()
    listed = {t["id"]: t["page"] for t in client.get("/api/trails").json()["trails"]}
    assert plain["page"] == "" and listed[made["id"]] == "text"

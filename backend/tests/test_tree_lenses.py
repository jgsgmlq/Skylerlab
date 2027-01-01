"""What the map of 漫游 lights its lenses by: the tree carries, for every card, how many of its statements were
shown 过时 and which official authors published this month under it."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from app.base.utils import utcnow
from app.knowledge import extract
from app.models import Item, KbNode, KbPoint, kb_node_items


def test_every_card_of_the_tree_carries_its_stale_count_and_this_month_s_publishers(client):
    session: Any = client.app.state.services.db.session()
    now = utcnow()
    try:
        branch = KbNode(kind="branch", name="记忆", focus="搭建")
        session.add(branch)
        session.flush()
        a = KbNode(kind="card", name="Agent 记忆分层", parent_id=branch.id, focus="搭建", card_kind="concept")
        b = KbNode(kind="card", name="记忆的淘汰策略", parent_id=branch.id, focus="搭建", card_kind="concept")
        session.add_all([a, b])
        session.flush()
        # two statements shown stale on one card, one on the other
        for card, n in ((a, 2), (b, 1)):
            for i in range(n):
                session.add(KbPoint(node_id=card.id, facet="principle", text=f"过时的说法 {i}", stale_by="run-new"))
            session.add(KbPoint(node_id=card.id, facet="principle", text="还站着的说法"))
        # OpenAI twice this month under a, once two months ago; Anthropic this month under b; one undated article
        # from Meituan under b counts by the day the library took it in
        rows = [
            ("https://example.com/o1", "o1", "openai", now - timedelta(days=5), a),
            ("https://example.com/o2", "o2", "openai", now - timedelta(days=60), a),
            ("https://example.com/o3", "o3", "openai", now - timedelta(days=2), a),
            ("https://example.com/a1", "a1", "anthropic", now - timedelta(days=20), b),
            ("https://example.com/x1", "x1", "meituan", None, b),
        ]
        for url, key, publisher, published, card in rows:
            item = Item(
                url=url,
                url_key=key,
                title=f"文章 {key}",
                source_name="Example",
                publisher=publisher,
                published_at=published,
                fetched_at=now - timedelta(days=1),
            )
            session.add(item)
            session.flush()
            extract.link(session, kb_node_items, node_id=card.id, item_id=item.id)
        ids = a.id, b.id, branch.id
        session.commit()
    finally:
        session.close()

    tree = client.get("/api/kb/tree").json()

    def find(nodes: list[dict[str, Any]], wanted: str) -> dict[str, Any]:
        for node in nodes:
            if node["id"] == wanted:
                return node
            hit = find(node.get("children") or [], wanted)
            if hit:
                return hit
        return {}

    card_a, card_b, top = (find(tree["roots"], i) for i in ids)
    assert card_a and card_b and top
    assert card_a["stale"] == 2 and card_a["items"] == 3
    assert card_a["publishers"] == {"openai": 2}  # the article from two months ago is not this month
    assert card_b["stale"] == 1 and card_b["items"] == 2
    assert card_b["publishers"] == {"anthropic": 1, "meituan": 1}  # the undated one counts by the day it came in
    # a branch adds its cards: three stale statements, three authors
    assert top["stale"] == 3 and top["publishers"] == {"openai": 2, "anthropic": 1, "meituan": 1}
    assert tree["counts"]["stale"] == 3

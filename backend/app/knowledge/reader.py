"""What the reader changes on the tree: a node added, renamed, moved, archived or merged, a point added by
hand, a point or a case patched. The machine's text is never edited: a point changes facet, star or 过时, a
case is turned down or starred again."""

from __future__ import annotations

from sqlalchemy import delete, select, update
from sqlalchemy.orm import Session

from app.base.utils import name_key, squash_ws, truncate, utcnow
from app.knowledge.extract import link
from app.knowledge.nodes import CARD_KINDS, CASE_FACET_KEYS, FACET_KEYS, FACETS, descendants, find_card, is_card
from app.knowledge.stale import MACHINE_REVIEWS, READER_KEPT
from app.models import (
    Item,
    KbCase,
    KbNode,
    KbPoint,
    KbSighting,
    kb_case_cards,
    kb_node_items,
    kb_node_tags,
)


def add_reader_point(
    session: Session, *, node: KbNode, text: str, facet: str = "", item: Item | None = None, quote: str = ""
) -> KbPoint:
    """A sentence the reader puts on a card by hand: ``origin='reader'`` (我确认的), with the article it rests on as
    evidence. The same words on the same card are not written twice; the point already there comes back. ``facet``
    is a facet key or the label the pages show, and anything the card has no room for lands in its first facet."""
    clean = truncate(squash_ws(text), 300)
    if not clean:
        raise ValueError("请写一句话")
    if not is_card(node) or node.status != "active":
        raise ValueError("这里不是一张在用的卡")
    key = name_key(clean)
    for point in session.execute(select(KbPoint).where(KbPoint.node_id == node.id)).scalars():
        if name_key(point.text) == key:
            return point
    allowed = FACETS[node.card_kind]
    chosen = FACET_KEYS.get(squash_ws(facet), "")
    point_facet = chosen if chosen in allowed else (facet if facet in allowed else allowed[0])
    point = KbPoint(
        node_id=node.id,
        facet=point_facet,
        text=clean,
        quote=truncate(squash_ws(quote), 240),
        state="single",
        origin="reader",
        item_id=item.id if item is not None else None,
        sort_order=0,
    )
    session.add(point)
    session.flush()
    return point


def add_node(
    session: Session, *, parent_id: str, kind: str, card_kind: str = "", name: str, name_en: str = ""
) -> KbNode:
    """A branch or an empty card the reader puts on the tree. The machine fills an empty card later."""
    parent = session.get(KbNode, parent_id)
    if parent is None or parent.status != "active":
        raise LookupError("位置不存在")
    clean = truncate(squash_ws(name), 80)
    if not clean:
        raise ValueError("请写一个名字")
    # A card is found by its name, so no two cards share one. A branch is found by its key, so its name need only
    # differ from the branches beside it: the designed tree has a Coding agent in three places.
    if kind == "card" and find_card(session, clean, include_archived=False) is not None:
        raise ValueError("已有同名的卡片")
    beside = session.execute(
        select(KbNode).where(KbNode.parent_id == parent.id, KbNode.kind == "branch", KbNode.status == "active")
    ).scalars()
    if kind == "branch" and any(name_key(row.name) == name_key(clean) for row in beside):
        raise ValueError("这个位置下已有同名的分支")
    if kind == "card":
        if card_kind not in CARD_KINDS:
            raise ValueError("请选择卡片的种类")
    elif kind != "branch":
        raise ValueError("节点类型不正确")
    node = KbNode(
        parent_id=parent.id,
        focus=parent.focus,
        kind=kind,
        card_kind=card_kind if kind == "card" else "",
        name=clean,
        name_en=truncate(squash_ws(name_en), 80),
        origin="user",
        placed_by="user" if kind == "card" else "",
        opened_at=utcnow(),  # the reader made it, so it is not waiting to be sorted
        sort_order=1000,
    )
    session.add(node)
    session.flush()
    return node


def rename_node(session: Session, node: KbNode, name: str) -> None:
    clean = truncate(squash_ws(name), 80)
    if not clean:
        raise ValueError("请写一个名字")
    node.name = clean


def move_node(session: Session, node: KbNode, parent_id: str | None) -> None:
    """Hang the node, with everything under it, somewhere else. A 关注点 stays where it is."""
    if node.parent_id is None:
        raise ValueError("关注点不能移动")
    if not parent_id or parent_id == node.id:
        raise ValueError("请选择一个位置")
    parent = session.get(KbNode, parent_id)
    if parent is None or parent.status != "active":
        raise LookupError("位置不存在")
    if parent_id in descendants(session, [node.id]):
        raise ValueError("不能移到自己的子节点下面")
    node.parent_id = parent.id
    inside = [node, *(session.get(KbNode, other_id) for other_id in descendants(session, [node.id]))]
    for other in inside:
        if other is None:
            continue
        other.focus = parent.focus  # the 关注点 a node belongs to is kept on every node under the root
        if other.kind == "card":
            other.placed_by = "user"  # the reader placed it: the machine leaves it there and learns from it
    session.flush()


def archive_node(session: Session, node: KbNode) -> None:
    """Take a node out of the tree. What hung under it moves up; the name is kept so it is not made again."""
    if node.parent_id is None:
        raise ValueError("关注点不能删除")
    for child in session.execute(select(KbNode).where(KbNode.parent_id == node.id)).scalars():
        child.parent_id = node.parent_id
    session.execute(update(KbCase).where(KbCase.branch_id == node.id).values(branch_id=node.parent_id))
    node.status, node.retired_by = "archived", "reader"
    session.flush()


def merge_nodes(session: Session, source: KbNode, target: KbNode) -> None:
    """Fold one card into another: its points, articles, cases and children go to the other card."""
    if source.parent_id is None or target.parent_id is None:
        raise ValueError("关注点不能合并")
    if source.id == target.id:
        raise ValueError("请选择另一张卡片")
    session.execute(update(KbPoint).where(KbPoint.node_id == source.id).values(node_id=target.id))
    items = session.execute(select(kb_node_items.c.item_id).where(kb_node_items.c.node_id == source.id)).scalars()
    for item_id in items:
        link(session, kb_node_items, node_id=target.id, item_id=item_id)
    cases = session.execute(select(kb_case_cards.c.case_id).where(kb_case_cards.c.node_id == source.id)).scalars()
    for case_id in cases:
        link(session, kb_case_cards, case_id=case_id, node_id=target.id)
    for tag in session.execute(select(kb_node_tags.c.tag).where(kb_node_tags.c.node_id == source.id)).scalars():
        link(session, kb_node_tags, node_id=target.id, tag=tag)
    session.execute(update(KbCase).where(KbCase.branch_id == source.id).values(branch_id=target.id))
    for child in session.execute(select(KbNode).where(KbNode.parent_id == source.id)).scalars():
        child.parent_id = target.id
    aliases = [label for label in (source.name, *(source.aliases or [])) if name_key(label) != name_key(target.name)]
    target.aliases = list(dict.fromkeys([*target.aliases, *aliases]))
    target.starred = target.starred or source.starred
    session.execute(delete(KbSighting).where(KbSighting.name_key == name_key(source.name)))
    source.status, source.parent_id = "archived", None
    session.flush()


def load_point(session: Session, point_id: str) -> KbPoint:
    point = session.get(KbPoint, point_id)
    if point is None:
        raise LookupError("知识点不存在")
    return point


def patch_point(
    session: Session,
    point: KbPoint,
    *,
    facet: str | None = None,
    starred: bool | None = None,
    stale: bool | None = None,
) -> None:
    """Star a point, move it to another facet of its card, or take off its 过时 mark. Its text is never changed.

    A mark the reader took off is not put back: the reader's word stands, as it does for a case."""
    if starred is not None:
        point.starred = starred
    if stale is False and point.stale_by:
        point.stale_by, point.stale_quote, point.stale_why, point.stale_at = None, "", "", None
        point.stale_kept = True
    if facet:
        if point.case_id is not None:
            allowed = CASE_FACET_KEYS
        else:
            node = session.get(KbNode, point.node_id) if point.node_id else None
            allowed = FACETS[node.card_kind] if node is not None else ()
        wanted = FACET_KEYS.get(facet, facet)
        if wanted not in allowed:
            raise ValueError("这个栏目不属于这类卡片")
        point.facet = wanted
    session.flush()


def patch_case(session: Session, case: KbCase, *, status: str | None = None, starred: bool | None = None) -> None:
    if status is not None:
        if status not in ("active", "rejected"):
            raise ValueError("实践案例的状态不正确")
        case.status = status
        if status == "active" and case.review.startswith(MACHINE_REVIEWS):
            case.review = READER_KEPT  # the reader says it stays: the machine does not take it out again
    if starred is not None:
        case.starred = starred
    session.flush()

"""The HTTP layer of collect: items and how far they are read, topics, scans and runs, tracked questions, the
briefs as they are read, and the followed feeds.

A route parses the request, calls the services it needs and returns its model. It writes no SQL and does not
commit (``tests/test_architecture.py``). The prefixes are the pages' addresses and do not change."""

from __future__ import annotations

from datetime import (
    timedelta,
)
from typing import (
    Any,
)

from fastapi import (
    APIRouter,
    Depends,
    Query,
    Request,
)
from pydantic import (
    BaseModel,
    Field,
)
from sqlalchemy import (
    delete,
    func,
    or_,
    select,
)
from sqlalchemy.orm import (
    Session,
)

from app.api import (
    get_services,
    get_session,
)
from app.api.research import (
    _guard_capacity,
)
from app.base.events import (
    log_activity,
)
from app.base.jobs import (
    retry as retry_run,
)
from app.base.preferences import (
    affinity_map,
    get_preferences,
    record_feedback,
)
from app.base.utils import (
    host_of,
    iso,
    utcnow,
)
from app.collect import (
    radar as radar_service,
)
from app.collect.analysis import (
    KINDS,
    analyze_items,
)
from app.collect.backlog import (
    worth_analysing,
)
from app.collect.ingest import (
    create_item_from_page,
    store_content,
)
from app.collect.library import (
    ItemFilter,
    query_items,
    related_items,
    topic_counts,
    topic_descendants,
)
from app.collect.poll import (
    poll_feeds,
)
from app.collect.ranking import (
    update_attention,
)
from app.collect.schemas import (
    FeedsResponse,
    ItemDetail,
    ItemRelatedResponse,
    ItemsResponse,
    ItemText,
    ItemTextMissing,
    PresetsResponse,
    QuestionsResponse,
    TopicsResponse,
)
from app.knowledge import signal
from app.knowledge.tree import item_knowledge
from app.models import (
    AgentQuestion,
    Explainer,
    Feed,
    Item,
    ItemContent,
    ItemMention,
    ItemRelation,
    KbCase,
    KbPoint,
    RadarPreset,
    ResearchTopic,
    Run,
    RunEvent,
    Topic,
    item_topics,
)
from app.pipeline.scan import start_scan
from app.schemas.base import (
    AnyRunDetail,
    RunEventsResponse,
    RunsResponse,
)
from app.schemas.me import (
    BriefsResponse,
)
from app.serializers import (
    feed_dict,
    item_card,
    item_detail,
    question_dict,
    run_brief,
    run_detail,
    topic_dict,
)

items = APIRouter(prefix="/items", tags=["items"])


topics = APIRouter(prefix="/topics", tags=["topics"])


def load_item(session: Session, item_id: str) -> Item:
    item = session.get(Item, item_id)
    if item is None:
        raise LookupError("条目不存在")
    return item


def _detail(session: Session, item: Item) -> dict[str, Any]:
    content = session.get(ItemContent, item.id)
    mentions = session.execute(select(ItemMention).where(ItemMention.item_id == item.id)).scalars()
    relations = session.execute(
        select(ItemRelation).where(or_(ItemRelation.from_item_id == item.id, ItemRelation.to_item_id == item.id))
    ).scalars()
    explainer = (
        session.execute(select(Explainer).where(Explainer.item_id == item.id).order_by(Explainer.created_at.desc()))
        .scalars()
        .first()
    )
    data = item_detail(item, content, list(mentions), list(relations), explainer)
    # what the knowledge tree holds from the item
    data["knowledge"] = item_knowledge(session, item)
    return data


def _rescore(session: Session, item: Item) -> None:
    prefs = get_preferences(session)
    update_attention(session, [item], prefs["weights"], prefs["half_life_days"], affinity_map(session))


# -- listing and reading ---------------------------------------------------------------
@items.get("", response_model=ItemsResponse)
def list_items(
    session: Session = Depends(get_session),
    q: str = "",
    topic_id: list[str] | None = Query(None),
    with_descendants: bool = True,
    source_type: list[str] | None = Query(None),
    kind: list[str] | None = Query(None),
    publisher: list[str] | None = Query(None),
    status: list[str] | None = Query(None),
    starred: bool = False,
    has_note: bool = False,
    unread: bool = False,
    unopened: bool = False,
    opened: bool = False,
    focus: list[str] | None = Query(None),
    has_content: bool = False,
    on_tree: bool = False,
    first_hand: bool | None = None,
    is_demo: bool | None = None,
    min_tech: int | None = None,
    max_pop: int | None = None,
    days: int | None = None,
    ids: list[str] | None = Query(None),
    pending: bool = False,
    sort: str = "attention",
    page: int = 1,
    page_size: int = 30,
) -> dict[str, Any]:
    rows, total = query_items(
        session,
        ItemFilter(
            q=q,
            topic_ids=topic_id or [],
            include_descendants=with_descendants,
            source_types=source_type or [],
            kinds=kind or [],
            publishers=publisher or [],
            statuses=status or [],
            starred=starred,
            has_note=has_note,
            unread=unread,
            unopened=unopened,
            opened=opened,
            focuses=focus or [],
            has_content=has_content,
            on_tree=on_tree,
            first_hand=first_hand,
            is_demo=is_demo,
            min_tech=min_tech,
            max_pop=max_pop,
            since=utcnow() - timedelta(days=days) if days else None,
            ids=ids or [],
            pending_analysis=pending,
            sort=sort,
            page=page,
            page_size=page_size,
        ),
    )
    cards = [item_card(row) for row in rows]
    marks = _tree_marks(session, [card["id"] for card in cards])
    for card in cards:
        card["tree"] = marks.get(card["id"], {"cards": 0, "points": 0, "cases": 0})
    return {"items": cards, "total": total, "page": page, "page_size": page_size}


def _tree_marks(session: Session, item_ids: list[str]) -> dict[str, dict[str, int]]:
    """What the knowledge tree holds from each of these items: the cards it gave statements to and how many,
    and the practice cases recorded from it. One query each for the whole page."""
    marks: dict[str, dict[str, int]] = {}
    if not item_ids:
        return marks
    for item_id, cards, points in session.execute(
        select(KbPoint.item_id, func.count(func.distinct(KbPoint.node_id)), func.count(KbPoint.id))
        .where(KbPoint.item_id.in_(item_ids))
        .group_by(KbPoint.item_id)
    ).all():
        marks[item_id] = {"cards": cards, "points": points, "cases": 0}
    for item_id, cases in session.execute(
        select(KbCase.item_id, func.count())
        .where(KbCase.item_id.in_(item_ids), KbCase.status == "active")
        .group_by(KbCase.item_id)
    ).all():
        marks.setdefault(item_id, {"cards": 0, "points": 0, "cases": 0})["cases"] = cases
    return marks


@items.get("/{item_id}", response_model=ItemDetail)
def get_item(item_id: str, session: Session = Depends(get_session)) -> dict[str, Any]:
    return _detail(session, load_item(session, item_id))


@items.post("/{item_id}/open")
def open_item(item_id: str, session: Session = Depends(get_session)) -> dict[str, Any]:
    """The reader opened the item. The first opening is kept; a later one changes nothing."""
    item = load_item(session, item_id)
    if item.opened_at is None:
        item.opened_at = utcnow()
    session.flush()
    return {"id": item.id, "opened_at": iso(item.opened_at)}


def _chunk(text: str, offset: int, max_chars: int) -> str:
    """Up to ``max_chars`` characters from ``offset``.

    The chunk ends at the last paragraph break inside the window, when there is one in its second half,
    so a table or a paragraph is not cut in two."""
    end = min(offset + max_chars, len(text))
    if end < len(text):
        cut = text.rfind("\n\n", offset + max_chars // 2, end)
        if cut > offset:
            end = cut
    return text[offset:end]


@items.get("/{item_id}/content", response_model=ItemText | ItemTextMissing)
def get_content(
    item_id: str, session: Session = Depends(get_session), offset: int = 0, max_chars: int = 6000
) -> dict[str, Any]:
    item = load_item(session, item_id)
    content = session.get(ItemContent, item.id)
    if content is None:
        return {"status": item.content_status, "format": "text", "text": "", "total_chars": 0, "error": "尚未获取正文"}
    max_chars = max(200, min(int(max_chars), 40000))
    chunk = _chunk(content.text, offset, max_chars)
    return {
        "status": content.status,
        "method": content.method,
        "format": content.format,
        "error": content.error,
        "fetched_at": iso(content.fetched_at),
        "text": chunk,
        "total_chars": len(content.text),
        "offset": offset,
        "next_offset": offset + len(chunk) if offset + len(chunk) < len(content.text) else None,
    }


@items.get("/{item_id}/related", response_model=ItemRelatedResponse)
def get_related(item_id: str, session: Session = Depends(get_session), limit: int = 8) -> dict[str, Any]:
    item = load_item(session, item_id)
    rows = related_items(session, item, max(1, min(limit, 20)))
    return {
        "related": [
            {**item_card(other), "reason": reason, "kind": kind, "score": round(score, 3)}
            for other, reason, kind, score in rows
        ]
    }


# -- editing ------------------------------------------------------------------------------
class ItemPatch(BaseModel):
    status: str | None = None
    starred: bool | None = None
    rating: int | None = None
    user_note: str | None = None
    kind: str | None = None
    title: str | None = None


@items.patch("/{item_id}")
def patch_item(item_id: str, body: ItemPatch, session: Session = Depends(get_session)) -> dict[str, Any]:
    item = load_item(session, item_id)
    if body.status is not None:
        if body.status not in ("inbox", "reading", "read", "ignored"):
            raise ValueError("阅读状态不正确")
        if body.status == "ignored" and item.status != "ignored":
            record_feedback(session, item, "ignore")
        item.status = body.status
    if body.starred is not None and body.starred != item.starred:
        if body.starred:
            record_feedback(session, item, "star")
        item.starred = body.starred
    if body.rating is not None:
        if body.rating not in (-1, 0, 1):
            raise ValueError("评分只能是 1、-1 或 0")
        if body.rating != 0 and body.rating != (item.rating or 0):
            record_feedback(session, item, "useful" if body.rating == 1 else "not_useful")
        item.rating = None if body.rating == 0 else body.rating
    if body.user_note is not None:
        item.user_note = body.user_note[:20000]
    if body.kind is not None:
        if body.kind not in KINDS:
            raise ValueError("类型不正确")
        item.kind = body.kind
    if body.title is not None and body.title.strip():
        item.title = body.title.strip()
    _rescore(session, item)
    session.flush()
    return _detail(session, item)


@items.post("/{item_id}/analyze")
def analyze(item_id: str, services=Depends(get_services), session: Session = Depends(get_session)) -> dict[str, Any]:
    item = load_item(session, item_id)
    from app.collect import judge
    from app.knowledge import extract

    judge.judge_items(services, session, [item])
    outcome = analyze_items(services, session, [item], force=True)
    if item.analysis_status != "done":
        from app.base.llm import LLMError

        raise LLMError("分析失败：" + ("；".join(outcome.failed) or "模型没有返回结果"))
    extract.extract_items(services, session, [item])
    return _detail(session, item)


class AnalyzePendingRequest(BaseModel):
    limit: int = Field(default=10, ge=1, le=50)


@items.post("/analyze-pending")
def analyze_pending(
    body: AnalyzePendingRequest, services=Depends(get_services), session: Session = Depends(get_session)
) -> dict[str, Any]:
    """Analyze the most attention-worthy items that are still worth a model call after a scan's per-run cap.

    That is the set the status dock counts as waiting, so the button that offers this never promises more than
    it does. Items not judged yet are judged first; the ones about neither 搭建 nor 测评 are left alone, and
    what is first-hand yields its points to the cards."""
    from app.collect import judge
    from app.knowledge import extract

    rows = list(
        session.execute(
            select(Item)
            .where(worth_analysing(signal.allowed()))
            .order_by(Item.attention_score.desc(), func.coalesce(Item.published_at, Item.created_at).desc())
            .limit(body.limit)
        ).scalars()
    )
    judge.judge_items(services, session, rows)
    rows = [item for item in rows if item.focus in judge.FOCUS and item.first_hand]
    outcome = analyze_items(services, session, rows)
    taken = extract.extract_items(services, session, [item for item in rows if item.analysis_status == "done"])
    return {
        "analyzed": len(outcome.done),
        "failed": len(outcome.failed),
        "new_topics": outcome.new_topics,
        **taken.summary(),
    }


@items.post("/{item_id}/fetch")
def fetch_content(
    item_id: str, services=Depends(get_services), session: Session = Depends(get_session)
) -> dict[str, Any]:
    """Read the full text of a stored item."""
    item = load_item(session, item_id)
    page = services.fetcher.fetch(item.url, max_chars=60000)
    if page.status == "failed":
        raise ValueError(f"无法获取正文：{page.error}")
    store_content(session, item, page)
    session.flush()
    return _detail(session, item)


class FromUrlRequest(BaseModel):
    url: str = Field(min_length=8, max_length=2000)
    analyze: bool = True
    fetch: bool = True


@items.post("/from-url", status_code=201)
def save_from_url(
    body: FromUrlRequest, services=Depends(get_services), session: Session = Depends(get_session)
) -> dict[str, Any]:
    """Save an article by its address: the page is read now, so the copy is more than a link."""
    if not services.fetcher.is_allowed(body.url):
        raise ValueError("只支持公开的 http(s) 链接")
    from app.base.utils import normalize_url

    normalized = normalize_url(body.url)
    if normalized is None:
        raise ValueError("链接格式不正确")
    item = session.execute(select(Item).where(Item.url_key == normalized[1])).scalars().first()
    if body.fetch:
        page = services.fetcher.fetch(body.url, max_chars=60000)
        if item is None and page.status == "failed":
            raise ValueError(f"无法读取该页面：{page.error}")
        if page.status != "failed":
            item = item or create_item_from_page(session, page, query="saved by user")
            if item is None:
                raise ValueError("链接格式不正确")
            store_content(session, item, page)
    elif item is None:
        raise ValueError("未读取到页面内容，无法创建条目")
    session.flush()
    if body.analyze and item.analysis_status != "done":
        analyze_items(services, session, [item])
    return _detail(session, item)


class TopicsPatch(BaseModel):
    add: list[str] = []
    remove: list[str] = []


@items.post("/{item_id}/topics")
def set_topics(item_id: str, body: TopicsPatch, session: Session = Depends(get_session)) -> dict[str, Any]:
    item = load_item(session, item_id)
    if body.remove:
        session.execute(
            delete(item_topics).where(item_topics.c.item_id == item.id, item_topics.c.topic_id.in_(body.remove))
        )
    for topic_id in body.add:
        if session.get(Topic, topic_id) is not None:
            session.execute(
                item_topics.delete().where(item_topics.c.item_id == item.id, item_topics.c.topic_id == topic_id)
            )
            session.execute(
                item_topics.insert().values(
                    item_id=item.id, topic_id=topic_id, confidence=1.0, origin="user", reason="手动归类"
                )
            )
    session.refresh(item)
    _rescore(session, item)
    session.flush()
    return _detail(session, item)


class RelationRequest(BaseModel):
    target_id: str = Field(min_length=1)
    reason: str = Field(default="", max_length=500)


@items.post("/{item_id}/relations", status_code=201)
def add_relation(item_id: str, body: RelationRequest, session: Session = Depends(get_session)) -> dict[str, Any]:
    item = load_item(session, item_id)
    target = load_item(session, body.target_id)
    if target.id == item.id:
        raise ValueError("不能关联到自身")
    session.merge(ItemRelation(from_item_id=item.id, to_item_id=target.id, kind="user", reason=body.reason, score=1.0))
    session.flush()
    return _detail(session, item)


@items.delete("/{item_id}/relations/{target_id}", status_code=204)
def remove_relation(item_id: str, target_id: str, session: Session = Depends(get_session)) -> None:
    load_item(session, item_id)
    session.execute(
        delete(ItemRelation).where(
            ItemRelation.kind == "user",
            or_(
                (ItemRelation.from_item_id == item_id) & (ItemRelation.to_item_id == target_id),
                (ItemRelation.from_item_id == target_id) & (ItemRelation.to_item_id == item_id),
            ),
        )
    )


# -- taxonomy --------------------------------------------------------------------------
def _nested(topics: list[Topic], counts: dict[str, dict[str, int]]) -> list[dict[str, Any]]:
    nodes = {topic.id: topic_dict(topic, counts) for topic in topics}
    for node in nodes.values():
        node["children"] = []
    roots = []
    for topic in topics:
        node = nodes[topic.id]
        parent = nodes.get(topic.parent_id) if topic.parent_id else None
        if parent is None:
            roots.append(node)
        else:
            parent["children"].append(node)
    for node in nodes.values():
        node["children"].sort(key=lambda child: (child["sort_order"], child["name"]))
    return roots


@topics.get("", response_model=TopicsResponse)
def list_topics(session: Session = Depends(get_session), days: int = 7) -> dict[str, Any]:
    topics_ = list(session.execute(select(Topic)).scalars())
    counts = topic_counts(session, days)
    return {
        "tree": _nested([topic for topic in topics_ if topic.status == "active"], counts),
        "proposed": [topic_dict(topic, counts) for topic in topics_ if topic.status == "proposed"],
        "archived": [topic_dict(topic, counts) for topic in topics_ if topic.status == "archived"],
        "all": [topic_dict(topic, counts) for topic in topics_ if topic.status != "archived"],
    }


class TopicRequest(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    name_en: str = Field(default="", max_length=80)
    parent_id: str | None = None
    description: str = Field(default="", max_length=2000)
    aliases: list[str] = []


class TopicPatch(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=80)
    name_en: str | None = Field(default=None, max_length=80)
    parent_id: str | None = None
    description: str | None = Field(default=None, max_length=2000)
    aliases: list[str] | None = None
    status: str | None = None


def _load_topic(session: Session, topic_id: str) -> Topic:
    topic = session.get(Topic, topic_id)
    if topic is None:
        raise LookupError("分类不存在")
    return topic


@topics.post("", status_code=201)
def add_topic(body: TopicRequest, session: Session = Depends(get_session)) -> dict[str, Any]:
    name = body.name.strip()
    if session.execute(select(Topic).where(Topic.name == name)).scalars().first() is not None:
        raise ValueError("已有同名分类")
    if body.parent_id:
        _load_topic(session, body.parent_id)
    topic = Topic(
        name=name,
        name_en=body.name_en.strip(),
        parent_id=body.parent_id or None,
        description=body.description,
        aliases=body.aliases,
        origin="user",
    )
    session.add(topic)
    session.flush()
    return topic_dict(topic)


@topics.patch("/{topic_id}")
def patch_topic(topic_id: str, body: TopicPatch, session: Session = Depends(get_session)) -> dict[str, Any]:
    topic = _load_topic(session, topic_id)
    if body.status is not None:
        if body.status not in ("active", "proposed", "archived"):
            raise ValueError("分类状态不正确")
        topic.status = body.status
    if body.name:
        topic.name = body.name.strip()
    if body.name_en is not None:
        topic.name_en = body.name_en.strip()
    if "parent_id" in body.model_fields_set:
        if (
            body.parent_id
            and body.parent_id != topic.id
            and not topic_descendants(session, [topic.id]) & {body.parent_id}
        ):
            topic.parent_id = body.parent_id
        else:
            topic.parent_id = None
    if body.description is not None:
        topic.description = body.description
    if body.aliases is not None:
        topic.aliases = [alias.strip() for alias in body.aliases if alias.strip()]
    session.flush()
    return topic_dict(topic)


@topics.delete("/{topic_id}", status_code=204)
def delete_topic(topic_id: str, session: Session = Depends(get_session)) -> None:
    """Only an unused topic can be deleted; one with items must be merged or archived."""
    topic = _load_topic(session, topic_id)
    used = session.execute(
        select(func.count()).select_from(item_topics).where(item_topics.c.topic_id == topic_id)
    ).scalar_one()
    if used:
        raise ValueError(f"该分类下还有 {used} 条内容，请合并到其他分类或归档")
    session.delete(topic)


class MergeRequest(BaseModel):
    into_id: str


@topics.post("/{topic_id}/merge", status_code=204)
def merge_topic(topic_id: str, body: MergeRequest, session: Session = Depends(get_session)) -> None:
    from app.collect.library import merge_topics

    merge_topics(session, topic_id, body.into_id)


radar = APIRouter(prefix="/radar", tags=["radar"])


runs = APIRouter(prefix="/runs", tags=["runs"])


questions = APIRouter(prefix="/agent-questions", tags=["agent-questions"])


_OPEN = ("queued", "running")


class PresetRequest(BaseModel):
    scope: str = "industry"
    label: str = Field(min_length=1, max_length=60)
    question: str = Field(min_length=4, max_length=500)
    queries_hint: list[str] = []


def _load_run(session: Session, run_id: str) -> Run:
    run = session.get(Run, run_id)
    if run is None:
        raise LookupError("任务不存在")
    return run


# -- presets -----------------------------------------------------------------------
@radar.get("/presets", response_model=PresetsResponse)
def list_presets(session: Session = Depends(get_session)) -> dict[str, Any]:
    rows = session.execute(select(RadarPreset).order_by(RadarPreset.scope, RadarPreset.sort_order)).scalars()
    return {
        "presets": [
            {"id": row.id, "scope": row.scope, "label": row.label, "question": row.question, "origin": row.origin}
            for row in rows
        ]
    }


@radar.post("/presets", status_code=201)
def add_preset(body: PresetRequest, session: Session = Depends(get_session)) -> dict[str, Any]:
    order = (
        session.execute(
            select(RadarPreset.sort_order)
            .where(RadarPreset.scope == body.scope)
            .order_by(RadarPreset.sort_order.desc())
        )
        .scalars()
        .first()
        or 0
    )
    row = RadarPreset(
        scope=body.scope,
        label=body.label,
        question=body.question,
        queries_hint=body.queries_hint,
        origin="user",
        sort_order=order + 1,
    )
    session.add(row)
    session.flush()
    return {"id": row.id, "scope": row.scope, "label": row.label, "question": row.question, "origin": row.origin}


@radar.delete("/presets/{preset_id}", status_code=204)
def delete_preset(preset_id: str, session: Session = Depends(get_session)) -> None:
    row = session.get(RadarPreset, preset_id)
    if row is not None:
        session.delete(row)


# -- scans --------------------------------------------------------------------------
# There is no route that starts a scan: the scheduler starts the daily one, 深挖 starts one per tracked
# question (ADR 0009), and a 课题 has its own dig (api/research_topics_jobs.py). What is left here is the history.
@radar.get("/runs", response_model=RunsResponse)
def list_scans(
    session: Session = Depends(get_session), scope: str | None = None, limit: int = 20, type: str | None = None
) -> dict[str, Any]:
    """The issues. With ``type`` another kind of run is listed instead, such as ``synthesis``."""
    stmt = select(Run).where(Run.type == (type if type in ("radar", "research", "synthesis", "slide") else "radar"))
    if scope in ("industry", "agent"):
        stmt = stmt.where(Run.scope == scope)
    rows = session.execute(stmt.order_by(Run.created_at.desc()).limit(max(1, min(limit, 100)))).scalars()
    return {"runs": [run_brief(row) for row in rows]}


# -- runs (shared by scans and research) --------------------------------------------
@runs.get("", response_model=RunsResponse)
def list_runs(session: Session = Depends(get_session), type: str | None = None, limit: int = 20) -> dict[str, Any]:
    stmt = select(Run)
    if type in ("radar", "research", "slide", "synthesis", "import", "review"):
        stmt = stmt.where(Run.type == type)
    rows = session.execute(stmt.order_by(Run.created_at.desc()).limit(max(1, min(limit, 100)))).scalars()
    return {"runs": [run_brief(row) for row in rows]}


@runs.post("/{run_id}/retry", status_code=202)
def retry_failed(
    run_id: str, services=Depends(get_services), session: Session = Depends(get_session)
) -> dict[str, Any]:
    """「重试」: start a failed run's work again as a new run with the same question, depth and links. The daily
    scan is refused here (ADR 0009); the page says why."""
    run = session.get(Run, run_id)
    if run is None:
        raise LookupError("运行不存在")
    _guard_capacity(services, session)
    return {"run": run_brief(retry_run(services, session, run))}


@runs.get("/{run_id}", response_model=AnyRunDetail)
def get_run(run_id: str, session: Session = Depends(get_session)) -> dict[str, Any]:
    events = session.execute(select(RunEvent).where(RunEvent.run_id == run_id).order_by(RunEvent.seq)).scalars()
    return run_detail(_load_run(session, run_id), list(events))


@runs.get("/{run_id}/events", response_model=RunEventsResponse)
def run_events(run_id: str, session: Session = Depends(get_session), after: int = 0) -> dict[str, Any]:
    """Polling endpoint: only events newer than ``after``."""
    run = _load_run(session, run_id)
    stmt = select(RunEvent).where(RunEvent.run_id == run_id)
    if after > 0:
        stmt = stmt.where(RunEvent.seq > after)
    events = session.execute(stmt.order_by(RunEvent.seq)).scalars()
    return {
        "id": run.id,
        "status": run.status,
        "error": run.error,
        "events": [
            {
                "seq": event.seq,
                "kind": event.kind,
                "message": event.message,
                "data": event.data or {},
                "created_at": event.created_at.isoformat() + "Z",
            }
            for event in events
        ],
    }


@runs.post("/{run_id}/cancel")
def cancel_run(run_id: str, services=Depends(get_services), session: Session = Depends(get_session)) -> dict[str, Any]:
    run = _load_run(session, run_id)
    if run.status not in _OPEN:
        raise ValueError("任务已经结束")
    if not services.jobs.cancel(run_id):  # already finished or unknown
        run.status, run.finished_at = "cancelled", run.finished_at
    return {"ok": True}


@runs.delete("/{run_id}", status_code=204)
def delete_run(run_id: str, session: Session = Depends(get_session)) -> None:
    run = session.get(Run, run_id)
    if run is not None and run.status not in _OPEN:
        session.delete(run)


# -- Agent Research Radar -------------------------------------------------------------
def _load_question(session: Session, question_id: str) -> AgentQuestion:
    row = session.get(AgentQuestion, question_id)
    if row is None:
        raise LookupError("问题不存在")
    return row


@questions.get("", response_model=QuestionsResponse)
def list_questions(session: Session = Depends(get_session)) -> dict[str, Any]:
    rows = session.execute(
        select(AgentQuestion).where(AgentQuestion.status != "archived").order_by(AgentQuestion.created_at)
    ).scalars()
    active, proposed = [], []
    for row in rows:
        (proposed if row.status == "proposed" else active).append(
            question_dict(row, session.get(Run, row.last_run_id) if row.last_run_id else None)
        )
    return {"active": active, "proposed": proposed}


class QuestionRequest(BaseModel):
    question: str = Field(min_length=4, max_length=500)
    rationale: str = ""
    topic_id: str | None = None


class QuestionPatch(BaseModel):
    status: str | None = None
    question: str | None = None
    rationale: str | None = None
    topic_id: str | None = None


@questions.post("", status_code=201)
def add_question(body: QuestionRequest, session: Session = Depends(get_session)) -> dict[str, Any]:
    row = AgentQuestion(
        question=body.question.strip(), rationale=body.rationale, topic_id=body.topic_id, origin="user", status="active"
    )
    session.add(row)
    session.flush()
    log_activity(session, "agent-radar", f"新增跟踪问题：{row.question[:60]}", {"id": row.id})
    return question_dict(row)


@questions.patch("/{question_id}")
def patch_question(question_id: str, body: QuestionPatch, session: Session = Depends(get_session)) -> dict[str, Any]:
    row = _load_question(session, question_id)
    if body.status is not None:
        if body.status not in ("active", "paused", "archived"):
            raise ValueError("状态只能是 active、paused 或 archived")
        row.status = body.status
    if body.question:
        row.question = body.question.strip()
    if body.rationale is not None:
        row.rationale = body.rationale
    if "topic_id" in body.model_fields_set:
        row.topic_id = body.topic_id
    session.flush()
    return question_dict(row)


@questions.delete("/{question_id}", status_code=204)
def delete_question(question_id: str, session: Session = Depends(get_session)) -> None:
    session.delete(_load_question(session, question_id))


class DigRequest(BaseModel):
    time_range: str | None = None
    depth: str = "standard"


@questions.post("/{question_id}/dig", status_code=202)
def dig(
    question_id: str, body: DigRequest, services=Depends(get_services), session: Session = Depends(get_session)
) -> dict[str, Any]:
    row = _load_question(session, question_id)
    if row.status == "proposed":
        row.status = "active"  # digging into a proposed question is accepting it
    active = session.execute(select(Run).where(Run.status.in_(_OPEN))).scalars().all()
    if len(active) >= max(1, services.settings.max_concurrent_jobs):
        raise ValueError("已有任务在运行，请等待它完成或先取消")
    # a 课题 made from this question takes the dig as its own
    topic = (
        session.execute(select(ResearchTopic.id).where(ResearchTopic.legacy_question_id == row.id)).scalars().first()
    )
    run = radar_service.create_scan(
        session,
        scope="agent",
        question=row.question,
        question_id=row.id,
        topic_id=topic,
        time_range=body.time_range,
        depth=body.depth,
    )
    start_scan(services, run)  # the run body lives in the pipeline: it crosses domains after the search
    return run_brief(run)


briefs = APIRouter(prefix="/briefs", tags=["briefs"])


@briefs.get("", response_model=BriefsResponse)
def list_briefs(
    session: Session = Depends(get_session), scope: str | None = None, limit: int = 30, full: int = 100
) -> dict[str, Any]:
    """Finished radar scans, newest first: each with its counts, lines, article and sources, without its event log.

    One request gives the home page and the list of past briefs what they need; ``/runs/{id}`` would cost one
    request per brief and carry the events along. Only the newest ``full`` carry the whole result; the rest keep
    the counts and the lines and say ``trimmed``, and are read in full when one is opened."""
    stmt = select(Run).where(Run.type == "radar", Run.status == "completed")
    if scope in ("industry", "agent"):
        stmt = stmt.where(Run.scope == scope)
    rows = session.execute(stmt.order_by(Run.created_at.desc()).limit(max(1, min(limit, 100)))).scalars()
    briefs = []
    for index, row in enumerate(rows):
        data = run_detail(row, [])
        del data["events"]
        if index >= max(0, full):
            brief = (data["result"] or {}).get("brief") or {}
            data["result"] = {"brief": {key: brief.get(key) for key in ("counts", "lines", "since")}}
            data["trimmed"] = True
        briefs.append(data)
    return {"briefs": briefs}


feeds = APIRouter(prefix="/feeds", tags=["feeds"])


# -- feeds ------------------------------------------------------------------------------
class FeedRequest(BaseModel):
    url: str = Field(min_length=8, max_length=2000)
    name: str = Field(default="", max_length=120)
    topic_id: str | None = None


class FeedPatch(BaseModel):
    enabled: bool | None = None
    name: str | None = Field(default=None, max_length=120)


def _load_feed(session: Session, feed_id: str) -> Feed:
    feed = session.get(Feed, feed_id)
    if feed is None:
        raise LookupError("订阅源不存在")
    return feed


@feeds.get("", response_model=FeedsResponse)
def list_feeds(request: Request, session: Session = Depends(get_session)) -> dict[str, Any]:
    return {"feeds": [feed_dict(feed) for feed in session.execute(select(Feed).order_by(Feed.created_at)).scalars()]}


@feeds.post("", status_code=201)
def add_feed(
    body: FeedRequest, services=Depends(get_services), session: Session = Depends(get_session)
) -> dict[str, Any]:
    url = body.url.strip()
    provider = services.search.providers.get("feeds")
    try:
        title, entries = provider.fetch_feed(url)
    except Exception as exc:
        raise ValueError(f"无法读取该订阅源：{getattr(exc, 'message', exc)}") from exc
    if session.execute(select(Feed).where(Feed.url == url)).scalars().first() is not None:
        raise ValueError("该订阅源已存在")
    feed = Feed(
        url=url,
        name=body.name.strip() or title or host_of(url),
        enabled=True,
        topic_id=body.topic_id,
        origin="user",
        last_status="ok",
        last_fetched_at=utcnow(),
    )
    session.add(feed)
    session.flush()
    log_activity(session, "feeds", f"新增官方博客源：{feed.name}", {"id": feed.id})
    return {**feed_dict(feed), "entries": len(entries)}


@feeds.patch("/{feed_id}")
def patch_feed(feed_id: str, body: FeedPatch, session: Session = Depends(get_session)) -> dict[str, Any]:
    feed = _load_feed(session, feed_id)
    if body.enabled is not None:
        feed.enabled = body.enabled
    if body.name is not None and body.name.strip():
        feed.name = body.name.strip()
    session.flush()
    return feed_dict(feed)


@feeds.delete("/{feed_id}", status_code=204)
def delete_feed(feed_id: str, session: Session = Depends(get_session)) -> None:
    session.delete(_load_feed(session, feed_id))


@feeds.post("/check")
def check_feeds(services=Depends(get_services), session: Session = Depends(get_session)) -> dict[str, Any]:
    """Fetch every feed once and record whether it is reachable."""
    provider = services.search.providers.get("feeds")
    rows = []
    for feed in session.execute(select(Feed).where(Feed.enabled.is_(True)).order_by(Feed.created_at)).scalars():
        try:
            _, entries = provider.fetch_feed(feed.url)
            feed.last_status, feed.last_error = "ok", ""
            rows.append({"id": feed.id, "ok": True, "entries": len(entries)})
        except Exception as exc:
            message = getattr(exc, "message", str(exc))
            feed.last_status, feed.last_error = "error", message
            rows.append({"id": feed.id, "ok": False, "error": message})
        feed.last_fetched_at = utcnow()
    session.flush()
    return {"results": rows}


@feeds.post("/poll")
def poll_followed_feeds(services=Depends(get_services), session: Session = Depends(get_session)) -> dict[str, Any]:
    """Fetch the followed feeds once and keep what is new. The Hub asks for this when it is opened."""
    result = poll_feeds(services, session)
    if result.get("added"):
        log_activity(session, "feeds", f"拉取订阅：新收录 {result['added']} 条", {"added": result["added"]})
    return result


# Mounted in the order the pages met them before this file existed; ``app.api.build_api_router`` keeps
# that order among the other domains' routers.
routers = (radar, runs, questions, items, topics, feeds, briefs)

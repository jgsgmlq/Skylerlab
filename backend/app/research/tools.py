"""The tools the agent is given: web and source searches, reading a page, the knowledge base, saving a find, and
the three proposals. They read the library (收集) and the tree (知识) and write the research domain's own
proposals, so they are the research domain's. The scan's agent, the tutor and the chat use them too, so nobody
imports this file: ``app/registration.py`` registers it under ``AGENT_TOOLS`` and ``base.agent.build_tools``
hands it out. Each tool is a function of the context that closes over it, bound here to a description and a schema."""

from __future__ import annotations

from collections.abc import Callable, Iterable
from typing import Any

from sqlalchemy import select

from app.base.agent import ToolContext, ToolInputError, ToolSpec
from app.base.preferences import get_preferences, record_feedback
from app.base.search import KINDS, SearchQuery, normalize_time_range
from app.base.search.base import relevance_terms
from app.base.utils import clamp, iso, normalize_url, squash_ws, truncate, utcnow
from app.collect import ingest
from app.collect.ingest import PRIMARY_RANK, create_item_from_page, store_content
from app.collect.library import quick_search
from app.collect.publishers import feed_publisher, publisher_name
from app.collect.ranking import update_attention
from app.knowledge import tree
from app.models import Feed, Item, ItemContent

# knowledge points returned before the items, whatever max_results the model asked for
POINT_RESULTS = 6
_PROPOSAL_NAMES = {"question": "追踪问题", "extension": "延伸方向", "topic": "新增分类"}


def _text(args: dict[str, Any], key: str) -> str:
    value = squash_ws(str(args.get(key) or ""))
    if not value:
        raise ToolInputError(f"参数 {key} 不能为空")
    return value


def _str_list(value: Any) -> list[str] | None:
    if value is None or value == "":
        return None
    values = value if isinstance(value, list) else [value]
    cleaned = [str(entry).strip().lower() for entry in values if str(entry).strip()]
    return cleaned[:8] or None


def _row(ctx: ToolContext, item: Item, depth: str = "snippet", snippet_chars: int = 260) -> dict[str, Any]:
    signals = {key: value for key, value in (item.extra or {}).items() if isinstance(value, (int, float))}
    return {
        "cite": ctx.registry.register(item, depth),
        "item_id": item.id,
        "title": item.title,
        "url": item.url,
        "source": item.source_name,
        "publisher": publisher_name(item.publisher),
        "type": item.source_type,
        "published_at": iso(item.published_at),
        "snippet": truncate(item.snippet, snippet_chars),
        "signals": signals,
        "seen_in_sources": item.mention_count,
        "content": item.content_status,
        "analyzed": item.analysis_status == "done",
        **({"previous_issue": True} if item.id in ctx.reported else {}),
    }


def _point_where(point: dict[str, Any]) -> str:
    """Where a knowledge point stands, in one line: the path down the tree to its card, or the practice case."""
    if point["kind"] == "card":
        card = point["card"]
        return " › ".join([*card["path"], card["name"]]) + _written_in(point)
    case = point["case"]
    return " › ".join([*case["path"], f"实践案例：{case['name']}（{case['team']}）"]) + _written_in(point)


def _written_in(point: dict[str, Any]) -> str:
    """That a 成稿 writes the statement, and in which section: the reader's own text, with its citation."""
    doc = point.get("doc")
    if not doc:
        return ""
    cited = f"，引用 [{doc['ref']}]" if doc.get("ref") is not None else ""
    return f"；读者成稿《{doc['title']}》{'§' + doc['section'] if doc.get('section') else ''}也这样写{cited}"


def _search(
    ctx: ToolContext,
    kind: str,
    query: str,
    *,
    time_range: str | None = None,
    max_results: Any = 8,
    domains: Any = None,
    topic: str = "general",
    options: dict[str, Any] | None = None,
) -> dict[str, Any]:
    query = squash_ws(str(query or ""))[:300]
    if not query and kind not in ("feeds", "wechat"):  # a sweep of the followed sources legitimately has no keywords
        raise ToolInputError("参数 query 不能为空")
    request = SearchQuery(
        query=query,
        max_results=int(clamp(max_results, 1, 15, 8)),
        time_range=normalize_time_range(time_range),
        domains=_str_list(domains),
        topic=topic,
        options=dict(options or {}),
    )
    prefs = get_preferences(ctx.session)
    outcome = ctx.services.search.search_multi(kind, request, prefs.get("enabled_providers") or None)
    result = ingest.ingest_hits(ctx.session, outcome.hits, run_id=ctx.run_id, query=query)
    ctx.session.commit()
    ctx.searches += 1
    ctx.providers_used.update(outcome.status)
    ctx.provider_status.update(outcome.status)
    ctx.emit(
        "search",
        f"{KINDS[kind][0]}检索「{truncate(query, 60)}」" if query else _SWEEP_MESSAGES[kind],
        {"kind": kind, "query": query, "time_range": request.time_range, "providers": outcome.status, **result.counts},
    )

    def priority(item: Item) -> tuple[int, int]:
        # Most first-hand and most corroborated first; within that, the order the search returned.
        return (-PRIMARY_RANK.get(item.source_type, 9), -min(item.mention_count or 1, 5))

    ordered = sorted(result.items, key=priority, reverse=True)
    # Everything stored by this search belongs to the run and gets a citation number, even what is
    # not shown: the model is told how much was held back and can look it up in the knowledge base.
    rows = [_row(ctx, item) for item in ordered]
    payload: dict[str, Any] = {
        "query": query,
        "providers": outcome.status,
        **result.counts,
        "results": rows[:14],
    }
    if len(rows) > 14:
        payload["not_listed"] = len(rows) - 14
        payload["note"] = (
            f"另有 {len(rows) - 14} 条已存入知识库但未在此列出；需要时用 search_knowledge_base 按关键词检索。"
        )
    if not outcome.status:
        payload["error"] = "该类信息源未配置或未启用"
    elif outcome.errors:
        payload["error"] = outcome.errors
    return payload


# Search tools and the kind of source they query. A tool is offered only while that kind has a usable provider.
SEARCH_KINDS = {
    "web_search": "web",
    "search_papers": "papers",
    "search_github": "code",
    "search_models": "models",
    "search_hackernews": "community",
    "scan_feeds": "feeds",
    "scan_official": "wechat",
}
_SWEEP_MESSAGES = {
    "feeds": "官方博客巡检：时间范围内的全部文章",
    "wechat": "公众号与官网巡检：大厂官方账号和自家网站上与主题相关的文章",
}


def tools_for(ctx: ToolContext, names: Iterable[str] | None = None) -> list[ToolSpec]:
    session, registry = ctx.session, ctx.registry

    def _propose(kind: str, title: str, reason: str) -> dict[str, Any]:
        ctx.proposals.append({"type": kind, "title": title, "reason": reason})
        ctx.emit(
            "proposal",
            f"AI 提出建议（{_PROPOSAL_NAMES[kind]}）：{truncate(title, 60)}",
            {"type": kind, "title": title, "reason": reason},
        )
        return {"ok": True, "note": "已记录为建议，等待用户决定；不会自动执行"}

    handlers: dict[str, Callable[..., Any]] = {
        "web_search": lambda query, time_range=None, domains=None, max_results=10, topic="general", **_: _search(
            ctx,
            "web",
            query,
            time_range=time_range,
            max_results=max_results,
            domains=domains,
            topic="news" if str(topic).lower() == "news" else "general",
        ),
        "search_papers": lambda query, time_range=None, max_results=8, **_: _search(
            ctx, "papers", query, time_range=time_range, max_results=max_results
        ),
        "search_github": lambda query, time_range=None, max_results=8, mode="new", **_: _search(
            ctx,
            "code",
            query,
            time_range=time_range,
            max_results=max_results,
            options={"github_mode": "new" if str(mode) != "top" else "top"},
        ),
        "search_models": lambda query, time_range=None, max_results=8, **_: _search(
            ctx, "models", query, time_range=time_range, max_results=max_results
        ),
        "search_hackernews": lambda query, time_range=None, max_results=8, **_: _search(
            ctx, "community", query, time_range=time_range, max_results=max_results
        ),
        "propose_extension": lambda title, reason="", **_: _propose(
            "extension", _text({"title": title}, "title"), squash_ws(str(reason or ""))
        ),
        "propose_question": lambda question, reason="", **_: _propose(
            "question", _text({"question": question}, "question"), squash_ws(str(reason or ""))
        ),
        "propose_topic": lambda name, reason="", **_: _propose(
            "topic", _text({"name": name}, "name"), squash_ws(str(reason or ""))
        ),
    }

    def scan_feeds(keywords: str = "", time_range: str | None = None, max_results: int = 8, **_: Any) -> dict[str, Any]:
        feeds = list(session.execute(select(Feed).where(Feed.enabled.is_(True))).scalars())
        if not feeds:
            return {"results": [], "error": "没有启用的官方博客源，可在偏好设置中添加"}
        feed_status: dict[str, dict[str, Any]] = {}
        payload = _search(
            ctx,
            "feeds",
            keywords or "",
            time_range=time_range,
            max_results=max_results,
            options={
                "feeds": [
                    {"id": feed.id, "url": feed.url, "name": feed.name, "publisher": feed_publisher(feed.url)}
                    for feed in feeds
                ],
                "feed_status": feed_status,
                "per_feed": 6,
            },
        )
        for feed in feeds:
            state = feed_status.get(feed.id)
            if state is None:
                continue
            feed.last_status = "ok" if state.get("ok") else "error"
            feed.last_error = state.get("error") or ""
            feed.last_fetched_at = utcnow()
        session.commit()
        payload["feed_status"] = {feed.name or feed.url: feed_status.get(feed.id, {}) for feed in feeds}
        return payload

    def _stored_keys(keys: list[str]) -> set[str]:
        """The addresses of ``keys`` the knowledge base already holds."""
        return set(session.execute(select(Item.url_key).where(Item.url_key.in_(keys))).scalars()) if keys else set()

    def scan_official(
        keywords: str = "", time_range: str | None = None, max_results: int = 10, **_: Any
    ) -> dict[str, Any]:
        wechat_status: dict[str, dict[str, Any]] = {}
        return _search(
            ctx,
            "wechat",
            keywords or "",
            time_range=time_range,
            max_results=max_results,
            options={
                "terms": relevance_terms(keywords or ""),
                "per_publisher": int(clamp(max_results, 1, 15, 10)),
                "known": _stored_keys,
                "wechat_status": wechat_status,
            },
        )

    def read_page(url: str = "", offset: int = 0, max_chars: int = 6000, **_: Any) -> dict[str, Any]:
        url = _text({"url": url}, "url")
        if not ctx.services.fetcher.is_allowed(url):
            raise ToolInputError("只允许读取公开的 http(s) 地址")
        offset = int(clamp(offset, 0, 10_000_000, 0))
        max_chars = int(clamp(max_chars, 1000, 12000, 6000))
        item = None
        normalized = normalize_url(url)
        if normalized:
            item = session.execute(select(Item).where(Item.url_key == normalized[1])).scalars().first()
        page = ctx.services.fetcher.fetch(url, max_chars=40000)
        ctx.reads += 1
        if page.status == "failed":
            ctx.emit(
                "warn", f"读取失败：{truncate(item.title if item else url, 60)}", {"url": url, "error": page.error}
            )
            return {"error": page.error or "无法读取该页面", "url": url, "item_id": item.id if item else None}
        if item is None:
            item = create_item_from_page(session, page, run_id=ctx.run_id, query="followed link")
        if item is None:
            return {"error": "无法识别该链接", "url": url}
        content = store_content(session, item, page)
        session.commit()
        depth = "fulltext" if page.fulltext else "snippet"
        if page.fulltext:
            ctx.fulltext_reads += 1
        ctx.emit(
            "read",
            f"{'阅读全文' if page.fulltext else '读取（仅部分内容）'}：{truncate(item.title, 60)}",
            {"url": url, "chars": len(content.text), "method": page.method},
        )
        chunk = content.text[offset : offset + max_chars]
        end = offset + len(chunk)
        return {
            "cite": registry.register(item, depth),
            "item_id": item.id,
            "title": item.title,
            "url": item.url,
            "source": item.source_name,
            "published_at": iso(item.published_at),
            "read": "fulltext" if page.fulltext else "partial",
            "total_chars": len(content.text),
            "offset": offset,
            "text": chunk,
            "next_offset": end if end < len(content.text) else None,
            "note": page.error or None,
        }

    def search_knowledge_base(query: str = "", max_results: int = 8, **_: Any) -> dict[str, Any]:
        query = _text({"query": query}, "query")
        wanted = int(clamp(max_results, 1, 15, 8))
        # What the tree holds comes first: statements already taken from sources that passed the gate, each with
        # where it stands. Then the items, which are collected but may never have been analysed.
        points = tree.search_points(session, query, min(wanted, POINT_RESULTS))
        hits = quick_search(session, query, wanted)
        # every statement's own article, and the newer one that showed it to be 过时
        ids = [point["item_id"] for point in points]
        ids += [point["stale_by"] for point in points if point.get("stale_by")]
        articles = {item.id: item for item in session.execute(select(Item).where(Item.id.in_(ids))).scalars()}
        ctx.emit(
            "kb", f"检索知识库「{truncate(query, 60)}」", {"query": query, "points": len(points), "found": len(hits)}
        )
        rows = []
        for item in hits:
            row = _row(ctx, item, "kb", 400)
            if item.analysis is not None and item.analysis.data.get("summary"):
                row["kb_summary"] = truncate(item.analysis.data.get("summary"), 400)
            rows.append(row)
        return {
            "query": query,
            "points": [
                {
                    "cite": registry.register(articles[point["item_id"]], "kb"),
                    "item_id": point["item_id"],
                    "text": point["text"],
                    "facet": point["facet"],
                    "state": point["state_label"],
                    "where": _point_where(point),
                    "quote": point["quote"] or None,
                    # set when a newer first-hand article showed this statement to be 过时: that article, and why
                    **(
                        {
                            "stale": {
                                "cite": registry.register(articles[point["stale_by"]], "kb"),
                                "why": point["stale_why"],
                            }
                        }
                        if point.get("stale_by") and point["stale_by"] in articles
                        else {}
                    ),
                }
                for point in points
                if point["item_id"] in articles
            ],
            "results": rows,
        }

    def get_item(item_id: str = "", **_: Any) -> dict[str, Any]:
        item_id = _text({"item_id": item_id}, "item_id")
        item = session.get(Item, item_id)
        if item is None:
            raise ToolInputError("找不到该条目，请使用工具结果中给出的 item_id")
        row = _row(ctx, item, "kb", 2000)
        if item.analysis is not None:
            row["analysis"] = item.analysis.data
        content = session.get(ItemContent, item.id)
        if content is not None and content.text:
            row["content_excerpt"] = truncate(content.text, 3000)
            row["content_chars"] = len(content.text)
        return row

    def save_item(item_id: str = "", note: str = "", **_: Any) -> dict[str, Any]:
        item_id = _text({"item_id": item_id}, "item_id")
        item = session.get(Item, item_id)
        if item is None:
            raise ToolInputError("找不到该条目")
        item.starred = True
        if squash_ws(note):
            notes = list((item.extra or {}).get("agent_notes") or [])
            notes.append(truncate(squash_ws(note), 500))
            item.extra = {**(item.extra or {}), "agent_notes": notes}
        prefs = get_preferences(session)
        update_attention(session, [item], prefs["weights"], prefs["half_life_days"])
        record_feedback(session, item, "star")
        session.commit()
        ctx.saved.append(item.id)
        ctx.emit("save", f"收藏到知识库：{truncate(item.title, 60)}", {"item_id": item.id, "note": squash_ws(note)})
        return {"ok": True, "cite": registry.register(item, "kb"), "item_id": item.id}

    def log_insight(text: str = "", **_: Any) -> dict[str, Any]:
        text = _text({"text": text}, "text")
        ctx.insights.append(truncate(text, 2000))
        ctx.emit("insight", truncate(text, 200))
        return {"ok": True, "insights_so_far": len(ctx.insights)}

    handlers["scan_feeds"] = scan_feeds
    handlers["scan_official"] = scan_official
    handlers["read_page"] = read_page
    handlers["search_knowledge_base"] = search_knowledge_base
    handlers["get_item"] = get_item
    handlers["save_item"] = save_item
    handlers["log_insight"] = log_insight

    def param(description: str, type_: str = "string", **extra: Any) -> dict[str, Any]:
        return {"type": type_, "description": description, **extra}

    results = param("返回条数上限（1–15）", "integer")
    window = param("时间范围：day、week、month、year；不填则不限", enum=["day", "week", "month", "year"])
    specs: dict[str, tuple[str, dict[str, Any], list[str]]] = {
        "web_search": (
            "通用网页与新闻搜索。适合找官方发布页、媒体报道、技术博客，以及 Reddit、X、知乎等社区内容；"
            "可用 domains 把搜索限定在指定站点。",
            {
                "query": param("检索词，中英文均可"),
                "time_range": window,
                "domains": param(
                    "只在这些域名内搜索，如 [\"reddit.com\", \"zhihu.com\"]", "array", items={"type": "string"}
                ),
                "max_results": results,
                "topic": param("general 或 news", enum=["general", "news"]),
            },
            ["query"],
        ),
        "search_papers": (
            "检索 arXiv 与 Hugging Face 论文索引，按相关度返回。查询必须是英文。",
            {"query": param("英文检索词"), "time_range": window, "max_results": results},
            ["query"],
        ),
        "search_github": (
            "检索 GitHub 仓库并按 Star 排序。查询必须是英文。"
            "mode=new（默认）找时间范围内新建的项目，mode=top 找近期仍在活跃更新的高 Star 项目。",
            {
                "query": param("英文检索词"),
                "time_range": window,
                "max_results": results,
                "mode": param("new 或 top", enum=["new", "top"]),
            },
            ["query"],
        ),
        "search_models": (
            "检索 Hugging Face 上正在升温的模型，返回点赞与下载量。查询必须是英文。"
            "给出 time_range 时只返回该时间范围内新建的模型。",
            {"query": param("英文检索词"), "time_range": window, "max_results": results},
            ["query"],
        ),
        "search_hackernews": (
            "检索 Hacker News 讨论，返回分数与评论数，用于判断社区关注度。查询必须是英文。",
            {"query": param("英文检索词"), "time_range": window, "max_results": results},
            ["query"],
        ),
        "scan_feeds": (
            "巡检用户关注的官方博客与发布页（OpenAI、Google DeepMind 等），返回最新文章。"
            "keywords 为空时返回最新的全部文章。",
            {"keywords": param("用于筛选文章的英文关键词，可空"), "time_range": window, "max_results": results},
            [],
        ),
        "scan_official": (
            "找腾讯、美团、阿里、快手、字节等公司官方公众号和自己网站（美团技术团队、腾讯云开发者社区、"
            "阿里云开发者社区、火山引擎、百度智能云）上的文章，公众号逐篇核对过发布账号。"
            "keywords 是主题词（中英文均可），为空时只返回时间范围内的新文章。",
            {"keywords": param("主题词，中英文均可，可空"), "time_range": window, "max_results": results},
            [],
        ),
        "read_page": (
            "阅读一个网页的全文：普通网页、arXiv 论文（摘要 + 正文）、GitHub 仓库（说明 + README）、"
            "Hugging Face 模型卡。要通读时把 max_chars 设为 12000，长文用 offset 接着读。",
            {
                "url": param("要阅读的网址"),
                "offset": param("从第几个字符开始读，默认 0", "integer"),
                "max_chars": param("本次最多返回的字符数（1000–12000）", "integer"),
            },
            ["url"],
        ),
        "search_knowledge_base": (
            "在知识库中检索。先给出知识树上的知识点：从论文、仓库和一手文章里整理出的结论，附它在树里的位置和出处编号；"
            "再给出已收录的相关条目，包含此前扫描和研究保存的资料。",
            {"query": param("检索词，中英文均可"), "max_results": results},
            ["query"],
        ),
        "get_item": (
            "查看一个已收录条目的分析结果和已获取的正文。",
            {"item_id": param("工具结果中给出的 item_id")},
            ["item_id"],
        ),
        "save_item": (
            "把条目标记为重要并收藏，可附一句理由。",
            {"item_id": param("item_id"), "note": param("为什么重要")},
            ["item_id"],
        ),
        "log_insight": (
            "记录一条已经确认的发现（带来源编号），供最后撰写结果时回看。",
            {"text": param("发现的内容")},
            ["text"],
        ),
        "propose_extension": (
            "提出一个值得另外研究的延伸方向。只是建议，不会自动执行。",
            {"title": param("延伸方向"), "reason": param("为什么值得研究")},
            ["title"],
        ),
        "propose_question": (
            "提出一个值得长期跟踪的技术问题。只是建议，不会自动执行。",
            {"question": param("技术问题"), "reason": param("为什么值得跟踪")},
            ["question"],
        ),
        "propose_topic": (
            "建议新增一个技术分类（现有分类都覆盖不了时使用）。只是建议，不会自动执行。",
            {"name": param("分类名称"), "reason": param("为什么需要这个分类")},
            ["name"],
        ),
    }
    # A search tool without a usable source is left out, so the model does not spend calls on it.
    enabled = get_preferences(session).get("enabled_providers") or None
    usable = {name: bool(ctx.services.search.usable(kind, enabled)) for name, kind in SEARCH_KINDS.items()}
    wanted = [name for name in (names or specs) if name in specs and usable.get(name, True)]
    return [
        ToolSpec(name, description, {"type": "object", "properties": properties, "required": required}, handlers[name])
        for name, (description, properties, required) in ((n, specs[n]) for n in wanted)
    ]

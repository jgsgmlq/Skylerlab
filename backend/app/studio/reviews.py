"""A review of a period. The records of the last N days are read into numbers and into titled entries, and the
model writes one article of four sections from them: what changed in the field, what the researcher did, what
the knowledge tree grew and where it is still empty, and three things worth doing next. Every judgement cites
an entry by its number; a number that was never handed out is dropped, the rest become links in the page, so
nothing in the article points at nothing. One model call, with the model's reasoning switched off (its tokens
are charged as output)."""

from __future__ import annotations

import logging
import re
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.base.events import Emitter, log_activity
from app.base.utils import iso, squash_ws, truncate, utcnow
from app.knowledge import nodes
from app.models import (
    Conversation,
    Deck,
    Item,
    KbCase,
    KbDoc,
    KbNode,
    KbPoint,
    Lead,
    ModelCall,
    ResearchTopic,
    Run,
    RunEvent,
    Trail,
)
from app.studio.prompts import REVIEW_SYSTEM

logger = logging.getLogger(__name__)

RANGES = (7, 30, 90)
MAX_TOKENS = 4000  # the article is 1200–1800 字; the rest is room, with no reasoning to spend it
REVIEW_CHARS = 8000  # what is kept of what the model wrote
ISSUES, ITEMS, CARDS, EMPTIES, STALE, OBJECTS = 30, 12, 12, 8, 6, 10

RUN_KINDS = (("research", "报告"), ("synthesis", "研究现状"), ("slide", "一页演示"), ("import", "导入成稿"))
TOPIC_STATUS = {"tracking": "在跟着", "archived": "已归档"}
KIND_LABEL = {
    "期": "期 · 简报",
    "资料": "资料",
    "卡": "卡",
    "报告": "报告",
    "成稿": "成稿",
    "演示": "演示",
    "课题": "课题",
}


def _day(value: datetime | None) -> str:
    return f"{value.month} 月 {value.day} 日" if value else ""


class _Registry:
    """The entries the article may cite, numbered as they are handed to the model."""

    def __init__(self) -> None:
        self.rows: list[dict[str, Any]] = []

    def add(self, kind: str, title: str | None, href: str | None, when: str, note: str = "") -> None:
        title = truncate(squash_ws(title or ""), 80, "")
        if not title or len(self.rows) >= 200:
            return
        self.rows.append(
            {
                "n": len(self.rows) + 1,
                "kind": kind,
                "title": title,
                "href": href or "",
                "when": when,
                "note": truncate(squash_ws(note), 200, ""),
            }
        )

    def get(self, number: int) -> dict[str, Any] | None:
        return self.rows[number - 1] if 1 <= number <= len(self.rows) else None


def collect(session: Session, *, days: int, now: datetime | None = None) -> dict[str, Any]:
    """What a review of the last ``days`` days is written from: the numbers (``lines`` of label and sentence),
    the entries it may cite (``entries``) and the facts that have no number (``notes``)."""
    if days not in RANGES:
        raise ValueError("回顾只按近 7、30 或 90 天写")
    now = now or utcnow()
    since = now - timedelta(days=days)
    registry = _Registry()
    notes: list[str] = []

    def count(model: Any, *where: Any) -> int:
        return session.execute(select(func.count()).select_from(model).where(*where)).scalar_one()

    # 期与简报
    issues = list(
        session.execute(
            select(Run)
            .where(Run.type == "radar", Run.status == "completed", Run.finished_at >= since)
            .order_by(Run.finished_at.desc())
            .limit(ISSUES + 1)
        ).scalars()
    )
    written = 0
    for run in issues[:ISSUES]:
        brief = (run.result or {}).get("brief") or {}
        article = brief.get("article") or {}
        lines = brief.get("lines") or []
        # an issue with neither an article nor a line has nothing to cite: it is counted, not listed
        if not article.get("title") and not lines:
            continue
        title = article.get("title") or lines[0].get("text") or run.question
        note = article.get("lead") or "；".join(str(x.get("text") or "") for x in lines[:3])
        written += bool(article.get("title"))
        scope = "Agent" if run.scope == "agent" else "行业"
        registry.add("期", title, f"#/exp/issue/{run.id}", _day(run.finished_at), f"{scope}。{note}")
    facts = {
        "issues": len(issues),
        "scanned": count(Run, Run.type == "radar", Run.finished_at >= since),
        "written": written,
    }

    # 资料库
    total_items = count(Item)
    items_in = count(Item, Item.fetched_at >= since)
    first_hand = count(Item, Item.fetched_at >= since, Item.first_hand.is_(True))
    publishers = session.execute(
        select(Item.publisher, func.count())
        .where(Item.fetched_at >= since)
        .group_by(Item.publisher)
        .order_by(func.count().desc())
        .limit(5)
    ).all()
    opened_in = count(Item, Item.opened_at >= since)
    mine = list(
        session.execute(
            select(Item)
            .where(Item.fetched_at >= since, (Item.starred.is_(True)) | (Item.user_note != ""))
            .order_by(Item.attention_score.desc())
            .limit(ITEMS)
        ).scalars()
    )
    rest = list(
        session.execute(
            select(Item)
            .where(Item.fetched_at >= since, Item.starred.isnot(True), Item.user_note == "")
            .order_by(Item.attention_score.desc())
            .limit(ITEMS - len(mine))
        ).scalars()
    )
    for item in [*mine, *rest]:
        note = "；".join(
            part
            for part in (
                "★ 星标" if item.starred else "",
                f"笔记：{item.user_note}" if item.user_note else "",
                "一手" if item.first_hand else "",
                truncate(item.snippet, 100, "") if not item.user_note else "",
            )
            if part
        )
        registry.add("资料", item.title, f"#/lib/item/{item.id}", _day(item.published_at or item.fetched_at), note)
    facts.update(
        items=total_items,
        items_in=items_in,
        first_hand=first_hand,
        publishers="、".join(p for p, _n in publishers if p),
        starred=count(Item, Item.starred.is_(True)),
        opened_in=opened_in,
        notes=count(Item, Item.user_note != ""),
    )

    # 知识树
    cards = list(session.execute(select(KbNode).where(KbNode.kind == "card", KbNode.status == "active")).scalars())
    card_ids = [c.id for c in cards]
    points_by_card: dict[str, int] = {}
    for node_id, n in session.execute(
        select(KbPoint.node_id, func.count()).where(KbPoint.node_id.in_(card_ids)).group_by(KbPoint.node_id)
    ):
        points_by_card[node_id] = n
    empties = sorted((c for c in cards if not points_by_card.get(c.id)), key=lambda c: c.name)[:EMPTIES]
    new_cards = list(
        session.execute(
            select(KbNode).where(KbNode.kind == "card", KbNode.created_at >= since).order_by(KbNode.created_at.desc())
        ).scalars()
    )
    for node in new_cards[:CARDS]:
        first = (
            session.execute(
                select(KbPoint.text).where(KbPoint.node_id == node.id).order_by(KbPoint.created_at).limit(1)
            )
            .scalars()
            .first()
        )
        registry.add(
            "卡",
            node.name,
            f"#/lib/card/{node.id}",
            _day(node.created_at),
            f"{' › '.join([*nodes.node_path(session, node), node.name])}；{points_by_card.get(node.id, 0)} 条知识点"
            + (f"；第一条：{first}" if first else ""),
        )
    reader = list(
        session.execute(
            select(KbPoint)
            .where(KbPoint.origin == "reader", KbPoint.created_at >= since)
            .order_by(KbPoint.created_at.desc())
        ).scalars()
    )
    for point in reader[:CARDS]:
        node = session.get(KbNode, point.node_id) if point.node_id else None
        registry.add(
            "卡",
            node.name if node else "（没有卡）",
            f"#/lib/card/{node.id}" if node else None,
            _day(point.created_at),
            f"我沉淀的句子：{point.text}",
        )
    stale = list(
        session.execute(
            select(KbPoint).where(KbPoint.stale_by.isnot(None), KbPoint.stale_kept.isnot(True)).limit(500)
        ).scalars()
    )
    seen: set[str] = set()
    for point in stale:
        if not point.node_id or point.node_id in seen or len(seen) >= STALE:
            continue
        seen.add(point.node_id)
        node = session.get(KbNode, point.node_id)
        if node is not None:
            registry.add(
                "卡",
                node.name,
                f"#/lib/card/{node.id}",
                _day(point.created_at),
                f"依据已过时：{point.stale_why or point.text}",
            )
    for node in empties:
        registry.add("卡", node.name, f"#/lib/card/{node.id}", _day(node.created_at), "没有知识点")
    facts.update(
        cards=len(cards),
        points=sum(points_by_card.values()),
        cases=count(KbCase, KbCase.status == "active"),
        retired=count(KbNode, KbNode.kind == "card", KbNode.status != "active"),
        new_cards=len(new_cards),
        new_points=count(KbPoint, KbPoint.node_id.isnot(None), KbPoint.created_at >= since),
        empty=len(empties),
        stale=len(stale),
        reader=len(reader),
        reader_all=count(KbPoint, KbPoint.origin == "reader"),
    )

    # 线索、课题
    leads = list(
        session.execute(select(Lead).where(Lead.created_at >= since).order_by(Lead.created_at.desc())).scalars()
    )
    lead_open = sum(1 for x in leads if x.status == "new")
    for lead in leads[:8]:
        notes.append(f"线索：{truncate(lead.title, 60, '')}")
    topics = list(
        session.execute(
            select(ResearchTopic).where(ResearchTopic.updated_at >= since).order_by(ResearchTopic.updated_at.desc())
        ).scalars()
    )
    for topic in topics[:OBJECTS]:
        registry.add(
            "课题",
            truncate(topic.question, 80, ""),
            f"#/topics/{topic.id}",
            _day(topic.last_run_at or topic.updated_at),
            TOPIC_STATUS.get(topic.status, topic.status),
        )
    facts.update(leads=len(leads), lead_open=lead_open, topics=len(topics))

    # 研究与成果
    for kind, label in RUN_KINDS:
        runs = list(
            session.execute(
                select(Run)
                .where(Run.type == kind, Run.status == "completed", Run.finished_at >= since)
                .order_by(Run.finished_at.desc())
            ).scalars()
        )
        facts[kind] = len(runs)
        for run in runs[:OBJECTS]:
            deck_id = (run.params or {}).get("deck_id") or (run.result or {}).get("deck_id")
            href = (
                f"#/studio/report/{run.id}"
                if kind == "research"
                else f"#/topics/{run.topic_id}"
                if kind == "synthesis" and run.topic_id
                else f"#/studio/deck/{deck_id}"
                if kind == "slide" and deck_id
                else None
            )
            registry.add(
                label,
                run.question,
                href,
                _day(run.finished_at),
                f"{len(run.report_md or '')} 字" if run.report_md else "",
            )
    decks = list(
        session.execute(select(Deck).where(Deck.created_at >= since).order_by(Deck.created_at.desc())).scalars()
    )
    for deck in decks[:OBJECTS]:
        registry.add(
            "演示",
            deck.title,
            f"#/studio/deck/{deck.id}",
            _day(deck.created_at),
            f"{len(deck.slides or [])} 页；{deck.template_name}",
        )
    docs = list(
        session.execute(select(KbDoc).where(KbDoc.imported_at >= since).order_by(KbDoc.imported_at.desc())).scalars()
    )
    for doc in docs[:OBJECTS]:
        registry.add(
            "成稿",
            doc.title,
            f"#/studio/doc/{doc.id}",
            _day(doc.imported_at),
            f"{doc.chars} 字；{doc.edition}".strip("；"),
        )
    conversations = list(
        session.execute(
            select(Conversation).where(Conversation.created_at >= since).order_by(Conversation.created_at.desc())
        ).scalars()
    )
    for conv in conversations[:5]:
        notes.append(f"对话：{truncate(conv.title, 60, '')}")
    trails = list(session.execute(select(Trail).where(Trail.updated_at >= since)).scalars())
    facts.update(
        decks=len(decks),
        docs=len(docs),
        conversations=len(conversations),
        trails=len(trails),
        trails_saved=sum(1 for t in trails if t.saved),
    )

    # 花费
    spent = {
        kind: tokens
        for kind, tokens in session.execute(
            select(ModelCall.kind, func.sum(ModelCall.total_tokens))
            .where(ModelCall.created_at >= since)
            .group_by(ModelCall.kind)
        )
        if tokens
    }
    facts["spent"] = spent

    entry_list = registry.rows
    lines = [
        ("扫描与简报", f"扫了 {facts['scanned']} 次，完成 {facts['issues']} 次，写成文章 {facts['written']} 篇。"),
        ("资料库", f"这段时间进了 {items_in} 条（一手 {first_hand} 条），现在一共 {total_items} 条。"),
        (
            "知识树",
            f"{facts['cards']} 张卡、{facts['points']} 条知识点、{facts['cases']} 个案例；这段时间新长 "
            f"{facts['new_cards']} 张卡、{facts['new_points']} 条知识点；没有知识点的卡 {facts['empty']} 张，"
            f"依据已过时的知识点 {facts['stale']} 条，已归档 {facts['retired']} 张。",
        ),
        ("线索", f"提出 {facts['leads']} 条，其中 {facts['lead_open']} 条还没处理。"),
        (
            "研究与成果",
            f"报告 {facts['research']} 份，研究现状 {facts['synthesis']} 版，一页演示 {facts['slide']} 页，"
            f"导入成稿 {facts['docs']} 篇，演示 {facts['decks']} 个，对话 {facts['conversations']} 场。",
        ),
        (
            "我的",
            f"星标 {facts['starred']} 条，这段时间打开过 {opened_in} 条，笔记 {facts['notes']} 条；"
            f"沉淀的句子 {facts['reader']} 句；足迹 {facts['trails']} 条（保存了 {facts['trails_saved']} 条）。",
        ),
    ]
    if spent:
        total = sum(spent.values())
        detail = "、".join(f"{k} {v} token" for k, v in sorted(spent.items(), key=lambda kv: -kv[1])[:6])
        lines.append(("花费", f"模型调用一共 {total} token（{detail}）。"))
    if publishers:
        lines.append(("来源", f"进得最多的来源：{facts['publishers']}。"))
    return {
        "days": days,
        "since": iso(since),
        "until": iso(now),
        "lines": lines,
        "entries": entry_list,
        "facts": facts,
        "notes": notes,
    }


def user_prompt(material: dict[str, Any]) -> str:
    """What the model is given: the range, the numbers, the entries by number, the facts that have no number."""
    since = _day(datetime.fromisoformat(material["since"]))
    until = _day(datetime.fromisoformat(material["until"]))
    notes = [f"- {x}" for x in material["notes"]]
    sections = [
        [f"时间范围：近 {material['days']} 天，{since} 到 {until}。"],
        [
            "一、记录里的数字（这些数字可以直接用）",
            *[f"- {label}：{sentence}" for label, sentence in material["lines"]],
        ],
        [
            "二、可引用的记录（写 [n] 时用这个编号；后面是它的大意）",
            *(
                [
                    f"[{e['n']}] {KIND_LABEL.get(e['kind'], e['kind'])} · {e['when']} · {e['title']}"
                    + (f"：{e['note']}" if e["note"] else "")
                    for e in material["entries"]
                ]
                or ["（这段时间没有可引用的记录）"]
            ),
        ],
        ["三、没有编号、不能引用、可以知道的事", *(notes or ["（没有）"])],
    ]
    return "\n\n".join("\n".join(rows) for rows in sections)


_CITE = re.compile(r"\[(\d{1,3}(?:\s*[,，]\s*\d{1,3})*)\]")
_LINKED = re.compile(r"\[\d{1,3}\]\([^)]*\)")


def squash_blank(text: str) -> str:
    return re.sub(r"\n{3,}", "\n\n", text)


def finalise(text: str, material: dict[str, Any]) -> tuple[str, int, int]:
    """The article with every citation turned into a link to its entry, within bounds, and with the entries it
    cited listed under it. Returns ``(markdown, entries cited, numbers dropped)``."""
    registry = _Registry()
    registry.rows = material["entries"]
    cited: set[int] = set()
    dropped = 0

    def link(match: re.Match[str]) -> str:
        nonlocal dropped
        wanted = [int(x) for x in re.split(r"\s*[,，]\s*", match.group(1))]
        valid = [n for n in wanted if registry.get(n) is not None]
        dropped += len(wanted) - len(valid)
        if not valid:
            return ""
        cited.update(valid)
        return "".join(
            f"[{n}]({registry.get(n)['href']})" if registry.get(n)["href"] else f"[{n}]" for n in dict.fromkeys(valid)
        )

    md = squash_blank(_CITE.sub(link, text or "")).strip()
    if len(md) > REVIEW_CHARS:
        md = md[:REVIEW_CHARS].rsplit("\n\n", 1)[0].strip() + "…"
    if not md:
        raise ValueError("模型没有写出回顾")
    rows = ["", "## 引用", ""]
    rows += [
        f"- [{n}]({e['href']}) {e['title']} · {KIND_LABEL.get(e['kind'], e['kind'])} · {e['when']}"
        if e["href"]
        else f"- [{n}] {e['title']} · {KIND_LABEL.get(e['kind'], e['kind'])} · {e['when']}"
        for n in sorted(cited)
        for e in [registry.get(n)]
    ]
    return md + "\n".join(rows), len(cited), dropped


def demo_review(material: dict[str, Any]) -> str:
    """What demo mode writes: the numbers and the first entries, in the four sections, without a model."""
    entries = material["entries"]
    by = {kind: [e for e in entries if e["kind"] == kind] for kind in ("期", "卡", "资料")}
    issues, cards, mine = by["期"], by["卡"], by["资料"]
    lines = dict(material["lines"])
    issues, cards, mine = by["期"], by["卡"], by["资料"]
    parts = [
        "## 这段时间发生了什么",
        f"{lines.get('扫描与简报', '')}"
        + ("近期的几期是：" + "、".join(f"[{e['n']}]{e['title']}" for e in issues[:5]) + "。" if issues else ""),
        "## 你做了什么",
        lines.get("我的", "")
        + ("星标和读过最多的是：" + "、".join(f"[{e['n']}]{e['title']}" for e in mine[:4]) + "。" if mine else ""),
        lines.get("研究与成果", ""),
        "## 树上长出了什么，哪里还空",
        lines.get("知识树", "")
        + ("新长的卡：" + "、".join(f"[{e['n']}]{e['title']}" for e in cards[:4]) + "。" if cards else ""),
        "## 接下来值得做的三件事",
        *[f"{i}. （演示模式只列记录，不写建议）{e['title']} [{e['n']}]" for i, e in enumerate(issues[:3], 1)],
    ]
    return "\n\n".join(x for x in parts if x)


def write(services: Any, material: dict[str, Any], emit: Any = None) -> str:
    """The model's article, or in demo mode the record list in the article's shape."""
    if services.is_demo:
        return demo_review(material)
    if emit is not None:
        emit("status", "正在写…", {"entries": len(material["entries"])})
    text = services.llm.complete_text(
        REVIEW_SYSTEM, user_prompt(material), max_tokens=MAX_TOKENS, extra_body={"thinking": {"type": "disabled"}}
    )
    return text


def enqueue(services: Any, session: Session, *, days: int, trigger: str = "manual") -> Run:
    """Start writing a review of the last ``days`` days now. One at a time."""
    if days not in RANGES:
        raise ValueError("回顾只按近 7、30 或 90 天写")
    open_run = (
        session.execute(select(Run).where(Run.type == "review", Run.status.in_(("queued", "running"))).limit(1))
        .scalars()
        .first()
    )
    if open_run is not None:
        raise ValueError("已经有一份回顾在写了，等它写完")
    run = Run(
        type="review",
        scope="",
        question=f"近 {days} 天的学习回顾",
        status="queued",
        params={"days": days, "trigger": trigger},
    )
    session.add(run)
    session.commit()
    log_activity(session, "review", f"写回顾：近 {days} 天", {"run_id": run.id, "days": days})
    session.commit()
    services.jobs.submit(run.id, lambda cancel: execute(services, run.id))
    return run


def execute(services: Any, run_id: str) -> None:
    session = services.db.session()
    try:
        run = session.get(Run, run_id)
        if run is None:
            return
        days = int((run.params or {}).get("days") or 30)
        run.status, run.started_at = "running", utcnow()
        session.commit()
        emit = Emitter(session, run_id)
        emit("status", f"读近 {days} 天的记录…", {"mode": "demo" if services.is_demo else "live"})
        material = collect(session, days=days)
        emit("status", f"读到 {len(material['entries'])} 条可引用的记录，开始写", {"entries": len(material['entries'])})
        with services.usage.scope("review", run_id):
            text = write(services, material, emit)
        md, cited, dropped = finalise(text, material)
        run = session.get(Run, run_id)
        services.usage.settle(run)
        run.status, run.error, run.finished_at = "completed", "", utcnow()
        run.report_md = md
        run.result = {
            "days": days,
            "cited": cited,
            "dropped": dropped,
            "entries": len(material["entries"]),
            "lines": len(material["lines"]),
            "mode": "demo" if services.is_demo else "live",
            "since": material["since"],
            "until": material["until"],
        }
        last = session.execute(
            select(func.coalesce(func.max(RunEvent.seq), 0)).where(RunEvent.run_id == run_id)
        ).scalar_one()
        session.add(RunEvent(run_id=run_id, seq=last + 1, kind="done", message=f"回顾写好了：{preview(md)}"))
        session.commit()
    except Exception as exc:  # the run says what went wrong; the page shows it
        logger.exception("review %s failed", run_id)
        run = session.get(Run, run_id)
        if run is not None:
            services.usage.settle(run)
            run.status, run.error, run.finished_at = "failed", str(exc)[:500], utcnow()
            last = session.execute(
                select(func.coalesce(func.max(RunEvent.seq), 0)).where(RunEvent.run_id == run_id)
            ).scalar_one()
            session.add(RunEvent(run_id=run_id, seq=last + 1, kind="error", message=f"没写成：{str(exc)[:200]}"))
            session.commit()
    finally:
        session.close()


def preview(md: str) -> str:
    """The first sentence of the article, without its heading or its citation links."""
    for line in (md or "").splitlines():
        line = line.strip()
        if line and not line.startswith("#"):
            return truncate(_CITE.sub("", _LINKED.sub("", line)), 80, "")
    return ""


def review_dict(run: Run) -> dict[str, Any]:
    result = run.result or {}
    secs = None
    if run.started_at and run.finished_at:
        secs = int((run.finished_at - run.started_at).total_seconds())
    return {
        "id": run.id,
        "days": int((run.params or {}).get("days") or 0),
        "md": run.report_md or "",
        "preview": preview(run.report_md),
        "cited": result.get("cited") or 0,
        "dropped": result.get("dropped") or 0,
        "entries": result.get("entries") or 0,
        "chars": len(run.report_md or ""),
        "mode": result.get("mode") or "",
        "since": result.get("since"),
        "until": result.get("until"),
        "created_at": iso(run.created_at),
        "started_at": iso(run.started_at),
        "finished_at": iso(run.finished_at),
        "total_tokens": run.total_tokens,
        "secs": secs,
    }


def _finished(session: Session) -> list[Run]:
    return list(
        session.execute(
            select(Run).where(Run.type == "review", Run.status == "completed").order_by(Run.finished_at.desc())
        ).scalars()
    )


def latest(session: Session, days: int) -> Run | None:
    """The newest finished review of ``days`` days."""
    return next((r for r in _finished(session) if int((r.params or {}).get("days") or 0) == days), None)


def listing(session: Session, limit: int = 20) -> list[dict[str, Any]]:
    rows = _finished(session)[: max(1, min(limit, 50))]
    return [review_dict(r) for r in rows]


def retry_review(services: Any, session: Session, old: Run) -> Run:
    """Write the review again for the days of the failed one (``base.jobs.retry``)."""
    return enqueue(services, session, days=int((old.params or {}).get("days") or 30), trigger="retry")

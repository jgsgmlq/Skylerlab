"""Conversations with no one article to read along with: over the whole library, one card, a topic (课题 with
its 研究现状), a report or a finished document (成稿).

Over the library the material handed to the model is found from the question: the statements on the tree that
match it, then the items that match, every statement with the number of the article it comes from. Over a card,
topic, report or document, that is the material, cut to ``CONTEXT_CHARS``. From there the model reads on through
the same tools the tutor has (检索知识库, 读取条目, 阅读链接, 网页搜索).
"""

from __future__ import annotations

import logging
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.base.agent import AgentRunner, SourceRegistry, ToolContext, build_tools, validate_citations
from app.base.llm import LLMError
from app.base.utils import iso, squash_ws, truncate, utcnow
from app.collect.library import quick_search
from app.knowledge import nodes, tree
from app.models import Conversation, ConversationMessage, Item, KbDoc, KbNode, KbPoint, Run
from app.prompts import LIBRARY_CHAT_SYSTEM
from app.services import docs
from app.services import research_topics as topics
from app.services.synthesis import NATURE_LABEL, READER_LABEL, STATE_LABEL

logger = logging.getLogger(__name__)

CONTEXTS = (None, "card", "topic", "report", "doc")  # the library, a card, a 课题, a report, a 成稿
CONTEXT_CHARS = 7000  # how much of a topic, report or document is handed over at the start
KNOW_CLAIMS = 14  # a topic's statements, with what each rests on
KNOW_POINTS = 8  # what the question is answered from first: statements on the tree, then items
KNOW_ITEMS = 6
KNOW_CARD = 12  # the statements of the card under discussion, starred and cross-validated first
HISTORY = 12


def _check_context(context_type: str | None, context_id: str | None) -> tuple[str | None, str | None]:
    if context_type not in CONTEXTS:
        raise ValueError("不认识的对话上下文")
    if context_type is None:
        return None, None
    if not context_id:
        raise ValueError("对话上下文缺少编号")
    return context_type, context_id


def latest(session: Session, context_type: str | None, context_id: str | None) -> Conversation | None:
    """The newest conversation with this context, so opening the column again continues where it left off."""
    context_type, context_id = _check_context(context_type, context_id)
    where = (
        [Conversation.context_type.is_(None)]
        if context_type is None
        else [
            Conversation.context_type == context_type,
            Conversation.context_id == context_id,
        ]
    )
    stmt = select(Conversation).where(*where)
    return session.execute(stmt.order_by(Conversation.updated_at.desc())).scalars().first()


def create(session: Session, context_type: str | None = None, context_id: str | None = None) -> Conversation:
    context_type, context_id = _check_context(context_type, context_id)
    context_ref(session, context_type, context_id)  # LookupError when there is no such thing
    created = Conversation(context_type=context_type, context_id=context_id)
    session.add(created)
    session.commit()
    return created


def get(session: Session, conversation_id: str) -> Conversation:
    conversation = session.get(Conversation, conversation_id)
    if conversation is None:
        raise LookupError("对话不存在")
    return conversation


def list_messages(session: Session, conversation_id: str) -> list[ConversationMessage]:
    return list(
        session.execute(
            select(ConversationMessage)
            .where(ConversationMessage.session_id == conversation_id)
            .order_by(ConversationMessage.created_at)
        ).scalars()
    )


def is_card(session: Session, node_id: str | None) -> bool:
    node = session.get(KbNode, node_id) if node_id else None
    return node is not None and nodes.is_card(node) and node.status == "active"


def context_ref(session: Session, context_type: str | None, context_id: str | None) -> str:
    """What a context is called on the page (a card's name, a topic's question, a report's question, a document's
    title), so the column's chip and 「我的」 can name it; LookupError when it is not there."""
    if context_type is None:
        return ""
    if context_type == "card":
        node = session.get(KbNode, context_id or "")
        if node is None or not nodes.is_card(node):
            raise LookupError("卡片不存在")
        return node.name
    if context_type == "topic":
        return topics.load_topic(session, context_id).question
    if context_type == "report":
        run = session.get(Run, context_id)
        if run is None:
            raise LookupError("报告不存在")
        return run.question
    doc = session.get(KbDoc, context_id)
    if doc is None:
        raise LookupError("成稿不存在")
    return doc.title


def listing(session: Session, *, limit: int = 50) -> list[dict[str, Any]]:
    """Conversations that were talked in, newest first, for 「我的」."""
    counts = dict(
        session.execute(
            select(ConversationMessage.session_id, func.count()).group_by(ConversationMessage.session_id)
        ).all()
    )
    talks = [sid for sid, n in counts.items() if n]
    if not talks:
        return []
    rows = session.execute(
        select(Conversation).where(Conversation.id.in_(talks)).order_by(Conversation.updated_at.desc()).limit(limit)
    ).scalars()
    return [
        {
            "id": talk.id,
            "context_type": talk.context_type,
            "context_id": talk.context_id,
            "context_label": context_ref(session, talk.context_type, talk.context_id),
            "title": talk.title,
            "updated_at": iso(talk.updated_at),
            "n": counts.get(talk.id, 0),
        }
        for talk in rows
    ]


def _citations(numbers: list[int], registry: SourceRegistry) -> list[dict[str, Any]]:
    refs = (registry.get(number) for number in numbers)
    return [ref.to_dict() for ref in refs if ref is not None]


def _analysis_block(item: Item) -> str:
    if item.analysis is None or not item.analysis.data.get("summary"):
        return ""
    return truncate(f"摘要：{item.analysis.data.get('summary')}", 200)


def _where(point: dict[str, Any]) -> str:
    if point["kind"] == "card":
        card = point["card"]
        return " › ".join([*card["path"], card["name"]])
    case = point["case"]
    return f"实践案例：{case['name']}（{case['team']}）"


def _library_block(session: Session, registry: SourceRegistry, question: str) -> tuple[str, list[Item]]:
    """What the library holds on the question: statements from the tree, then items, each with a number."""
    points = tree.search_points(session, question, KNOW_POINTS)
    ids = [point["item_id"] for point in points if point.get("item_id")]
    ids += [point["stale_by"] for point in points if point.get("stale_by")]
    articles = {item.id: item for item in session.execute(select(Item).where(Item.id.in_(ids))).scalars()}
    hits = quick_search(session, question, KNOW_ITEMS)
    sections = []
    if points:
        lines = ["知识树里和问题相关的知识点（[编号] 是它出自的那篇资料）："]
        for point in points:
            article = articles.get(point.get("item_id"))
            cite = f"[{registry.register(article, 'kb')}] " if article is not None else ""
            state = "，已交叉验证" if point["state"] == "cross" else ""
            if point.get("stale_by"):
                newer = articles.get(point["stale_by"])
                state += "，已过时" + (f"（见 [{registry.register(newer, 'kb')}]）" if newer is not None else "")
            lines.append(f"- {cite}{point['text']}（{point['facet']}{state}；{_where(point)}）")
        sections.append("\n".join(lines))
    if hits:
        lines = ["资料库里和问题相关的条目："]
        for item in hits:
            kind = item.source_name or item.url or "未知来源"
            lines.append(f"[{registry.register(item, 'snippet')}] {item.title} — {kind}{_analysis_block(item)}")
        sections.append("\n".join(lines))
    return "\n\n".join(sections), hits


def _card_block(session: Session, registry: SourceRegistry, card_id: str) -> str:
    """What one card holds: where it stands, and its statements, each with the article it comes from."""
    node = session.get(KbNode, card_id)
    if node is None or not nodes.is_card(node):
        raise LookupError("卡片不存在")
    count = session.execute(select(func.count()).select_from(KbPoint).where(KbPoint.node_id == card_id)).scalar() or 0
    lines = [f"当前讨论的卡片：{' › '.join([*nodes.node_path(session, node), node.name])}（共 {count} 条知识点）"]
    for point, source in tree.card_statements(session, card_id, limit=KNOW_CARD):
        if source is None:
            continue
        state = "，已交叉验证" if point.state == "cross" else ""
        lines.append(
            f"- [{registry.register(source, 'kb')}] {point.text}（{nodes.facet_label(point.facet, node)}{state}）"
        )
    return "\n".join(lines)


def _topic_block(session: Session, registry: SourceRegistry, topic_id: str) -> str:
    """A 课题: what it asks and why, its 研究现状 (the statements of the newest version with what each rests
    on, every evidence article numbered), its linked cards, and the last things the reader thought."""
    topic = topics.load_topic(session, topic_id)
    lines = [f"当前讨论的课题：{topic.question}"]
    if topic.why:
        lines.append(f"为什么追它：{truncate(topic.why, 400)}")
    version = topics.current_version(session, topic_id)
    if version is not None:
        claims = topics.claim_dicts(session, topics.claims_of(session, version.id))[:KNOW_CLAIMS]
        lead = f"研究现状（第 {version.number} 版，{iso(version.created_at)[:10]}）"
        lines.append(f"{lead}：{truncate(version.summary, 600)}" if version.summary else lead)
        for claim in claims:
            if claim["disposition"] == "retired":
                continue
            cites = []
            for row in claim["evidence"][:4]:
                article = session.get(Item, row["item_id"]) if row.get("item_id") else None
                if article is not None:
                    number = registry.register(article, "kb")
                    if number not in cites:
                        cites.append(number)
            nature = NATURE_LABEL.get(claim["nature"], claim["nature"])
            state = STATE_LABEL.get(claim["evidence_state"], claim["evidence_state"])
            said = f"，{READER_LABEL[claim['reader_state']]}" if claim.get("reader_state") in READER_LABEL else ""
            lines.append(f"- {claim['text']}（{nature}，{state}{said}）{''.join(f' [{n}]' for n in cites)}")
        if version.disputes:
            lines.append("有争议：" + truncate("；".join(str(d) for d in version.disputes[:4]), 400))
        if version.open:
            lines.append("还没解开：" + truncate("；".join(str(o) for o in version.open[:4]), 400))
    else:
        lines.append("研究现状：还没有写过。")
    cards = topics.linked_cards(session, topic_id)
    if cards:
        lines.append(
            "关联的卡片："
            + "；".join(" › ".join([*nodes.node_path(session, node), node.name]) for node, _ in cards[:8])
        )
    thoughts = topics.notes(session, topic_id)[-3:]
    if thoughts:
        lines.append("你的思考：" + "；".join(truncate(t.text, 120) for t in thoughts))
    return truncate("\n".join(lines), CONTEXT_CHARS)


def _report_block(session: Session, report_id: str) -> str:
    """A report: the question it asked and its text, cut to length."""
    run = session.get(Run, report_id)
    if run is None or not run.report_md:
        raise LookupError("报告不存在")
    depth = {"quick": "快速研究", "standard": "标准研究", "deep": "深研究"}.get(run.depth, run.depth)
    head = f"当前讨论的报告，问的是：{run.question}（{depth}，{iso(run.finished_at or run.created_at)[:10]}）"
    return truncate(f"{head}\n\n{run.report_md}", CONTEXT_CHARS)


def _doc_block(session: Session, doc_id: str) -> str:
    """A 成稿: its title, its outline, then the sections' text in order, cut to length."""
    doc = session.get(KbDoc, doc_id)
    if doc is None:
        raise LookupError("成稿不存在")
    data = docs.text(session, doc)
    sections = [s for s in data["sections"] if not s.get("skipped") and s.get("text")]
    head = [f"当前讨论的成稿：《{doc.title}》{('（' + doc.edition + '）') if doc.edition else ''}"]
    if sections:
        head.append("目录：" + "；".join(f"{s['number']} {s['title']}" for s in sections if s["title"])[:1200])
    body = "\n\n".join(f"## {s['number']} {s['title']}\n{s['text']}" if s["title"] else s["text"] for s in sections)
    return truncate("\n".join(head) + "\n\n" + body, CONTEXT_CHARS)


def chat(
    services: Any, session: Session, conversation: Conversation, question: str, *, emit: Any = None
) -> ConversationMessage:
    question = squash_ws(question)
    if not question:
        raise ValueError("问题不能为空")
    registry = SourceRegistry()
    hits: list[Item] = []
    cid = conversation.context_id or ""
    if conversation.context_type == "card":
        block = _card_block(session, registry, cid)
    elif conversation.context_type == "topic":
        block = _topic_block(session, registry, cid)
    elif conversation.context_type == "report":
        block = _report_block(session, cid)
    elif conversation.context_type == "doc":
        block = _doc_block(session, cid)
    else:
        block, hits = _library_block(session, registry, question)

    session.add(ConversationMessage(session_id=conversation.id, role="user", content=question))
    if not conversation.title:
        conversation.title = truncate(question, 120)  # now, so a question that got no answer still names the talk
    session.commit()

    if services.is_demo:
        reply = services.demo.tutor_reply(question, hits)
        valid, unknown, mode = [registry.register(item, "snippet") for item in hits], [], "demo"
    else:
        history = [
            {"role": message.role, "content": message.content}
            for message in list_messages(session, conversation.id)[-HISTORY:-1]
        ]
        user = f"{block or '（知识树和资料库里没有直接匹配的内容）'}\n\n用户的问题：{question}"
        ctx = ToolContext(
            services=services, session=session, run_id="", emit=emit or (lambda *a, **k: None), registry=registry
        )
        tools = build_tools(ctx, ["search_knowledge_base", "get_item", "read_page", "web_search"])
        runner = AgentRunner(services.llm, emit=ctx.emit, max_steps=6, time_budget_s=420)
        with services.usage.scope("conversation"):
            outcome = runner.run(LIBRARY_CHAT_SYSTEM, user, tools, history=history)
        if not squash_ws(outcome.final):
            raise LLMError("模型没有返回回答")
        reply, valid, unknown = validate_citations(outcome.final, registry)
        mode = "live"

    source_numbers = list(dict.fromkeys(valid))
    if source_numbers:
        reply = (
            reply.rstrip()
            + "\n\n参考来源：\n"
            + "\n".join(
                f"- [{n}] {registry.get(n).title} — {registry.get(n).url}" for n in source_numbers if registry.get(n)
            )
        )
    answer = ConversationMessage(
        session_id=conversation.id,
        role="assistant",
        content=reply,
        citations=_citations(source_numbers, registry),
        meta={"mode": mode, "context_type": conversation.context_type, "unknown_citations": unknown},
    )
    session.add(answer)
    conversation.updated_at = utcnow()
    session.commit()
    return answer

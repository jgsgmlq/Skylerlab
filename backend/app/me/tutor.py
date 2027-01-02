"""Technical Tutor: a structured walkthrough of one document, and a grounded conversation about it.

Both are tied to what has actually been collected. The material handed to the model says whether
it is the full text or only a snippet, and the prompts forbid filling gaps from thin air.
"""

from __future__ import annotations

import logging
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.base.agent import AgentRunner, SourceRegistry, ToolContext, build_tools, validate_citations
from app.base.llm import LLMError
from app.base.utils import iso, squash_ws, truncate, utcnow
from app.collect.analysis import material_for
from app.collect.library import quick_search, related_items
from app.knowledge import nodes, tree
from app.me.prompts import TUTOR_CHAT_SYSTEM, TUTOR_EXPLAIN_SYSTEM
from app.models import Explainer, Item, ItemContent, KbNode, TutorMessage, TutorSession

logger = logging.getLogger(__name__)
_BASIS_LABEL = {"fulltext": "已获取全文", "snippet": "仅有搜索摘要"}


def _basis(item: Item, content: ItemContent | None) -> tuple[str, bool]:
    has_fulltext = content is not None and content.status in ("ok", "partial") and len(content.text) >= 800
    return ("fulltext" if has_fulltext else "snippet"), has_fulltext


def get_or_create_session(session: Session, item_id: str) -> TutorSession:
    item = session.get(Item, item_id)
    if item is None:
        raise LookupError("条目不存在")
    existing = (
        session.execute(
            select(TutorSession).where(TutorSession.item_id == item_id).order_by(TutorSession.updated_at.desc())
        )
        .scalars()
        .first()
    )
    if existing is not None:
        return existing
    created = TutorSession(item_id=item_id)
    session.add(created)
    session.commit()
    return created


def list_messages(session: Session, tutor_session_id: str) -> list[TutorMessage]:
    return list(
        session.execute(
            select(TutorMessage).where(TutorMessage.session_id == tutor_session_id).order_by(TutorMessage.created_at)
        ).scalars()
    )


def _citations(numbers: list[int], registry: SourceRegistry) -> list[dict[str, Any]]:
    refs = (registry.get(number) for number in numbers)
    return [ref.to_dict() for ref in refs if ref is not None]


def _source_lines(numbers: list[int], registry: SourceRegistry) -> str:
    rows = [
        f"[{number}] {registry.get(number).title} — {registry.get(number).url}"
        for number in numbers
        if registry.get(number)
    ]
    return "\n".join(rows)


def _analysis_block(item: Item) -> str:
    if item.analysis is None:
        return "知识库分析：暂无"
    data = item.analysis.data
    return truncate(
        f"知识库分析（{'演示模式生成' if item.analysis.analyzer == 'demo' else 'AI 生成'}）"
        f"：{data.get('summary') or ''}\n"
        f"关键观点：{'；'.join(data.get('key_points') or []) or '无'}",
        900,
    )


KNOW_CARDS = 3  # the item's cards the prompts show, and what each says beyond the item itself
KNOW_OWN = 3
KNOW_OTHERS = 4


def _knowledge_block(session: Session, registry: SourceRegistry, item: Item, number: int, *, others: int) -> str:
    """What the tree holds from this item and from its cards: the points the item gave each card, then what
    other sources say on the same card, every statement with the number of the article it comes from."""
    knowledge = tree.item_knowledge(session, item)
    if not knowledge["cards"] and knowledge["case"] is None:
        return ""
    lines = ["这篇资料在知识树里："]
    for card in knowledge["cards"][:KNOW_CARDS]:
        where = " › ".join([*card["path"], card["name"]])
        used = "" if card["points"] else "，本篇的实践案例用到"
        lines.append(
            f"卡片「{card['name']}」：{where}"
            f"（{card['card_kind_label'] or '卡片'}，共 {card['point_count']} 条知识点{used}）"
        )
        for point in card["points"][:KNOW_OWN]:
            lines.append(f"- 本篇给出的：[{number}] {point['text']}（{point['facet_label']}）")
        node = session.get(KbNode, card["id"])
        for point, source in tree.card_statements(session, card["id"], limit=others, without_item=item.id):
            state = "，已交叉验证" if point.state == "cross" else ""
            facet = nodes.facet_label(point.facet, node)
            lines.append(f"- 其他出处的：[{registry.register(source, 'kb')}] {point.text}（{facet}{state}）")
    case = knowledge["case"]
    if case is not None:
        lines.append(f"实践案例「{case['title']}」（{case['team']}）：本篇报告的实践，记成了 {case['points']} 条")
    return "\n".join(lines)


def explain(services: Any, session: Session, item_id: str, *, force: bool = False) -> Explainer:
    item = session.get(Item, item_id)
    if item is None:
        raise LookupError("条目不存在")
    if not force:
        existing = (
            session.execute(select(Explainer).where(Explainer.item_id == item_id).order_by(Explainer.created_at.desc()))
            .scalars()
            .first()
        )
        if existing is not None:
            return existing
    content = session.get(ItemContent, item.id)
    basis, has_fulltext = _basis(item, content)
    material_basis, text = material_for(item, content, 14000)
    related = related_items(session, item, 8)
    registry = SourceRegistry()
    number = registry.register(item, basis)

    if services.is_demo:
        markdown = services.demo.explainer(item, item.analysis.data if item.analysis else None, related, material_basis)
        valid, unknown = [number], []
        model = ""
    else:
        related_lines = [
            f"[{registry.register(other, 'kb')}] {other.title} — {reason}" for other, reason, _kind, _score in related
        ]
        tree = _knowledge_block(session, registry, item, number, others=3)
        user = (
            f"请讲解资料 [{number}]。\n\n标题：{item.title}\n来源：{item.source_name or '未知'}（{item.source_type}）"
            f"\n链接：{item.url}\n"
            f"发布时间：{iso(item.published_at) or '未知'}\n材料依据：{material_basis}\n{_analysis_block(item)}\n\n"
            f"材料正文：\n{text or '（没有可用内容）'}\n\n知识库中的相关条目：\n"
            + ("\n".join(related_lines) or "（暂无）")
            + (f"\n\n{tree}" if tree else "")
        )
        with services.usage.scope("explainer"):
            # thinking off: glm-5.4's reasoning counts as output and can spend the whole cap before any answer
            markdown = services.llm.complete_text(
                TUTOR_EXPLAIN_SYSTEM, user, extra_body={"thinking": {"type": "disabled"}}
            )
        markdown, valid, unknown = validate_citations(markdown, registry)
        model = str(services.llm.describe().get("model") or "")

    lines = ["", "", "参考来源："]
    lines += [f"- [{n}] {registry.get(n).title} — {registry.get(n).url}" for n in valid if registry.get(n)]
    explainer = Explainer(
        item_id=item.id,
        markdown=markdown.rstrip() + "\n" + "\n".join(lines),
        basis=basis,
        generated_by="demo" if services.is_demo else "llm",
        model=model,
        citations=_citations(valid, registry),
    )
    session.add(explainer)
    session.commit()
    return explainer


def chat(
    services: Any, session: Session, tutor_session: TutorSession, question: str, *, emit: Any = None
) -> TutorMessage:
    question = squash_ws(question)
    if not question:
        raise ValueError("问题不能为空")
    item = session.get(Item, tutor_session.item_id)
    if item is None:
        raise LookupError("条目不存在")
    content = session.get(ItemContent, item.id)
    basis, _ = _basis(item, content)
    registry = SourceRegistry()
    number = registry.register(item, basis)
    related = related_items(session, item, 6)
    related_block = "\n".join(
        f"[{registry.register(other, 'kb')}] {other.title} — {reason}" for other, reason, _kind, _score in related
    )

    session.add(TutorMessage(session_id=tutor_session.id, role="user", content=question))
    session.commit()

    if services.is_demo:
        reply = services.demo.tutor_reply(question, quick_search(session, question, 5))
        valid, unknown, mode = [number], [], "demo"
    else:
        history = [
            {"role": message.role, "content": message.content}
            for message in list_messages(session, tutor_session.id)[-12:-1]
        ]
        tree = _knowledge_block(session, registry, item, number, others=KNOW_OTHERS)
        user = (
            f"当前讨论的资料：\n[{number}] {item.title}\n来源：{item.source_name or '未知'}\n链接：{item.url}\n"
            f"已获取程度：{_BASIS_LABEL[basis]}\n{_analysis_block(item)}\n\n"
            f"知识库中的相关条目：\n{related_block or '（暂无）'}"
            + (f"\n\n{tree}" if tree else "")
            + f"\n\n用户的问题：{question}"
        )
        ctx = ToolContext(
            services=services, session=session, run_id="", emit=emit or (lambda *a, **k: None), registry=registry
        )
        tools = build_tools(ctx, ["search_knowledge_base", "get_item", "read_page", "web_search"])
        runner = AgentRunner(services.llm, emit=ctx.emit, max_steps=6, time_budget_s=420)
        with services.usage.scope("tutor"):
            outcome = runner.run(TUTOR_CHAT_SYSTEM, user, tools, history=history)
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
    answer = TutorMessage(
        session_id=tutor_session.id,
        role="assistant",
        content=reply,
        citations=_citations(source_numbers, registry),
        meta={"mode": mode, "unknown_citations": unknown},
    )
    session.add(answer)
    tutor_session.updated_at = utcnow()
    session.commit()
    return answer

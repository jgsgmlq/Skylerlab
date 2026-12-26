"""First-run data: a starting taxonomy, radar presets, tracked Agent questions and official feeds.
Everything here is a starting point the user and the AI edit over time."""

from __future__ import annotations

from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import AgentQuestion, Feed, Preference, RadarPreset, Topic
from app.search.base import SearchHit
from app.services.events import log_activity
from app.services.ingest import backfill_publishers
from app.services.kb import seed_tree
from app.services.preferences import affinity_map, default_preferences, get_preferences
from app.services.ranking import update_attention

# (name, English name, aliases, children)
TAXONOMY: list[tuple[str, str, list[str], list[tuple[str, str, list[str]]]]] = [
    (
        "AI 行业技术雷达",
        "AI Industry & Technology Radar",
        ["industry radar", "AI 行业", "行业动态"],
        [
            ("基础模型", "Foundation Models", ["LLM", "大模型", "语言模型", "模型发布"]),
            ("AI Coding", "AI Coding", ["coding capability", "泛 coding", "编程能力", "AI 编程", "coding tools"]),
            ("AI 产品与应用", "AI Products & Applications", ["AI product", "AI 产品", "AI 应用"]),
            ("AI 推理", "AI Reasoning", ["reasoning model", "推理能力", "chain-of-thought"]),
            ("多模态", "Multimodal AI", ["multimodal", "image generation", "video generation"]),
            ("AI 基础设施", "AI Infrastructure", ["training", "inference", "serving", "训练与推理"]),
            ("AI 硬件", "AI Hardware", ["chip", "GPU", "accelerator", "芯片"]),
            ("机器人与具身智能", "Robotics & Embodied AI", ["robotics", "embodied", "机器人"]),
            ("AI 安全与对齐", "AI Safety & Alignment", ["safety", "alignment", "安全"]),
        ],
    ),
    (
        "Agent 深度研究",
        "Agent Deep Research",
        ["agent research", "Agent 技术"],
        [
            (
                "Agent 架构",
                "Agent Architecture",
                ["ReAct", "Plan-and-Execute", "Reflection", "Handoff", "Swarm", "Multi-Agent", "多智能体"],
            ),
            ("Agent 框架", "Agent Frameworks", ["LangGraph", "AutoGen", "CrewAI", "OpenAI Agents SDK", "framework"]),
            (
                "记忆与上下文工程",
                "Memory & Context Engineering",
                ["agent memory", "context engineering", "long-term memory", "记忆"],
            ),
            (
                "Agentic RAG 与知识型 Agent",
                "Agentic RAG & Knowledge Agents",
                ["RAG", "retrieval-augmented", "deep research"],
            ),
            ("工具调用与 MCP", "Tool Use & MCP", ["tool use", "function calling", "MCP", "Model Context Protocol"]),
            ("Coding Agents", "Coding Agents", ["coding agent", "SWE-agent", "编程智能体"]),
            (
                "浏览器与 Computer Use Agents",
                "Browser & Computer Use Agents",
                ["browser agent", "computer use", "GUI agent"],
            ),
            (
                "个人与自主 Agent",
                "Personal & Autonomous Agents",
                ["personal agent", "autonomous agent", "long-horizon"],
            ),
            ("自进化 Agent", "Self-evolving Agents", ["self-evolving", "self-improving", "self-improvement"]),
            (
                "Agent 评测与可观测性",
                "Agent Evaluation & Observability",
                ["evaluation", "benchmark", "observability", "evals"],
            ),
            (
                "企业级 Agent 与安全",
                "Enterprise Agents & Security",
                ["enterprise agent", "agent security", "guardrail"],
            ),
            ("多模态与语音 Agent", "Multimodal & Voice Agents", ["voice agent", "speech agent", "multimodal agent"]),
        ],
    ),
]

# (scope, label, question, English queries per source kind)
# The queries only steer demo mode, where no model plans the search; each kind reads a query
# differently, so the vetted starting points are kept apart. See demo._KIND_DEFAULTS.
PRESETS: list[tuple[str, str, str, dict[str, list[str]]]] = [
    (
        "industry",
        "AI 行业热点",
        "最近一周有哪些值得关注的 AI 新闻？",
        {
            "papers": ["large language model"],
            "code": ["AI", "LLM"],
            "models": ["Qwen", "Llama", "DeepSeek"],
            "community": ["AI", "OpenAI", "LLM"],
        },
    ),
    (
        "industry",
        "热门大模型",
        "最近哪些大模型比较火？",
        {
            "papers": ["large language model"],
            "code": ["LLM", "AI"],
            "models": ["Qwen", "Llama", "DeepSeek", "Gemma"],
            "community": ["LLM", "OpenAI", "DeepSeek"],
        },
    ),
    (
        "industry",
        "泛 Coding 能力进展",
        "最近大模型的泛 Coding 能力有什么进展？",
        {
            "papers": ["code generation", "LLM coding"],
            "code": ["coding agent", "AI coding"],
            "models": ["coder", "code"],
            "community": ["coding agent", "code generation"],
        },
    ),
    (
        "industry",
        "AI Coding 产品",
        "最近有哪些值得关注的 AI Coding 产品？",
        {
            "papers": ["code generation"],
            "code": ["coding agent", "AI coding"],
            "models": ["coder"],
            "community": ["coding agent", "Claude Code", "Cursor"],
        },
    ),
    (
        "industry",
        "重要论文与开源项目",
        "最近有哪些重要的 AI 论文和开源项目？",
        {
            "papers": ["large language model", "LLM agent"],
            "code": ["AI", "AI agent"],
            "models": ["LLM"],
            "community": ["AI", "LLM"],
        },
    ),
    (
        "agent",
        "Agent 架构创新",
        "最近 AI Agent 有哪些架构创新？",
        {
            "papers": ["LLM agent", "multi-agent"],
            "code": ["AI agent", "agent framework"],
            "models": ["agent"],
            "community": ["AI agent", "LLM agent"],
        },
    ),
    (
        "agent",
        "Agent 论文与项目",
        "最近有哪些重要的 Agent 论文和开源项目？",
        {
            "papers": ["LLM agent", "agentic"],
            "code": ["AI agent", "LLM agent"],
            "models": ["agent"],
            "community": ["AI agent", "LLM agent"],
        },
    ),
    (
        "agent",
        "Agent 记忆与上下文",
        "Agent Memory 和 Context Engineering 有哪些新进展？",
        {
            "papers": ["agent memory", "context engineering"],
            "code": ["agent memory", "context engineering"],
            "models": ["agent"],
            "community": ["agent memory", "context engineering"],
        },
    ),
]

# (question, why it is worth tracking, topic name, English queries per source kind)
AGENT_QUESTIONS: list[tuple[str, str, str, dict[str, list[str]]]] = [
    (
        "Agent Memory 有哪些新方法？",
        "记忆决定 Agent 能否长期运行；分层记忆、经验复用、记忆压缩等路线会直接影响架构选型。",
        "记忆与上下文工程",
        {
            "papers": ["agent memory", "memory LLM agent"],
            "code": ["agent memory", "memory agent"],
            "models": ["agent"],
            "community": ["agent memory", "LLM memory"],
        },
    ),
    (
        "自进化 Agent 的技术路径有哪些？",
        "从固定工作流走向自我改进是 Agent 领域最重要的方向之一，路线之间的取舍尚无定论。",
        "自进化 Agent",
        {
            "papers": ["self-evolving agent", "self-improving agent"],
            "code": ["self-evolving agent", "self-improving agent"],
            "models": ["agent"],
            "community": ["self-evolving agent", "self-improving AI"],
        },
    ),
    (
        "Coding Agent 如何实现长期任务执行？",
        "长程任务中的规划、状态保持与错误恢复，是 Coding Agent 从演示走向生产的关键。",
        "Coding Agents",
        {
            "papers": ["long-horizon coding agent", "SWE-agent"],
            "code": ["coding agent", "SWE-agent"],
            "models": ["coder"],
            "community": ["coding agent", "SWE-agent"],
        },
    ),
    (
        "多 Agent 协作有什么实际收益？",
        "多 Agent 的收益在真实任务上是否成立仍有争议，值得持续对照单 Agent 基线跟踪。",
        "Agent 架构",
        {
            "papers": ["multi-agent collaboration", "multi-agent system LLM"],
            "code": ["multi-agent", "multi-agent framework"],
            "models": ["agent"],
            "community": ["multi-agent", "multi-agent LLM"],
        },
    ),
    (
        "Agent 如何进行有效评测？",
        "评测方法决定了哪些进步是真实的；基准的饱和与污染是需要持续关注的问题。",
        "Agent 评测与可观测性",
        {
            "papers": ["agent evaluation", "agent benchmark"],
            "code": ["agent evaluation", "LLM benchmark"],
            "models": ["agent"],
            "community": ["agent evaluation", "LLM eval"],
        },
    ),
    (
        "Hermes 这类自主 Agent 与企业级受控 Agent 的架构有什么区别？",
        "自主性与可控性的取舍是两类 Agent 架构差异的根源，对选型有直接参考价值。",
        "个人与自主 Agent",
        {
            "papers": ["autonomous agent architecture", "personal agent"],
            "code": ["autonomous agent", "personal agent"],
            "models": ["agent"],
            "community": ["autonomous agent", "personal AI agent"],
        },
    ),
    (
        "Context Engineering 正在发生什么变化？",
        "上下文管理已从提示技巧演变为系统设计问题，变化很快。",
        "记忆与上下文工程",
        {
            "papers": ["context engineering", "context window management"],
            "code": ["context engineering", "context window"],
            "models": ["agent"],
            "community": ["context engineering", "context window"],
        },
    ),
]

# Official and practitioner feeds verified reachable from this network: (url, name)
# Only append. Startup offers the entries past the number recorded in the preferences, once.
FEEDS: list[tuple[str, str]] = [
    ("https://openai.com/news/rss.xml", "OpenAI News"),
    ("https://deepmind.google/blog/rss.xml", "Google DeepMind Blog"),
    ("https://research.google/blog/rss/", "Google Research Blog"),
    ("https://huggingface.co/blog/feed.xml", "Hugging Face Blog"),
    ("https://blogs.nvidia.com/feed/", "NVIDIA Blog"),
    ("https://simonwillison.net/atom/everything/", "Simon Willison"),
    ("https://lilianweng.github.io/index.xml", "Lil' Log (Lilian Weng)"),
    ("https://latent.space/feed", "Latent Space"),
    ("https://www.qbitai.com/feed", "量子位"),
    ("https://engineering.fb.com/feed/", "Meta Engineering"),
    ("https://www.microsoft.com/en-us/research/feed/", "Microsoft Research"),
    ("https://blogs.bing.com/feed", "Microsoft — Bing Blog"),
    ("https://machinelearning.apple.com/rss.xml", "Apple Machine Learning Research"),
    ("https://tech.meituan.com/rss.xml", "美团技术团队"),
    ("https://aws.amazon.com/blogs/machine-learning/feed/", "AWS Machine Learning Blog"),
    ("https://github.blog/feed/", "The GitHub Blog"),
    ("https://devblogs.microsoft.com/foundry/feed/", "Microsoft Foundry Blog"),
    ("https://developers.googleblog.com/feeds/posts/default", "Google Developers Blog"),
    ("https://www.langchain.com/blog/rss.xml", "LangChain Blog"),
    ("https://sierra.ai/rss.xml", "Sierra Blog"),
    ("https://qwen.ai/research/rss", "通义 Qwen Research"),
]
# How many of the above a database started before publishers existed was offered.
FEEDS_AT_FIRST_RELEASE = 9
# Sources that arrived with the feeds after the first release.
LATER_SOURCES = ("wechat",)
# Where a feed above moved from. A seeded feed still on the old address is brought to the new one at startup.
MOVED_FEEDS = {
    "https://research.google/blog/rss.xml": "https://research.google/blog/rss/",
    "https://www.latent.space/feed": "https://latent.space/feed",
    "https://tech.meituan.com/feed/": "https://tech.meituan.com/rss.xml",
}

# Well-known Agent papers. Metadata is fetched from arXiv when they are loaded, never hard-coded.
DEMO_PAPERS = [
    "2210.03629",
    "2201.11903",
    "2303.11366",
    "2302.04761",
    "2305.10601",
    "2304.03442",
    "2308.08155",
    "2308.00352",
    "2310.08560",
    "2405.15793",
    "2308.03688",
    "2310.06770",
]


def seed(session: Session) -> bool:
    """Create first-run rows and bring untouched seed rows up to the shipped starting points.
    Returns ``True`` when anything was created."""
    created = False
    if session.execute(select(func.count()).select_from(Topic)).scalar_one() == 0:
        for root_order, (name, name_en, aliases, children) in enumerate(TAXONOMY):
            root = Topic(name=name, name_en=name_en, aliases=aliases, origin="seed", sort_order=root_order)
            session.add(root)
            session.flush()
            for child_order, (child, child_en, child_aliases) in enumerate(children):
                session.add(
                    Topic(
                        name=child,
                        name_en=child_en,
                        aliases=child_aliases,
                        parent_id=root.id,
                        origin="seed",
                        sort_order=child_order,
                    )
                )
        created = True
    presets = list(session.execute(select(RadarPreset).where(RadarPreset.origin == "seed")).scalars())
    if not presets and session.execute(select(func.count()).select_from(RadarPreset)).scalar_one() == 0:
        for order, (scope, label, question, hint) in enumerate(PRESETS):
            session.add(
                RadarPreset(
                    scope=scope, label=label, question=question, queries_hint=hint, origin="seed", sort_order=order
                )
            )
        created = True
    else:
        # Rows the user has not renamed keep following the shipped queries.
        shipped = {(scope, question): hint for scope, _, question, hint in PRESETS}
        for preset in presets:
            hint = shipped.get((preset.scope, preset.question))
            if hint is not None and preset.queries_hint != hint:
                preset.queries_hint = hint
    if session.execute(select(func.count()).select_from(AgentQuestion)).scalar_one() == 0:
        session.flush()
        by_name = {topic.name: topic.id for topic in session.execute(select(Topic)).scalars()}
        for question, rationale, topic_name, hint in AGENT_QUESTIONS:
            session.add(
                AgentQuestion(
                    question=question,
                    rationale=rationale,
                    topic_id=by_name.get(topic_name),
                    origin="seed",
                    queries_hint=hint,
                )
            )
        created = True
    else:
        shipped_questions = {question: hint for question, _, _, hint in AGENT_QUESTIONS}
        for tracked in session.execute(select(AgentQuestion).where(AgentQuestion.origin == "seed")).scalars():
            hint = shipped_questions.get(tracked.question)
            if hint is not None and tracked.queries_hint != hint:
                tracked.queries_hint = hint
    if session.execute(select(func.count()).select_from(Feed)).scalar_one() == 0:
        for url, name in FEEDS:
            session.add(Feed(url=url, name=name, enabled=True, origin="seed"))
        created = True
    else:
        # A seeded feed follows its moved address, unless the new one is already subscribed.
        for feed in session.execute(select(Feed).where(Feed.origin == "seed")).scalars():
            moved = MOVED_FEEDS.get(feed.url)
            if moved is None or session.execute(select(Feed.id).where(Feed.url == moved)).first() is not None:
                continue
            feed.url = moved
        # Feeds shipped after this database was started are offered once, so one the user removed stays removed.
        prefs = session.get(Preference, 1)
        offered = (prefs.data or {}).get("seeded_feeds") if prefs else None
        if offered is None:
            offered = FEEDS_AT_FIRST_RELEASE
        if offered < len(FEEDS):
            known = set(session.execute(select(Feed.url)).scalars())
            added = 0
            for url, name in FEEDS[offered:]:
                if url not in known:
                    session.add(Feed(url=url, name=name, enabled=True, origin="seed"))
                    added += 1
            if prefs is not None:
                data = dict(prefs.data or {})
                data["seeded_feeds"] = len(FEEDS)
                # A saved list of sources names every one, so a source shipped later stays off until it is added here.
                if data.get("enabled_providers"):
                    data["enabled_providers"] = [
                        *data["enabled_providers"],
                        *(name for name in LATER_SOURCES if name not in data["enabled_providers"]),
                    ]
                prefs.data = data
            if added:
                log_activity(session, "feeds", f"新增 {added} 个大厂官方博客源")
    if session.get(Preference, 1) is None:
        session.add(Preference(id=1, data={**default_preferences(), "seeded_feeds": len(FEEDS)}))
        created = True
    session.flush()
    if seed_tree(session):
        log_activity(session, "system", "知识树已写入两个关注点和起始分支")
    # Items collected before a publisher was known (or before publishers existed) get their tag now.
    prefs = get_preferences(session)
    tagged = backfill_publishers(session)
    if tagged:
        update_attention(session, tagged, prefs["weights"], prefs["half_life_days"], affinity_map(session))
    if created:
        log_activity(session, "system", "初始化完成：已写入起始分类、雷达预设、Agent 跟踪问题和官方博客源")
    return created


def load_demo_papers(services: Any, session: Session) -> dict[str, Any]:
    """Fetch the sample papers' real metadata from arXiv and store them, flagged as sample data."""
    from app.services.ingest import ingest_hits

    arxiv = services.search.providers.get("arxiv")
    if arxiv is None:
        raise RuntimeError("arXiv 数据源不可用")
    hits: list[SearchHit] = arxiv.lookup(DEMO_PAPERS)
    result = ingest_hits(session, hits, query="示例条目：经典 Agent 论文", is_demo=True)
    session.commit()
    log_activity(session, "demo", f"载入示例条目：{len(result.items)} 篇经典 Agent 论文", {"count": len(result.items)})
    return {"found": len(hits), "items": [item.id for item in result.items], "created": len(result.created)}


def demo_queries_for(session: Session, preset_id: str | None, question_id: str | None) -> Any:
    """Vetted demo queries of the preset or tracked question behind a scan, if there is one."""
    if preset_id:
        preset = session.get(RadarPreset, preset_id)
        if preset is not None:
            return preset.queries_hint
    if question_id:
        question = session.get(AgentQuestion, question_id)
        if question is not None:
            return question.queries_hint
    return None

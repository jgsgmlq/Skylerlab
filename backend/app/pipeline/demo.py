"""Demo mode: what the system does when no model is configured.

Nothing here pretends to be intelligence. Every output says it was produced without a model and
is built only from material that was really retrieved, so the whole chain (discover → store →
report → knowledge base) can be exercised and inspected before a key is added.
"""

from __future__ import annotations

import re
from collections import Counter
from typing import TYPE_CHECKING, Any

from app.base.utils import squash_ws, strip_html, truncate, utcnow
from app.services.analysis import normalize_entry

if TYPE_CHECKING:
    from app.models import Item

# Chinese keyword -> English search term, for sources that only understand English queries.
# An empty English value marks words that name the kind of thing wanted rather than its topic
# ("论文", "新闻"): they are removed so that they cannot turn into off-topic matches.
_ZH2EN: dict[str, str] = {
    "大模型": "LLM",
    "基础模型": "foundation model",
    "模型发布": "",
    "模型": "LLM",
    "智能体": "agent",
    "编码智能体": "coding agent",
    "编程智能体": "coding agent",
    "编程": "coding",
    "代码": "code",
    "软件工程": "software engineering",
    "泛 coding": "coding",
    "论文": "",
    "开源": "",
    "开源项目": "",
    "项目": "",
    "记忆": "memory",
    "上下文": "context engineering",
    "评测": "benchmark evaluation",
    "测评": "benchmark evaluation",
    "评估": "evaluation",
    "可观测": "observability",
    "多智能体": "multi-agent",
    "多模态": "multimodal",
    "工具调用": "tool use",
    "工具": "tool use",
    "推理": "reasoning",
    "安全": "safety",
    "架构": "architecture",
    "自进化": "self-evolving",
    "自演化": "self-evolving",
    "浏览器": "browser agent",
    "语音": "voice agent",
    "检索增强": "RAG",
    "知识库": "knowledge agent",
    "企业": "enterprise agent",
    "机器人": "robotics embodied",
    "具身": "embodied AI",
    "硬件": "AI hardware",
    "芯片": "AI chip",
    "基础设施": "AI infrastructure",
    "训练": "training",
    "视频生成": "video generation",
    "图像生成": "image generation",
    "产品": "",
    "应用": "",
    "创业": "startup",
    "新闻": "",
    "热点": "",
    "发布": "",
    "版本": "",
    "创业公司": "startup",
    "框架": "framework",
}
_IGNORE_ZH = (
    "最近",
    "一周",
    "本月",
    "今年",
    "最新",
    "重要",
    "值得",
    "关注",
    "有哪些",
    "什么",
    "发展",
    "进展",
    "趋势",
    "技术",
    "方向",
    "研究",
    "领域",
    "比较",
    "火",
    "的",
    "了",
    "吗",
    "呢",
    "是",
    "有",
    "和",
    "与",
    "及",
    "或",
    "在",
    "中",
    "哪些",
    "怎么",
    "如何",
    "关于",
    "请",
    "一下",
    "这个",
    "那个",
    "方面",
    "问题",
    "创新",
    "动态",
    "都",
)
_IGNORE_EN = {
    "recent",
    "latest",
    "new",
    "important",
    "what",
    "which",
    "worth",
    "attention",
    "ai",
    "the",
    "and",
    "of",
    "in",
    "about",
    "for",
    "on",
    "are",
    "is",
    "there",
    "any",
    "this",
    "that",
    "with",
    "how",
    "why",
    "a",
    "an",
    "to",
    "news",
    "announcement",
    "announcements",
    "release",
    "releases",
    "trending",
    "update",
    "updates",
    "progress",
    "advances",
    "advancements",
    "product",
    "products",
    "paper",
    "papers",
    "project",
    "projects",
}
_EN_WORD = re.compile(r"[a-z][a-z0-9+#.\-]{1,24}")

# Each source reads a query differently: arXiv wants a topic phrase, GitHub and Hacker News rank
# broad topic words by stars or points, the model hub matches model names. Free-text questions
# fall back to these when neither a preset nor a tracked question supplies vetted hints.
_KIND_DEFAULTS: dict[str, dict[str, str]] = {
    "papers": {"industry": "large language model", "agent": "LLM agent"},
    "code": {"industry": "AI", "agent": "AI agent"},
    "models": {"industry": "LLM", "agent": "agent"},
    "community": {"industry": "AI", "agent": "AI agent"},
}

# (topic name, pattern). Order matters: specific topics come before broad ones.
_TOPIC_RULES: list[tuple[str, re.Pattern[str]]] = [
    (
        "记忆与上下文工程",
        re.compile(
            r"agent memory|long[- ]term memory|context engineering|context window|memory (bank|system|architect)"
        ),
    ),
    ("工具调用与 MCP", re.compile(r"\bmcp\b|model context protocol|tool[- ]use|function calling|tool calling")),
    (
        "Coding Agents",
        re.compile(
            r"coding agent|swe[- ]agent|claude code|\bcodex\b|cursor|autonomous coding|software engineering agent|devin"
        ),
    ),
    (
        "Agent 评测与可观测性",
        re.compile(r"\bevals?\b|observability|tracing|(?:agent|llm|model)[ -]?(?:evaluation|benchmark)"),
    ),
    (
        "自进化 Agent",
        re.compile(r"self[- ]evolv|self[- ]improv|self[- ]refin|self[- ]healing|continual learning|lifelong"),
    ),
    (
        "浏览器与 Computer Use Agents",
        re.compile(r"browser (use|agent|automat)|computer[- ]use|gui agent|web agent|screen"),
    ),
    ("Agentic RAG 与知识型 Agent", re.compile(r"\brag\b|retrieval[- ]augmented|knowledge agent|deep research")),
    (
        "企业级 Agent 与安全",
        re.compile(r"prompt injection|guardrail|agent security|enterprise[- ]ready|permission|governance|compliance"),
    ),
    (
        "多模态与语音 Agent",
        re.compile(r"voice agent|speech agent|multimodal agent|vision[- ]language[- ]action|\bvla\b"),
    ),
    (
        "Agent 架构",
        re.compile(
            r"\breact\b|plan[- ]and[- ]execute|reflect|multi[- ]agent|swarm|handoff|orchestrat|agentic workflow"
            r"|\bagent loop"
        ),
    ),
    (
        "Agent 框架",
        re.compile(
            r"langgraph|langchain|autogen|crewai|agents sdk|openai agents|semantic kernel"
            r"|pydantic[- ]ai|llamaindex|llama index|strands"
        ),
    ),
    (
        "个人与自主 Agent",
        re.compile(
            r"personal (ai )?assistant|personal agent|autonomous agent|long[- ]horizon|long[- ]running|office agent"
        ),
    ),
    (
        "AI 安全与对齐",
        re.compile(r"\bsafety\b|alignment|jailbreak|hallucinat|red[- ]team|constitutional|model stealing|steganograph"),
    ),
    ("机器人与具身智能", re.compile(r"robot|embodied|manipulation|navigation|droid|humanoid")),
    ("AI 硬件", re.compile(r"\bgpu\b|nvidia|\btpu\b|\bchip\b|accelerator|data ?center|silicon|\bnpu\b")),
    (
        "AI 基础设施",
        re.compile(
            r"\binference\b|\bserving\b|vllm|\bkv cache\b|quantiz|distill|\btraining\b|\bcluster\b"
            r"|distributed|rl infra|rollout| throughput"
        ),
    ),
    (
        "AI 推理",
        re.compile(
            r"reasoning model|chain[- ]of[- ]thought|\bcot\b|test[- ]time|thinking mode"
            r"|reasoning (?:abilit|capabilit|performance|benchmark|trace)"
        ),
    ),
    (
        "多模态",
        re.compile(
            r"multimodal|multi[- ]modal|image generation|video generation|text[- ]to[- ](image|video)|diffusion|vision"
        ),
    ),
    (
        "AI Coding",
        re.compile(
            r"\bcoding\b|copilot|code generation|program synthesis|code complet|\bswe\b"
            r"|software engineering|\bide\b|codebase"
        ),
    ),
    (
        "基础模型",
        re.compile(
            r"\bllms?\b|\bgpt\b|claude|gemini|\bglm\b|deepseek|qwen|\bllama\b|mistral|foundation model|open[- ]weight"
            r"|language model|\bpretrain|\bfine[- ]tun|\bpost[- ]training|\bmo[eE]\b"
        ),
    ),
    (
        "AI 产品与应用",
        re.compile(r"\blaunch|announc|introduc|release|\bproduct\b|\bapp\b|startup|funding|\bplatform\b|\bbeta\b"),
    ),
]
_KIND_BY_TYPE = {
    "paper": "paper",
    "repo": "repo",
    "model": "model",
    "blog": "product",
    "news": "product",
    "community": "opinion",
}
_NATURE_BY_TYPE = {
    "paper": "research",
    "repo": "engineering",
    "model": "engineering",
    "blog": "official",
    "news": "official",
    "community": "community",
    "web": "opinion",
}
_SENTENCE = re.compile(r"(?<=[。！？!?\.])\s+")


def translate_query(text: str, hint: Any = None, kind: str = "papers", scope: str = "industry") -> list[str]:
    """English queries for one source kind. Presets and tracked questions carry vetted hints, as
    one list for every kind or as ``{kind: [queries]}``; free text goes through the keyword table
    and is backed by the kind's default query."""
    if isinstance(hint, dict):
        hint = hint.get(kind)
    if isinstance(hint, list):
        vetted = [entry.strip() for entry in hint if isinstance(entry, str) and entry.strip()]
        if vetted:
            return vetted[:4]
    remaining = (text or "").lower()
    terms: list[str] = []
    for zh, en in sorted(_ZH2EN.items(), key=lambda pair: -len(pair[0])):
        if zh in remaining:
            remaining = remaining.replace(zh, " ")
            if en and en not in terms:
                terms.append(en)
    words = [word for word in _EN_WORD.findall(remaining) if word not in _IGNORE_EN]
    base = " ".join(dict.fromkeys(words + terms))
    default = _KIND_DEFAULTS.get(kind, _KIND_DEFAULTS["papers"])["agent" if scope == "agent" else "industry"]
    if not base:
        return [default]
    variants = [base]
    if scope == "agent" and "agent" not in base:
        variants.append(f"{base} agent")
    if default.lower() not in variants:
        variants.append(default)
    return variants[:3]


def scope_of(question: str) -> str:
    """Questions about agents get the Agent-oriented defaults; everything else is industry-wide."""
    text = (question or "").lower()
    return "agent" if "agent" in text or "智能体" in text else "industry"


# News questions are answered by what was published, technical ones by papers and code first.
_READING_ORDER = {
    "industry": ["blog", "news", "web", "paper", "repo", "model", "community"],
    "agent": ["paper", "repo", "blog", "news", "web", "model", "community"],
}


def reading_order(rows: list[dict[str, Any]], scope: str, limit: int = 4) -> list[dict[str, Any]]:
    """Which collected sources a demo run reads in full.

    By type first. Within a type, a source keeps the order its search returned (relevance for
    papers, stars or points for code and community). Feeds carry no ranking: newest first, but
    one post per feed before any feed gets a second, so a prolific blogger cannot take every slot.
    """
    rank = {
        source_type: index
        for index, source_type in enumerate(_READING_ORDER["agent" if scope == "agent" else "industry"])
    }
    position = {row["n"]: index for index, row in enumerate(rows)}
    newest_first = sorted(rows, key=lambda row: row.get("published_at") or "", reverse=True)
    age_rank = {row["n"]: index for index, row in enumerate(newest_first)}
    per_feed: dict[str, int] = {}
    feed_slot: dict[int, tuple[int, int]] = {}
    for row in newest_first:
        if (row.get("source_type") or "") in ("blog", "news"):
            feed = row.get("source_name") or ""
            per_feed[feed] = per_feed.get(feed, 0) + 1
            feed_slot[row["n"]] = (per_feed[feed], age_rank[row["n"]])

    def key(row: dict[str, Any]) -> tuple[int, tuple[int, int]]:
        kind = row.get("source_type") or ""
        return rank.get(kind, len(rank)), feed_slot.get(row["n"], (0, position[row["n"]]))

    return sorted(rows, key=key)[:limit]


# Raw attention numbers a source reports, each with the thresholds of levels 5 to 2. Only demo mode
# uses them, where no model judges attention; the number itself is kept as the evidence.
_POPULARITY_SCALES = (
    ("points", "Hacker News 分数", (500, 150, 40, 10)),
    ("stars", "GitHub Star", (5000, 1000, 150, 15)),
    ("likes", "Hugging Face 点赞", (1000, 200, 30, 5)),
    ("upvotes", "Hugging Face 论文赞", (200, 50, 10, 2)),
    ("downloads", "下载量", (1_000_000, 100_000, 10_000, 500)),
)


def popularity_from_signals(item: Item) -> dict[str, Any]:
    for key, label, (top, high, mid, low) in _POPULARITY_SCALES:
        value = (item.extra or {}).get(key)
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            level = 5 if value >= top else 4 if value >= high else 3 if value >= mid else 2 if value >= low else 1
            return {"level": level, "evidence": f"演示模式：按来源给出的数字换算（{label} {value}）"}
    return {"level": None, "evidence": "演示模式：来源没有提供关注度数字"}


def analyze_item(item: Item) -> dict[str, Any]:
    """Rule-based placeholder with the same shape as a model analysis.

    Technical significance and relevance need judgment and stay unassessed; community attention is
    read off the numbers the source reports.
    """
    haystack = f"{item.title} {item.snippet}".lower()
    topics = [name for name, pattern in _TOPIC_RULES if pattern.search(haystack)][:3]
    snippet_only = item.content_status != "fulltext"
    sentences = [part for part in _SENTENCE.split(squash_ws(item.snippet)) if part.strip()]
    source_type = item.source_type or "web"
    return normalize_entry(
        {
            "title_zh": "",
            "summary": truncate(" ".join(sentences[:2]), 300),
            "kind": _KIND_BY_TYPE.get(source_type, "other"),
            "source_nature": _NATURE_BY_TYPE.get(source_type, "opinion"),
            "key_points": [],
            "evidence": {"facts": [], "opinions": [], "community": []},
            "popularity": popularity_from_signals(item),
            "technical": {"level": None, "rationale": "演示模式：未评估"},
            "relevance": (
                {"level": 3, "reason": "演示模式：来自你在偏好设置中订阅的官方博客或发布页"}
                if item.provider == "feeds"
                else {"level": None, "reason": "演示模式：未评估"}
            ),
            "ai_analysis": "演示模式：未配置模型 API Key，未生成 AI 分析。",
            "flags": ["snippet_only"] if snippet_only else [],
            "follow_ups": [],
            "topics": [{"name": name, "new": False, "reason": "演示模式：关键词匹配"} for name in topics],
            "relations": [],
            "confidence": "low",
        }
    )


_BANNER = "> ⚠️ **演示模式**：未配置模型 API Key，以下内容由程序按规则整理，{limitation}"
_GROUPS = (
    ("官方发布", ("blog",)),
    ("论文", ("paper",)),
    ("开源项目", ("repo",)),
    ("模型", ("model",)),
    ("社区讨论", ("community",)),
    ("网页", ("web", "news")),
)


def _grouped(sources: list[dict[str, Any]], per_group: int) -> list[tuple[str, list[dict[str, Any]]]]:
    rows = []
    for label, types in _GROUPS:
        members = [source for source in sources if (source.get("source_type") or "web") in types]
        # What was read in full comes first, then the strongest attention signal, then the most recent.
        members.sort(key=lambda source: source.get("published_at") or "", reverse=True)
        members.sort(key=lambda source: _interest(source)[0], reverse=True)
        members.sort(key=lambda source: source.get("read_depth") != "fulltext")
        members.sort(key=lambda source: bool(source.get("previous_issue")))  # what is new comes first
        if members:
            rows.append((label, members[:per_group]))
    return rows


# Where a source's attention signal is looked for, strongest evidence first, with its label.
_SIGNAL_PRIORITY = (
    ("stars", "★ {}"),
    ("points", "{} 分"),
    ("likes", "❤ {}"),
    ("upvotes", "{} 赞"),
    ("downloads", "下载 {}"),
)


def _signal(source: dict[str, Any], key: str) -> int | float | None:
    """One attention signal as the search source counted it; absent when the source does not report it."""
    value = (source.get("signals") or {}).get(key)
    return value if isinstance(value, (int, float)) and not isinstance(value, bool) else None


def _interest(source: dict[str, Any]) -> tuple[int, str]:
    """The strongest available measure of attention for a source, as ``(value, label)``."""
    for key, template in _SIGNAL_PRIORITY:
        value = _signal(source, key)
        if value is not None:
            return value, template.format(value)
    return 0, ""


def _line(source: dict[str, Any], snippet: bool = False) -> str:
    published = (source.get("published_at") or "")[:10]
    read = "已读全文" if source.get("read_depth") == "fulltext" else "仅有摘要"
    tail = " · ".join(part for part in (source.get("source_name"), published, read, _interest(source)[1]) if part)
    line = f"- {source['title']} [{source['n']}]"
    if tail:
        line += f" — {tail}"
    if snippet and source.get("snippet"):
        line += f"\n  {truncate(source['snippet'], 160)}"
    return line


_KIND_LABEL = {kind: label for label, types in _GROUPS for kind in types}
_GROUP_TYPES = dict(_GROUPS)
# The attention signals that count people.
_STRONGEST = ("stars", "points")
_SENTENCE_END = re.compile(r"[。！？；.!?;](?=\s|$|[”’」』])")
# What app.base.search.hackernews writes in front of a discussion. It repeats the line above an entry.
_DISCUSSION = re.compile(r"^HN 讨论：[\d,]+ 分，[\d,]+ 条评论。\s*")
_TRIM = "\"'“”‘’()[]{}:：,，。.…"


def _plain(text: str) -> str:
    """Text as Markdown shows it literally: the characters that would otherwise format it are escaped."""
    return re.sub(r"([\\`*_\[\]<])", r"\\\1", squash_ws(text))


def _day(published: str | None) -> str:
    """``12 月 7 日``, or an empty string when the source does not date the document."""
    parts = (published or "")[:10].split("-")
    if len(parts) == 3 and parts[1].isdigit() and parts[2].isdigit():
        return f"{int(parts[1])} 月 {int(parts[2])} 日"
    return ""


def _excerpt(source: dict[str, Any], limit: int = 120) -> str:
    """The opening of the document's own text, as the search source returned it.

    What repeats the two lines above the entry is left out: the title, when the text starts with it, and the
    label of a discussion. An address is left out too, and a description shorter than a sentence: neither says
    what the document is about.
    """
    words = _DISCUSSION.sub("", strip_html(source.get("snippet"))).split()
    words = [word for word in words if not word.startswith(("http://", "https://"))]
    title = [word.strip(_TRIM) for word in source["title"].split()]
    if title and [word.strip(_TRIM) for word in words[: len(title)]] == title:
        words = words[len(title) :]
    text = " ".join(words)
    if len(text) < 24 or (" · " in text and not _SENTENCE_END.search(text)):
        return ""
    if len(text) <= limit:
        return text
    room = text[:limit]
    end, length = max((room.rfind(mark), len(mark)) for mark in ("。", "！", "？", ". ", "! ", "? "))
    if end >= limit // 2:
        return room[: end + length].rstrip()
    space = room.rfind(" ")
    return room[:space].rstrip(" ,，、;；:：") + "…" if space >= limit // 2 else room.rstrip() + "…"


def _lead(sources: list[dict[str, Any]]) -> str:
    """What was found, over which days, and how much of it was read: the facts a reader needs before the list."""
    counts = Counter(source.get("source_type") or "web" for source in sources)
    kinds = "、".join(
        f"{label} {sum(counts[kind] for kind in types)} 条"
        for label, types in _GROUPS
        if any(counts[kind] for kind in types)
    )
    dates = sorted(source["published_at"][:10] for source in sources if source.get("published_at"))
    if len(set(dates)) > 1:
        span = f"发布时间从 {_day(dates[0])}到 {_day(dates[-1])}。"
    else:
        span = f"发布时间都在 {_day(dates[0])}。" if dates else ""
    read = sum(1 for source in sources if source.get("read_depth") == "fulltext")
    return (
        f"本期检索到 {len(sources)} 条不重复的资料：{kinds}。{span}"
        f"程序读了其中 {read} 条的全文，其余 {len(sources) - read} 条只有搜索摘要。"
        "每个条目的最后一行摘自资料原文。"
    )


def _count(sources: list[dict[str, Any]], label: str) -> int:
    """How many sources belong to the group ``label`` of ``_GROUPS``."""
    return sum(1 for source in sources if (source.get("source_type") or "web") in _GROUP_TYPES[label])


def _strongest(sources: list[dict[str, Any]]) -> list[str]:
    """For each attention signal that counts people, the entry that has the most of it."""
    rows = []
    for key in _STRONGEST:
        top = max(
            (source for source in sources if (_signal(source, key) or 0) > 0),
            key=lambda source: _signal(source, key),
            default=None,
        )
        if top:
            attention = dict(_SIGNAL_PRIORITY)[key].format(_signal(top, key))
            kind = _KIND_LABEL.get(top.get("source_type") or "web", "网页")
            rows.append(
                f"- **{_plain(top['title'])}** [{top['n']}]：{attention}，在 {_count(sources, kind)} 条{kind}里最高。"
            )
    return rows


def _entry(source: dict[str, Any]) -> str:
    """One list item of three lines: the title, where it comes from and how it was read, and its opening words."""
    published = _day(source.get("published_at"))
    read = "已读全文" if source.get("read_depth") == "fulltext" else "仅有摘要"
    meta = " · ".join(part for part in (source.get("source_name"), published, read, _interest(source)[1]) if part)
    if source.get("previous_issue"):
        meta += " · 上期已报道"
    lines = [f"- **{_plain(source['title'])}** [{source['n']}]", f"  {meta}"]
    excerpt = _excerpt(source)
    if excerpt:
        lines.append(f"  {_plain(excerpt)}")
    return "  \n".join(lines)  # two spaces before the line break keep the three lines apart when rendered


def radar_digest(sources: list[dict[str, Any]], missing: list[str], per_group: int = 5) -> str:
    """The brief without a model: what was found, where attention is highest, and the leading entries per kind.

    Every sentence is counted off the sources. Nothing is ranked by importance, because no program here can
    tell what matters in the field; the entries are ordered as ``_grouped`` orders them.
    """
    lines = [
        _BANNER.format(limitation="是所选时间范围内的真实检索结果，未经模型筛选、分析和交叉验证。"),
        "",
    ]
    if not sources:
        lines.append("本期没有检索到资料。")
    else:
        again = sum(1 for source in sources if source.get("previous_issue"))
        lines += [_lead(sources), ""]
        if again:
            lines += [f"其中 {again} 条上一期的简报已经报道，下面标有「上期已报道」。", ""]
        strongest = _strongest(sources)
        if strongest:
            lines += ["### 热度最高的条目", "", *strongest, ""]
        for label, members in _grouped(sources, per_group):
            lines.append(f"### {label}（共 {_count(sources, label)} 条）")
            lines.append("")
            lines.extend(_entry(source) for source in members)
            lines.append("")
    if missing:
        lines.append("未能覆盖的来源：" + "、".join(missing))
    return "\n".join(lines).strip()


def radar_highlights(sources: list[dict[str, Any]], limit: int = 8) -> list[dict[str, str]]:
    """Deterministic pick: what was read in full, then the strongest attention signal, then first-hand sources."""
    rank = {"paper": 0, "repo": 0, "model": 1, "blog": 2, "news": 3, "web": 4, "community": 5}

    def key(source: dict[str, Any]) -> tuple[bool, int, int, str]:
        kind = source.get("source_type") or "web"
        return (
            source.get("read_depth") != "fulltext",
            -_interest(source)[0],
            rank.get(kind, 9),
            source.get("published_at") or "",
        )

    chosen = sorted(sources, key=key)[:limit]
    reasons = {
        "paper": "论文（一手资料）",
        "repo": "新开源项目",
        "model": "新发布或升温的模型",
        "blog": "官方发布",
        "community": "社区讨论",
        "web": "社区热门链接",
    }
    return [
        {
            "item_id": source["item_id"],
            "why": "演示模式按来源类型选取：" + reasons.get(source.get("source_type") or "", "检索到的资料"),
        }
        for source in chosen
    ]


def research_report(question: str, sources: list[dict[str, Any]], events: list[dict[str, Any]]) -> str:
    read = [source for source in sources if source.get("read_depth") == "fulltext"]
    lines = [
        f"# {question}",
        "",
        _BANNER.format(limitation="因此这份报告只如实列出检索到和阅读过的资料，不包含综合分析、方案比较和结论。"),
        "",
        "## 研究背景",
        "",
        f"本次研究的对象是「{question}」，于 {utcnow():%Y-%m-%d} 执行。共检索到 {len(sources)} 条不重复资料，"
        f"其中 {len(read)} 条读取了全文，其余只有搜索摘要。",
        "",
        "## 检索到的资料",
        "",
    ]
    for label, members in _grouped(sources, 12):
        lines.append(f"### {label}")
        lines.extend(_line(source, snippet=True) for source in members)
        lines.append("")
    lines.append("## 已阅读全文的资料")
    lines.append("")
    lines.extend(f"- {source['title']} [{source['n']}] — {source.get('source_name') or ''}" for source in read)
    if not read:
        lines.append("（无）")
    lines += ["", "## 研究过程", ""]
    lines += [f"- {event.get('message') or ''}" for event in events] or ["（无记录）"]
    lines += [
        "",
        "## 局限说明",
        "",
        "- 未配置模型，因此没有交叉验证、没有区分事实与观点，也没有判断技术意义。",
        "- 标注「仅摘要」的资料没有被完整阅读，细节请以原文为准。",
        "",
    ]
    return "\n".join(lines)


def explainer(
    item: Item, analysis: dict[str, Any] | None, related: list[tuple[Any, str, str, float]], basis: str
) -> str:
    data = analysis or {}
    lines = [
        f"# {item.title}",
        "",
        _BANNER.format(limitation="所以这里只有资料要点和知识库中的关联，没有原理讲解。"),
        "",
        "## 这份资料是什么",
        "",
        f"- 来源：{item.source_name or '未知'}（{item.source_type or 'web'}）",
        f"- 链接：{item.url}",
        f"- 发布时间：{item.published_at:%Y-%m-%d}" if item.published_at else "- 发布时间：未知",
        f"- 依据材料：{basis}",
        "",
        data.get("summary") or truncate(item.snippet, 400) or "（没有可用的摘要，请阅读原文）",
        "",
    ]
    if data.get("key_points"):
        lines += ["## 要点", ""] + [f"- {point}" for point in data["key_points"]] + [""]
    topics = [topic.name for topic in item.topics]
    if topics:
        lines += ["## 所属技术方向", "", "、".join(topics), ""]
    if related:
        lines += (
            ["## 知识库中的关联条目", ""]
            + [f"- {other.title}（{reason}）" for other, reason, _kind, _score in related]
            + [""]
        )
    return "\n".join(lines)


def tutor_reply(question: str, hits: list[Item]) -> str:
    lines = [_BANNER.format(limitation="无法基于资料回答问题。下面是知识库中与你的问题相关的条目，供你直接阅读。")]
    if hits:
        lines += ["", "相关条目："]
        lines += [f"- {truncate(item.title, 100)}（{item.source_name or item.url}）" for item in hits]
    else:
        lines += ["", "知识库中暂时没有找到相关条目。"]
    lines += ["", f"（你的问题：{truncate(question, 200)}）"]
    return "\n".join(lines)

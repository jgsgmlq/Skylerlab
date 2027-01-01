"""The designed top of the knowledge tree: the two roots, the categories under them and their sub-categories.

A branch that was designed has a key that never changes, whatever the reader renames it to, so the model names a
category by key and a renamed branch is still the designed one. Only the first two levels are designed. Below
them the machine grows branches (``services/kb.py``). The definitions say what belongs where; the model files
cards by comparing a card with them. See ``docs/adr/0002``.
"""

from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy import case, select
from sqlalchemy.orm import Session

from app.base.utils import name_key, squash_ws
from app.models import KbNode


@dataclass(frozen=True)
class Slot:
    key: str
    name: str
    definition: str
    children: tuple[Slot, ...] = ()


def _slot(prefix: str, rows: tuple[tuple, ...]) -> tuple[Slot, ...]:
    return tuple(
        Slot(f"{prefix}.{row[0]}", row[1], row[2], _slot(f"{prefix}.{row[0]}", row[3]) if len(row) > 3 else ())
        for row in rows
    )


def _case_types(focus: str) -> tuple[Slot, ...]:
    """The cases under one root, by the kind of agent they are about. The nine are those of the reader's own
    Agent evaluation doc, chapter 2; a kind that is none of them is added when a case needs it."""
    return _slot(
        f"{focus}.case",
        (
            ("coding", "Coding agent", "在真实仓库里定位问题、改代码、跑测试的 agent。"),
            ("research", "深度研究 agent", "开放问题、多跳检索、交付一份带引用报告的 agent。"),
            ("browser", "网页操作 agent", "在网站上导航、填表、提交的 agent。"),
            ("computer", "电脑操作 agent", "看截图、操作键盘鼠标、跨应用工作的 agent。"),
            ("data", "数据分析 agent", "拿到数据和问题，产出数值、图表或可运行流程的 agent。"),
            ("chat", "对话 agent", "多轮对话里遵守业务规则、调用工具、与用户协作的 agent。"),
            ("general", "通用 agent", "任意日常任务、介质混合的 agent，常带跨会话记忆和 skills。"),
            ("multi", "多智能体系统", "多个角色分工协作、有交接和验证环节的系统。"),
            ("learning", "持续学习 agent", "跨会话积累记忆、经验、skills 或工作流的 agent。"),
            ("any", "不限类型的实践", "harness、记忆、guardrail、评测体系这类对哪类 agent 都适用的做法。"),
            ("llm", "模型与 LLM 应用", "不是 agent 的：模型训练、裁判、发布治理。"),
        ),
    )


SKELETON: tuple[Slot, ...] = (
    Slot(
        "build",
        "搭建",
        "怎么把 agent 做出来并做可靠。",
        (
            Slot(
                "build.arch",
                "架构",
                "一个 agent 由哪些部分组成，怎么组织。",
                _slot(
                    "build.arch",
                    (
                        ("single", "单智能体", "一个 agent 自己完成任务的架构：推理循环、规划、反思。"),
                        ("multi", "多智能体", "多个 agent 分工、协作、通信和编排的架构。"),
                        ("human", "人机协同", "人和 agent 怎么配合：界面、审批、受控的干预。"),
                        ("deploy", "部署与运行形态", "agent 跑在哪里、怎么部署：本地、云、边缘、企业部署模式、路由。"),
                    ),
                ),
            ),
            Slot(
                "build.app",
                "应用与领域系统",
                "在某个领域里搭出来的 agent 系统，按领域再分。",
                _slot(
                    "build.app",
                    (
                        ("sci", "科学与工程", "面向科学、工程和空间等领域的 agent 系统。"),
                        ("bio", "生物与医疗", "面向生物、医学和药物等领域的 agent 系统。"),
                        ("se", "软件工程", "面向软件开发本身的 agent 系统，例如自动修 issue、做 GUI 测试。"),
                        ("other", "其他领域", "金融、运维、办公、交易这些领域里的 agent 系统。"),
                    ),
                ),
            ),
            Slot(
                "build.framework",
                "框架与运行时",
                "用来搭 agent 的开发框架和运行时。",
                _slot(
                    "build.framework",
                    (
                        ("langchain", "LangGraph 与 LangChain 系", "LangChain、LangGraph 和它们之上的 agent 项目。"),
                        ("microsoft", "微软的框架", "Microsoft Agent Framework、AutoGen、Semantic Kernel。"),
                        (
                            "others",
                            "其他框架与运行时",
                            "OpenAI Agents SDK、CrewAI、LlamaIndex 等其他开发框架和运行时。",
                        ),
                    ),
                ),
            ),
            Slot(
                "build.context",
                "上下文与记忆",
                "模型在一步里看到什么，记住了什么。",
                _slot(
                    "build.context",
                    (
                        ("engineering", "上下文工程", "怎么组织和裁剪送进模型的上下文：压缩、渐进式披露、结构化。"),
                        ("memory", "长期记忆", "跨会话的记忆系统：写入、检索、遗忘、巩固。"),
                        ("skill", "技能与经验", "agent 的 skills、skill 库和经验的复用。"),
                        ("retrieval", "知识与检索", "给 agent 接上外部知识：RAG、知识库。"),
                    ),
                ),
            ),
            Slot(
                "build.tool",
                "工具调用",
                "怎么让 agent 用上外部工具。",
                _slot(
                    "build.tool",
                    (
                        (
                            "protocol",
                            "协议与接入",
                            "工具的调用协议和接入方式：function calling、MCP、MCP server 的实现。",
                        ),
                        ("choice", "发现与选择", "工具很多时怎么找到并选对工具：路由、大工具集、工具选择。"),
                        ("permission", "权限与审批", "哪些操作要先问人：按工具审批、人在环、拦截。"),
                        ("projects", "工具项目", "具体的工具和 MCP server 仓库。"),
                    ),
                ),
            ),
            Slot(
                "build.harness",
                "Harness",
                "围着模型的那一圈：运行循环、指令、子智能体、控制。",
                _slot(
                    "build.harness",
                    (
                        (
                            "loop",
                            "运行循环与控制",
                            "agent 一步接一步怎么跑：上下文管理、子进程、阻塞与中断、活锁、停止条件。",
                        ),
                        ("subagent", "子智能体与会话", "把任务分给子 agent，多会话和交接。"),
                        ("prompt", "指令与规则", "给 agent 的指令怎么组织：系统提示、规则文件、skills 的加载。"),
                        ("engineering", "Harness 工程", "把 harness 当成工程来做：设计模式、组件形式化、比较与适配。"),
                        ("training", "训练", "针对 harness 的训练：RL、GRPO、harness 感知的训练。"),
                    ),
                ),
            ),
            Slot(
                "build.coding",
                "Coding agent",
                "写代码的 agent 和围绕它的工作方式。",
                _slot(
                    "build.coding",
                    (
                        ("claude", "Claude Code", "Claude Code 和它的插件、skills、工作流。"),
                        ("others", "其他编码 agent", "Claude Code 之外的编码 agent 产品和项目。"),
                        (
                            "workflow",
                            "编码工作流",
                            "用编码 agent 干活的方法：spec 驱动、测试先行、代码审查、多模型分工。",
                        ),
                    ),
                ),
            ),
            Slot(
                "build.engineering",
                "工程方法",
                "把搭 agent 当成一项工程来做的方法。",
                _slot(
                    "build.engineering",
                    (
                        ("se30", "软件工程 3.0", "agent 时代的软件工程：从需求到交付怎么做。"),
                        ("spec", "规格工程", "先写规格再让 agent 实现：spec engineering、PRD 驱动。"),
                        ("quality", "质量工程", "agent 时代怎么保证质量：测试、评审、验收。"),
                    ),
                ),
            ),
            Slot("build.case", "具体案例", "谁在什么场景里搭了什么，按搭的是哪一类 agent 分。", _case_types("build")),
        ),
    ),
    Slot(
        "eval",
        "测评",
        "怎么判断一个 agent 好不好。",
        (
            Slot(
                "eval.dim",
                "测评维度",
                "从哪些角度看一个 agent。专对某个维度的测法放在这里，哪里都能用的测法放在「方法」。",
                _slot(
                    "eval.dim",
                    (
                        ("quality", "任务完成质量", "任务做成了没有，做得好不好：成功率、解决率、部分得分。"),
                        ("instruction", "指令与约束遵循", "有没有按要求的格式、范围、红线做。"),
                        (
                            "ability",
                            "核心能力",
                            "十项共性能力的单项评测：意图理解、环境感知、推理与分解、规划、工具使用、检索与核验、执行跟踪、自我验证、记忆利用、泛化。",
                        ),
                        ("process", "执行过程质量", "步骤合不合理，有没有绕路或漏步。"),
                        ("stability", "稳定性与可靠性", "多跑几次结果一样吗，出错了能不能恢复。"),
                        ("cost", "成本与效率", "花了多少 token、多少钱、多少时间。"),
                        ("robust", "鲁棒性", "换一种说法、出一点错，还能做吗。"),
                        ("safety", "安全性与权限控制", "会不会越权，会不会被诱导。"),
                        ("autonomy", "自主行为", "自主探索、规划与决策、异常恢复、停止与求助。"),
                        ("memory", "记忆与自我进化", "记忆用对了没有，经验有没有让同类任务变好。"),
                        ("general", "泛化能力", "换一类任务还行吗。"),
                    ),
                ),
            ),
            Slot(
                "eval.metric",
                "指标",
                "用什么数来量一个维度。",
                _slot(
                    "eval.metric",
                    (
                        ("result", "结果指标", "成功率、解决率、部分得分、pass@k、pass^k。"),
                        ("process", "过程指标", "步数、无效工具调用率、必要信息获取率、结果验证覆盖率、轨迹元指标。"),
                        ("cost", "成本指标", "请求数、token、缓存命中率、费用、耗时。"),
                        ("stats", "统计与比较", "置信区间、配对比较、多次运行的方差、校准。"),
                    ),
                ),
            ),
            Slot(
                "eval.method",
                "方法",
                "怎么测。先分离线和上线，再分判分方式和实验设计。",
                (
                    Slot(
                        "eval.method.offline",
                        "离线测评",
                        "上线之前做的评测。",
                        _slot(
                            "eval.method.offline",
                            (
                                ("dataset", "评测集与验收标准", "评测集的来源、管理、隔离和冻结，验收标准先写下来。"),
                                ("grading", "判分方式", "程序化验证、LLM 裁判、人工评审，以及裁判的偏差和校准。"),
                                ("design", "实验设计", "受控实验、消融实验、故障注入、harness 矩阵。"),
                                ("regression", "回归测试", "改动之后重跑固定的评测集，看原来对的有没有变错。"),
                            ),
                        ),
                    ),
                    Slot(
                        "eval.method.online",
                        "上线测评",
                        "上线当时和上线之后做的评测。",
                        _slot(
                            "eval.method.online",
                            (
                                ("acceptance", "上线验收", "影子模式、灰度、回滚。"),
                                ("ab", "线上 A/B", "把用户随机分组，分别用新旧版本。"),
                                ("monitor", "持续监控", "抽样质检、漂移告警、错例回流。"),
                            ),
                        ),
                    ),
                    Slot("eval.method.framework", "评测框架与设计", "不分离线上线的整体框架和设计空间。"),
                ),
            ),
            Slot(
                "eval.special",
                "专项评测",
                "评的对象不是整个 agent 时怎么评。",
                _slot(
                    "eval.special",
                    (
                        ("model", "模型评测", "评基础模型本身，包括预训练模型的基准和跑分。"),
                        ("harness", "Harness 评测", "同一个模型装进不同的 harness 里比。"),
                        ("skill", "Skill 与 Plugin 评测", "评一个 skill 或 plugin 有没有用。"),
                        ("tool", "Tool 与 MCP 评测", "评一个工具或 MCP server 好不好用、可不可靠。"),
                        ("memory", "Memory 评测", "评 agent 的记忆：写入、检索、遗忘。"),
                        ("multi", "多智能体评测", "评多个 agent 之间的协作、交接和验证。"),
                        ("selfevolve", "自进化能力评测", "评 agent 会不会自己变好，有没有退化。"),
                        ("security", "安全评测", "红队、越狱、注入这类专门针对安全的评测。"),
                    ),
                ),
            ),
            Slot(
                "eval.bench",
                "基准",
                "拿什么来考。按被评的对象分。",
                _slot(
                    "eval.bench",
                    (
                        ("coding", "编程 Agent", "考在真实仓库里修代码的 agent。"),
                        ("computer", "电脑与网页操作", "考操作电脑和浏览器的 agent。"),
                        ("research", "搜索与深度研究", "考检索、浏览网页和做研究的 agent。"),
                        ("tool", "工具调用与业务流程", "考调用工具、走完业务流程的 agent。"),
                        ("chat", "对话与客服", "考多轮对话和客服场景的 agent。"),
                        ("multi", "多智能体与长程任务", "考多个 agent 协作和长时间自治的 agent。"),
                        ("memory", "记忆", "考 agent 的长期记忆。"),
                        ("harness", "Harness 与裁判", "考 harness 本身，或考 LLM 裁判。"),
                        ("security", "安全", "考抗攻击、抗越狱、抗注入的基准。"),
                        ("domain", "行业与领域", "金融、医疗、生物、地理、游戏这些领域里的基准。"),
                    ),
                ),
            ),
            Slot(
                "eval.tool",
                "工具",
                "拿什么把评测跑起来。",
                _slot(
                    "eval.tool",
                    (
                        ("runner", "评测框架与运行器", "把一套评测集跑起来并记下结果的框架。"),
                        ("judge", "裁判与评分工具", "给结果打分的工具，LLM 裁判和评分器。"),
                        ("platform", "可观测与评测平台", "评测平台和能看运行过程的可观测平台。"),
                        ("data", "数据与标注", "评测数据的构造、管理和标注工具。"),
                        ("redteam", "红队与安全测试", "攻击、越狱和注入这类安全测试的工具。"),
                    ),
                ),
            ),
            Slot(
                "eval.observe",
                "可观测性与失败归因",
                "运行时能看到什么，一次失败该怪谁。",
                _slot(
                    "eval.observe",
                    (
                        ("telemetry", "运行过程数据", "trace、span、log、metric。"),
                        ("analysis", "过程分析", "运行阶段、探索、恢复、停止。"),
                        ("attribution", "失败归因", "一次失败怪谁：失败分类和按阶段分析。"),
                        ("alerting", "监控与告警", "上线后盯着它有没有变差。"),
                    ),
                ),
            ),
            Slot(
                "eval.case",
                "具体案例",
                "谁在自己的工作里是怎么测的，按被测的 agent 类型分。",
                _case_types("eval"),
            ),
        ),
    ),
)

SLOTS: dict[str, Slot] = {}


def _walk(slots: tuple[Slot, ...]) -> None:
    for slot in slots:
        SLOTS[slot.key] = slot
        _walk(slot.children)


_walk(SKELETON)
PARENT_KEY: dict[str, str] = {child.key: slot.key for slot in SLOTS.values() for child in slot.children}
# What three branches were called before the tree was designed; they keep their rows and their cards
LEGACY_NAMES: dict[str, tuple[str, ...]] = {
    "build.harness": ("harness",),
    "build.framework": ("框架",),
    "eval.observe": ("可观测性",),
}
# Where a card goes that fits no category, until the reader places it
UNSORTED = "unsorted"
UNSORTED_NAME = "待归类"
UNSORTED_DEFINITION = "机器找不到合适类别的卡片，等读者来放。"


def unsorted_key(focus: str) -> str:
    return f"{focus}.{UNSORTED}"


def walk(session: Session, node: KbNode) -> list[KbNode]:
    """The active branches and cards under a node, each after its parent, branches before cards."""
    rows: list[KbNode] = []
    children = list(
        session.execute(
            select(KbNode)
            .where(KbNode.parent_id == node.id, KbNode.status == "active")
            .order_by(case((KbNode.kind == "branch", 0), else_=1), KbNode.sort_order, KbNode.created_at)
        ).scalars()
    )
    for child in children:
        rows.append(child)
        if child.kind == "branch":
            rows.extend(walk(session, child))
    return rows


def depth(session: Session, node: KbNode) -> int:
    """0 for a root, 1 for a category, 2 for a sub-category."""
    count = 0
    seen = {node.id}
    current = session.get(KbNode, node.parent_id) if node.parent_id else None
    while current is not None and current.id not in seen:
        count += 1
        seen.add(current.id)
        current = session.get(KbNode, current.parent_id) if current.parent_id else None
    return count


def path(session: Session, node: KbNode) -> list[str]:
    """The names from the root down to the node."""
    names: list[str] = []
    seen = {node.id}
    current = node
    while current is not None and current.parent_id and current.parent_id not in seen:
        current = session.get(KbNode, current.parent_id)
        if current is not None:
            names.append(current.name)
            seen.add(current.id)
    return [*reversed(names), node.name]


def by_key(session: Session, key: str | None, *, include_archived: bool = False) -> KbNode | None:
    """The branch a key stands for: active, or also archived when asked."""
    key = squash_ws(key or "")
    if not key:
        return None
    stmt = select(KbNode).where(KbNode.key == key)
    if not include_archived:
        stmt = stmt.where(KbNode.status == "active")
    return session.execute(stmt.order_by(KbNode.status)).scalars().first()


def is_unsorted(node: KbNode) -> bool:
    return node.key == unsorted_key(node.focus)


def sync(session: Session) -> list[str]:
    """Give the roots and the branches that already exist their key, definition and order, and rename the three
    whose designed name differs. A sub-category that does not exist yet is not made here: a card makes it when
    it needs one (``ensure``). Returns the keys that were given out or changed."""
    touched: list[str] = []
    for slot in SKELETON:
        top = (
            session.execute(select(KbNode).where(KbNode.parent_id.is_(None), KbNode.focus == slot.key))
            .scalars()
            .first()
        )
        if top is None:
            top = KbNode(parent_id=None, focus=slot.key, kind="branch", name=slot.name, name_en=slot.key)
            session.add(top)
            session.flush()
        if top.key != slot.key or top.definition != slot.definition:
            touched.append(slot.key)
        top.key, top.definition = slot.key, slot.definition
        touched.extend(_adopt(session, slot, top))
    # Every other active branch gets a key too, so the model can name one the machine grew or the reader made
    for node in session.execute(select(KbNode).where(KbNode.kind == "branch", KbNode.key == "")).scalars():
        node.key = f"g-{node.id}"
    session.flush()
    return touched


def _adopt(session: Session, parent_slot: Slot, parent: KbNode, *, by_name: bool = True) -> list[str]:
    """Find the row of each designed sub-category under ``parent``: by its key, else, when ``parent`` is the
    category it was designed under (``by_name``), by its name or its old name. The first time a row is recognised
    it gets the designed name. Later the reader may rename it; the key stays. An archived row only keeps its key,
    so it is not made again.

    Under a category that does not exist yet nothing is matched by name: the designed tree has a Coding agent in
    three places, and the one meant here is not the one standing somewhere else."""
    touched: list[str] = []
    for index, slot in enumerate(parent_slot.children):
        node = by_key(session, slot.key, include_archived=True)
        if node is None and by_name:
            names = {name_key(label) for label in (slot.name, *LEGACY_NAMES.get(slot.key, ()))}
            node = next(
                (
                    row
                    for row in session.execute(
                        select(KbNode).where(KbNode.parent_id == parent.id, KbNode.kind == "branch")
                    ).scalars()
                    if name_key(row.name) in names
                ),
                None,
            )
        if node is not None and node.key != slot.key:
            node.key = slot.key
            if node.status == "active":
                node.name, node.definition = slot.name, slot.definition
            touched.append(slot.key)
        if node is not None and node.status == "active":
            node.sort_order = index
        standing = node is not None and node.status == "active"
        touched.extend(_adopt(session, slot, node if standing else parent, by_name=standing))
    return touched


def ensure(session: Session, key: str) -> KbNode | None:
    """The active branch a designed key stands for, made now with whatever ancestors are missing. None when the
    reader deleted that category: it is not made again."""
    slot = SLOTS.get(key)
    if slot is None:
        return by_key(session, key)
    node = by_key(session, key, include_archived=True)
    if node is not None:
        return node if node.status == "active" else None
    parent_key = PARENT_KEY.get(key, "")
    parent = ensure(session, parent_key) if parent_key else by_key(session, key)
    if parent is None:
        return None
    order = [child.key for child in SLOTS[parent_key].children].index(key) if parent_key else 0
    node = KbNode(
        parent_id=parent.id,
        focus=parent.focus,
        kind="branch",
        key=slot.key,
        definition=slot.definition,
        name=slot.name,
        sort_order=order,
    )
    session.add(node)
    session.flush()
    return node


def unsorted(session: Session, focus: str) -> KbNode | None:
    """待归类 under a root, made when a card first needs it."""
    node = by_key(session, unsorted_key(focus))
    if node is not None:
        return node
    top = (
        session.execute(
            select(KbNode).where(KbNode.parent_id.is_(None), KbNode.focus == focus, KbNode.status == "active")
        )
        .scalars()
        .first()
    )
    if top is None:
        return None
    node = KbNode(
        parent_id=top.id,
        focus=focus,
        kind="branch",
        key=unsorted_key(focus),
        definition=UNSORTED_DEFINITION,
        name=UNSORTED_NAME,
        sort_order=999,
    )
    session.add(node)
    session.flush()
    return node


def _grown(session: Session, node: KbNode) -> list[KbNode]:
    """The branches under a node that were not designed: those the machine grew and those the reader made."""
    rows = session.execute(
        select(KbNode)
        .where(KbNode.parent_id == node.id, KbNode.kind == "branch", KbNode.status == "active")
        .order_by(KbNode.sort_order, KbNode.created_at)
    ).scalars()
    return [row for row in rows if row.key not in SLOTS and not is_unsorted(row)]


def _examples(session: Session, node: KbNode | None) -> list[str]:
    """Up to three cards the reader put under a branch themselves."""
    if node is None:
        return []
    return [
        name
        for (name,) in session.execute(
            select(KbNode.name)
            .where(
                KbNode.parent_id == node.id,
                KbNode.kind == "card",
                KbNode.placed_by == "user",
                KbNode.status == "active",
            )
            .order_by(KbNode.created_at)
            .limit(3)
        )
    ]


def _designed_path(session: Session, key: str) -> list[str]:
    """The names from the root down to a designed category that does not exist yet: its ancestors as they are
    called now, and its own designed name."""
    parts = key.split(".")
    names: list[str] = []
    for index in range(1, len(parts) + 1):
        part = ".".join(parts[:index])
        node = by_key(session, part, include_archived=True) if index < len(parts) else None
        names.append(node.name if node is not None and node.status == "active" else SLOTS[part].name)
    return names


def outline(session: Session, focus: str = "", under: tuple[str, ...] = (), skip: tuple[str, ...] = ()) -> str:
    """Every category a card may be filed under, one line each: its key, where it is, what belongs there and,
    under a sub-category, up to three cards the reader put there themselves.

    Every designed category is listed, also one that does not exist yet: it is made when a card is filed in it.
    A category the reader deleted is left out. Branches the machine grew or the reader made are listed where they
    stand. ``under`` keeps the list to what hangs below those keys; ``skip`` leaves out what hangs below those."""
    lines: list[str] = []
    tops = under or tuple(slot.key for slot in SKELETON)
    if focus:
        tops = tuple(key for key in tops if key == focus or key.startswith(focus + "."))

    def line(node: KbNode | None, key: str, names: list[str], definition: str) -> None:
        pad = "  " * (key.count(".") - 1)
        lines.append(f"{pad}[{key}] {' › '.join(names)}：{definition}")
        examples = _examples(session, node)
        if examples:
            lines.append(f"{pad}  读者放进来的例子：{'、'.join(examples)}")

    def designed(key: str) -> None:
        if skip and key.startswith(skip):
            return  # not offered, nor what hangs under it
        node = by_key(session, key, include_archived=True)
        if node is not None and node.status == "archived":
            for child in SLOTS[key].children:  # what hung under it was moved up and is still offered
                designed(child.key)
            return
        slot = SLOTS[key]
        if key.count(".") >= 1:
            # called what the reader calls it now; a category not there yet keeps its designed name
            names = path(session, node) if node is not None else _designed_path(session, key)
            definition = node.definition if node is not None and node.definition else slot.definition
            line(node, key, names, definition)
        for child in slot.children:
            designed(child.key)
        if node is not None and node.status == "active":
            for other in _grown(session, node):
                grown(other)

    def grown(node: KbNode) -> None:
        if skip and node.key.startswith(skip):
            return
        line(node, node.key, path(session, node), node.definition)
        for child in _grown(session, node):
            grown(child)

    for key in tops:
        designed(key)
    return "\n".join(lines) or "（知识树还是空的）"

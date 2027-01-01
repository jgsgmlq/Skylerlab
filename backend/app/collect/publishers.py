"""The 一手作者: companies and teams that write about agents they built or evaluated themselves, so their
own writing is worth more to the reader than a report about them.

An item is tagged with a publisher by the host it lives on, by the official feed it came through or, for
WeChat articles, by the account that posted it. The tag raises the item in the ordering and lets the
library show only these publishers."""

from __future__ import annotations

from dataclasses import dataclass

from app.base.utils import host_of


@dataclass(frozen=True)
class Site:
    """Where a company publishes on its own site, searched by topic inside this part of it."""

    domain: str  # what the web search is limited to; may name a path
    path: str  # the path an article's address starts with
    word: str  # the company as the search knows it, put after the topic
    name: str  # how the source is named on the item
    suffixes: tuple[str, ...] = ()  # what the site appends to every title


@dataclass(frozen=True)
class Publisher:
    key: str
    name: str
    hosts: tuple[str, ...] = ()
    feeds: tuple[str, ...] = ()  # feed addresses this publisher is behind
    accounts: tuple[str, ...] = ()  # official WeChat accounts
    searches: tuple[str, ...] = ()  # what finds those accounts; usually one of the account names
    sites: tuple[Site, ...] = ()

    @property
    def swept(self) -> bool:
        """Whether a scan searches for this publisher's own writing beyond its feeds."""
        return bool((self.accounts and self.searches) or self.sites)


# The list follows what the reader asked for: the large AI companies abroad and the large Chinese internet
# companies, most of which publish on WeChat and in developer communities rather than through a feed, and the
# teams that write first-hand about building or evaluating agents. A domain here was opened on 2026-12-22 and
# seen to hold such writing; where that could not be checked, the team is left out. The communities hold
# outside authors too, whom the host cannot tell from the company's own: the intake judgement does, per article.
# Only a publisher with an account to search for or a site of its own is searched for its own writing.
PUBLISHERS: tuple[Publisher, ...] = (
    Publisher("openai", "OpenAI", hosts=("openai.com",), feeds=("https://openai.com/news/rss.xml",)),
    Publisher("anthropic", "Anthropic", hosts=("anthropic.com", "claude.com")),  # no public feed
    Publisher(
        "google",
        "Google",
        hosts=(
            "deepmind.google",
            "research.google",
            "developers.googleblog.com",
            "ai.google",
            "blog.google",
            "withgoogle.com",
        ),
        feeds=(
            "https://deepmind.google/blog/rss.xml",
            "https://research.google/blog/rss/",
            "https://developers.googleblog.com/feeds/posts/default",
        ),
    ),
    Publisher(
        "meta",
        "Meta",
        hosts=("ai.meta.com", "engineering.fb.com", "about.fb.com"),
        feeds=("https://engineering.fb.com/feed/",),
    ),
    Publisher(
        "microsoft",
        "Microsoft",
        hosts=(
            "research.microsoft.com",
            "blogs.microsoft.com",
            "techcommunity.microsoft.com",
            "devblogs.microsoft.com",
            "blogs.bing.com",
        ),
        feeds=(
            "https://www.microsoft.com/en-us/research/feed/",
            "https://blogs.bing.com/feed",
            "https://devblogs.microsoft.com/foundry/feed/",
        ),
    ),
    Publisher("nvidia", "NVIDIA", hosts=("nvidia.com",), feeds=("https://blogs.nvidia.com/feed/",)),
    Publisher(
        "apple", "Apple", hosts=("machinelearning.apple.com",), feeds=("https://machinelearning.apple.com/rss.xml",)
    ),
    # The site also hosts everyone's models and papers, so only what comes through its own blog is its writing.
    Publisher("huggingface", "Hugging Face", feeds=("https://huggingface.co/blog/feed.xml",)),
    Publisher("aws", "AWS", hosts=("aws.amazon.com",), feeds=("https://aws.amazon.com/blogs/machine-learning/feed/",)),
    Publisher("github", "GitHub", hosts=("github.blog", "blog.github.com"), feeds=("https://github.blog/feed/",)),
    Publisher("cursor", "Cursor", hosts=("cursor.com",)),  # its feed stopped in 2024
    Publisher("vercel", "Vercel", hosts=("vercel.com",)),  # its feed is mostly about its other products
    Publisher("sierra", "Sierra", hosts=("sierra.ai",), feeds=("https://sierra.ai/rss.xml",)),
    Publisher("langchain", "LangChain", hosts=("langchain.com",), feeds=("https://www.langchain.com/blog/rss.xml",)),
    Publisher("cognition", "Cognition", hosts=("cognition.com", "cognition.ai")),  # no feed
    Publisher("mistral", "Mistral AI", hosts=("mistral.ai",)),  # its feed is model news
    Publisher("cohere", "Cohere", hosts=("cohere.com",)),  # no feed
    Publisher("crewai", "CrewAI", hosts=("crewai.com",)),  # no feed
    Publisher("llamaindex", "LlamaIndex", hosts=("llamaindex.ai",)),  # no feed
    Publisher(
        "tencent",
        "腾讯",
        hosts=("tencent.com", "tencentcloud.com"),
        accounts=("腾讯技术工程", "腾讯云开发者", "腾讯开源", "腾讯混元", "腾讯云", "腾讯AI实验室"),
        searches=("腾讯技术工程", "腾讯云开发者"),
        sites=(
            Site(
                "cloud.tencent.com/developer",
                "/developer",
                "腾讯",
                "腾讯云开发者社区",
                ("-腾讯云开发者社区-腾讯云", "-腾讯云开发者社区"),
            ),
        ),
    ),
    Publisher(
        "meituan",
        "美团",
        hosts=("meituan.com",),
        feeds=("https://tech.meituan.com/rss.xml",),
        accounts=("美团技术团队",),
        searches=("美团技术团队",),
        sites=(Site("tech.meituan.com", "/20", "美团", "美团技术团队", (" | 美团 · 技术团队", "-美团 · 技术团队")),),
    ),
    Publisher("kuaishou", "快手", hosts=("kuaishou.com", "kwai.com"), accounts=("快手技术",), searches=("快手技术",)),
    Publisher("zhipu", "智谱", hosts=("zhipuai.cn", "bigmodel.cn")),  # writes on WeChat; no feed
    Publisher("deepseek", "DeepSeek", hosts=("deepseek.com",), accounts=("DeepSeek", "DeepSeek Harness团队")),
    Publisher(
        "moonshot",
        "月之暗面",
        hosts=("kimi.com", "moonshot.cn", "moonshotai.github.io"),
        accounts=("月之暗面Kimi",),
    ),
    Publisher("minimax", "MiniMax", hosts=("minimax.cn", "minimaxi.com")),
    Publisher("stepfun", "阶跃星辰", hosts=("stepfun.com",)),
    Publisher("jd", "京东", hosts=("jd.com", "jdcloud.com"), accounts=("京东云开发者",)),
    Publisher("netease", "网易", hosts=("fuxi.163.com",), accounts=("网易伏羲",)),
    Publisher("huawei", "华为", hosts=("huawei.com", "hiascend.com"), accounts=("华为云开发者联盟",)),
    Publisher("ant", "蚂蚁集团", accounts=("蚂蚁技术AntTech",)),  # its articles are on WeChat
    Publisher("didi", "滴滴", accounts=("滴滴技术",)),  # its articles are on WeChat
    Publisher(
        "alibaba",
        "阿里巴巴",
        hosts=("aliyun.com", "alibabacloud.com", "qwen.ai", "qwenlm.github.io"),
        accounts=("阿里技术", "阿里云", "阿里云开发者", "千问AI平台", "阿里云云原生", "大淘宝技术", "阿里巴巴"),
        searches=("阿里云开发者",),
        sites=(Site("developer.aliyun.com", "/article", "阿里", "阿里云开发者社区", ("-阿里云开发者社区",)),),
    ),
    Publisher(
        "bytedance",
        "字节跳动",
        hosts=("bytedance.com", "volcengine.com", "seed.bytedance.com"),
        accounts=("字节跳动技术团队", "火山引擎", "字节跳动数据平台"),
        searches=("火山引擎", "字节跳动技术团队"),
        sites=(Site("volcengine.com", "/article", "火山引擎", "火山引擎"),),
    ),
    Publisher(
        "baidu",
        "百度",
        hosts=("research.baidu.com", "cloud.baidu.com"),
        accounts=("百度Geek说", "百度技术"),
        searches=("百度Geek说",),
        sites=(Site("cloud.baidu.com", "/article", "百度", "百度智能云"),),
    ),
)

BY_KEY: dict[str, Publisher] = {publisher.key: publisher for publisher in PUBLISHERS}
_FEEDS: dict[str, str] = {url: publisher.key for publisher in PUBLISHERS for url in publisher.feeds}
_ACCOUNTS: dict[str, str] = {account: publisher.key for publisher in PUBLISHERS for account in publisher.accounts}


def publisher_name(key: str | None) -> str:
    return BY_KEY[key].name if key in BY_KEY else ""


def host_publisher(url: str) -> str:
    """The publisher whose site the address is on, by host and by its subdomains."""
    host = host_of(url)
    while host:
        for publisher in PUBLISHERS:
            if host in publisher.hosts:
                return publisher.key
        host = host.split(".", 1)[1] if "." in host else ""
    return ""


def feed_publisher(feed_url: str) -> str:
    return _FEEDS.get(feed_url) or host_publisher(feed_url)


def account_publisher(account: str | None) -> str:
    return _ACCOUNTS.get((account or "").strip(), "")


def item_publisher(url: str, extra: dict | None = None) -> str:
    """The publisher behind a hit or a page: the one the search named, else the one that owns the host."""
    named = (extra or {}).get("publisher")
    if named in BY_KEY:
        return named
    return host_publisher(url)

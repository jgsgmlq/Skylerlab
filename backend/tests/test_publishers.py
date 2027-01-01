from __future__ import annotations

from datetime import UTC, datetime, timedelta

import feedparser
import httpx
from sqlalchemy import func, select

from app.base.fetch import FetchService, extract_html
from app.base.search.base import ProviderError, SearchHit, SearchProvider, SearchQuery
from app.base.search.rss import FeedProvider
from app.base.search.wechat import WechatProvider, parse_head
from app.base.utils import date_in_link, utcnow
from app.collect.ingest import backfill_publishers, ingest_hits
from app.collect.publishers import account_publisher, feed_publisher, host_publisher, item_publisher
from app.collect.ranking import PUBLISHER_BONUS, attention
from app.collect.weixin import page_date
from app.models import Feed, Item, Preference
from app.pipeline.seed import FEEDS, seed
from app.services.knowledge import ItemFilter, query_items


def test_a_publisher_is_recognised_by_host_feed_and_account():
    assert host_publisher("https://www.anthropic.com/engineering/agents") == "anthropic"
    assert host_publisher("https://cloud.tencent.com/document/product/1") == "tencent"
    assert host_publisher("https://tech.meituan.com/2026/12/10/ontology") == "meituan"
    assert host_publisher("https://github.com/openai/whisper") == ""  # a repository is not the company's writing
    assert host_publisher("https://notopenai.com/post") == ""
    assert feed_publisher("https://blogs.bing.com/feed") == "microsoft"
    assert account_publisher("美团技术团队 ") == "meituan" and account_publisher("晚点LatePost") == ""
    # what a search named wins over the host: a WeChat page is on weixin.qq.com, not on the company's site
    assert item_publisher("https://mp.weixin.qq.com/s/abc", {"publisher": "tencent"}) == "tencent"
    assert item_publisher("https://mp.weixin.qq.com/s/abc") == ""


def test_items_are_tagged_as_they_are_ingested_and_backfilled(services):
    with services.db.session() as session:
        result = ingest_hits(
            session,
            [
                SearchHit(title="A", url="https://openai.com/index/a/", source_type="blog"),
                SearchHit(
                    title="B",
                    url="https://mp.weixin.qq.com/s/bbb",
                    source_name="腾讯技术工程",
                    extra={"publisher": "tencent", "account": "腾讯技术工程"},
                ),
                SearchHit(title="C", url="https://example.com/c"),
            ],
        )
        assert [item.publisher for item in result.items] == ["openai", "tencent", ""]
        # an item stored before the tag existed: its address, or the account it names, tells the publisher
        old = Item(url="https://mp.weixin.qq.com/s/old", url_key="old-1", title="Old", source_name="快手技术")
        media = Item(url="https://example.com/m", url_key="old-2", title="Media on OpenAI", source_name="Media")
        session.add_all([old, media])
        session.flush()
        assert {item.id for item in backfill_publishers(session)} == {old.id}
        assert old.publisher == "kuaishou" and media.publisher == ""
        assert backfill_publishers(session) == []


def test_a_publisher_ranks_higher_and_can_be_filtered_on(services):
    with services.db.session() as session:
        now = utcnow()
        result = ingest_hits(
            session,
            [
                SearchHit(title="Official", url="https://openai.com/index/o/", published_at=now),
                SearchHit(title="About it", url="https://example.com/a", published_at=now),
            ],
        )
        official, about = result.items
        assert round(attention(official) - attention(about), 6) == PUBLISHER_BONUS
        rows, total = query_items(session, ItemFilter(publishers=["*"]))
        assert total == 1 and rows[0].id == official.id
        assert query_items(session, ItemFilter(publishers=["anthropic"]))[1] == 0
        assert query_items(session, ItemFilter())[1] == 2


def test_client_filters_by_publisher(client, services):
    with services.db.session() as session:
        ingest_hits(
            session,
            [
                SearchHit(title="Official", url="https://openai.com/index/o/"),
                SearchHit(title="About it", url="https://example.com/a"),
            ],
        )
        session.commit()
    cards = client.get("/api/items", params={"publisher": "*"}).json()
    assert [card["publisher_name"] for card in cards["items"]] == ["OpenAI"] and cards["total"] == 1
    assert client.get("/api/items").json()["total"] == 2


def test_feeds_shipped_later_are_offered_once(services):
    with services.db.session() as session:
        seed(session)
        session.commit()
        assert session.execute(select(func.count()).select_from(Feed)).scalar_one() == len(FEEDS)
        removed = session.execute(select(Feed).where(Feed.url == "https://engineering.fb.com/feed/")).scalar_one()
        session.delete(removed)
        session.commit()
        seed(session)  # what the reader removed stays removed
        session.commit()
        assert session.execute(select(Feed).where(Feed.url == "https://engineering.fb.com/feed/")).first() is None

        # A database started before publishers existed: it has the first nine feeds and no count yet.
        for feed in session.execute(select(Feed).where(Feed.url.in_([url for url, _ in FEEDS[9:]]))).scalars():
            session.delete(feed)
        session.get(Preference, 1).data = {"seeded_feeds": 9}
        session.commit()
        seed(session)
        session.commit()
        urls = set(session.execute(select(Feed.url)).scalars())
        assert {url for url, _ in FEEDS[9:]} <= urls
        assert urls == {url for url, _ in FEEDS}  # never offered before, so everything past the first nine arrives


def _page(path: str, *, account: str, title: str, body: str, ct: str, repost: str = "") -> str:
    summary = f"{title} 的摘要"
    return f"""<html><head><meta property="og:title" content="{title}"><meta name="description" content="{summary}">
</head><body><span id="js_name"> {account} </span>
<div class="profile"><p>以下文章来源于{repost}</p></div>
<div id="js_content"><h1>{title}</h1><p>{body}</p></div>
<script>var ct = "{ct}"; var other = 1;</script></body></html>"""


class FixedWeb(SearchProvider):
    """Stands in for the web search: every query brings back the same list of addresses."""

    name, label, kind = "tavily", "Tavily", "web"

    def __init__(self, links: list[str]):
        super().__init__(None)
        self.links = links
        self.queries: list[SearchQuery] = []

    def is_configured(self):
        return True

    def search(self, query: SearchQuery):
        self.queries.append(query)
        return [SearchHit(title="", url=link) for link in self.links]


NOW = utcnow()


def _wechat() -> WechatProvider:
    recent = int((NOW - timedelta(days=2)).timestamp())
    old = int((NOW - timedelta(days=400)).timestamp())
    pages = {
        "/official-agent": _page(
            "/official-agent", account="美团技术团队", title="美团 Agent 评测实践", body="正文" * 300, ct=str(old)
        ),
        "/official-off-topic": _page(
            "/official-off-topic", account="美团技术团队", title="即时物流的调度系统", body="正文" * 300, ct=str(old)
        ),
        "/official-fresh": _page(
            "/official-fresh", account="美团技术团队", title="本周的工程周报", body="正文" * 300, ct=str(recent)
        ),
        "/media": _page("/media", account="全天候科技", title="美团 Agent 战略解读", body="x" * 900, ct=str(recent)),
        "/repost": _page(
            "/repost",
            account="ITPUB",
            title="腾讯 Agent 的搜索实践",
            body="正文" * 300,
            ct=str(old),
            repost="腾讯技术工程",
        ),
        "/notice": "<html><body>该内容已被发布者删除</body></html>",
    }

    def answer(request: httpx.Request) -> httpx.Response:
        page = pages.get(request.url.path)
        if page is None:
            return httpx.Response(404, text="gone")
        return httpx.Response(200, text=page, headers={"content-type": "text/html; charset=utf-8"})

    web = FixedWeb(["https://mp.weixin.qq.com" + path for path in pages])
    return WechatProvider(httpx.Client(transport=httpx.MockTransport(answer)), web)


def test_wechat_keeps_official_accounts_on_topic_or_fresh_and_skips_what_is_stored():
    provider = _wechat()
    status: dict = {}
    stored: list[list[str]] = []
    hits = provider.search(
        SearchQuery(
            query="",
            time_range="week",
            options={
                "terms": ["agent"],
                "publishers": ["meituan", "tencent"],
                "known": lambda keys: stored.append(keys) or set(),
                "wechat_status": status,
            },
        )
    )
    assert [(hit.url.rsplit("/", 1)[1], hit.extra["publisher"]) for hit in hits] == [
        ("repost", "tencent"),  # a repost of an official article counts for the official account
        ("official-fresh", "meituan"),  # new this week, whatever it is about
        ("official-agent", "meituan"),  # old but on the topic
    ]
    assert hits[0].source_name == "腾讯技术工程" and hits[0].extra["account"] == "ITPUB"
    assert status == {
        "meituan": {"ok": True, "count": 2, "found": 6},
        "tencent": {"ok": True, "count": 1, "found": 6},
    }
    # per publisher: each account's name on its own and with the topic in front of it, then the site by topic
    assert [(query.query, query.domains) for query in provider.webs[0].queries] == [
        ("腾讯技术工程", ["mp.weixin.qq.com"]),
        ("agent 腾讯技术工程", ["mp.weixin.qq.com"]),
        ("腾讯云开发者", ["mp.weixin.qq.com"]),
        ("agent 腾讯云开发者", ["mp.weixin.qq.com"]),
        ("agent 腾讯", ["cloud.tencent.com/developer"]),
        ("agent 腾讯", None),  # nothing came back on the site: the same words are asked without a limit
        ("美团技术团队", ["mp.weixin.qq.com"]),
        ("agent 美团技术团队", ["mp.weixin.qq.com"]),
        ("agent 美团", ["tech.meituan.com"]),
        ("agent 美团", None),
    ]
    assert len(stored) == 2 and all(len(keys) == 6 for keys in stored)


def test_wechat_head_holds_title_account_and_date():
    head = parse_head(
        _page("/x", account="腾讯云开发者", title="T &amp; U", body="b", ct="1764849480", repost="美团技术团队")
    )
    assert head["title"] == "T & U" and head["account"] == "腾讯云开发者"
    assert head["published_at"] is not None and head["published_at"].strftime("%Y-%m-%d") == "2025-12-04"
    assert head["original_account"] == ""  # an official account reposting another one stays credited to itself
    assert parse_head("<html><body>该内容已被发布者删除</body></html>") == {}
    # the page gives its date in more than one spelling; the text ones are Beijing time
    assert page_date("var createTime = '2026-09-16 07:15';").isoformat() == "2026-09-15T23:15:00"
    assert page_date("create_time: '2026-09-16 07:15',") == page_date("var ct = '1789514100'")
    assert page_date("<html></html>") is None


def test_reading_a_wechat_article_takes_its_body_date_and_account():
    stamp = int((utcnow() - timedelta(days=3)).timestamp())
    markup = _page("/x", account="美团技术团队", title="A post", body="正文" * 300, ct=str(stamp))
    markup = markup.replace('<div class="profile">', '<nav>首页</nav><div class="profile">')
    title, text, published, author = extract_html(markup)
    assert title == "A post" and "正文" in text
    assert "该内容" not in text and "首页" not in text
    # the stamp is read back exactly; the naive clock in this test is UTC, so it is converted as such
    assert published == datetime.fromtimestamp(stamp, tz=UTC).replace(tzinfo=None)
    assert author == "美团技术团队"


def test_a_feed_entry_without_a_date_takes_it_from_its_link(web):
    recent = utcnow() - timedelta(days=400)
    undated = f"""<rss version="2.0"><channel><title>T</title><item><title>Agent at Example</title>
<link>https://tech.example.com/{recent:%Y/%m/%d}/agent</link><description>d</description></item></channel></rss>"""
    entry = feedparser.parse(undated).entries[0]
    feed = {"id": "f1", "url": "https://blog.example.com/feed.xml", "name": "Example", "publisher": "openai"}
    hit = FeedProvider(web.client())._entry_hit(entry, feed, "T", None)
    assert hit is not None and hit.published_at is not None
    assert hit.published_at.strftime("%Y-%m-%d") == recent.strftime("%Y-%m-%d")
    assert hit.extra["publisher"] == "openai"
    assert date_in_link("https://tech.example.com/2026/2/30/x") is None


def test_the_companys_own_site_is_searched_by_topic_and_only_its_articles_are_kept():
    now = utcnow()
    pages = {
        "https://developer.aliyun.com/article/1": ("Agent 在阿里云的落地", None),  # on the topic, undated
        "https://developer.aliyun.com/article/2": ("双十一大促盘点", now),  # new this week, off the topic
        "https://developer.aliyun.com/article/3": ("去年的大促盘点", now - timedelta(days=300)),  # neither
        "https://developer.aliyun.com/ask/4": ("Agent 提问", now),  # not the article part of the site
        "https://aliyun.com/article/5": ("Agent", now),  # another host the search let through
    }

    class SiteWeb(FixedWeb):
        def search(self, query: SearchQuery):
            self.queries.append(query)
            return [
                SearchHit(title=title, url=link, published_at=published, snippet="摘要", source_name="aliyun")
                for link, (title, published) in pages.items()
            ]

    provider = WechatProvider(
        httpx.Client(transport=httpx.MockTransport(lambda request: httpx.Response(404))), SiteWeb([])
    )
    hits = provider.search(
        SearchQuery(query="", time_range="week", options={"terms": ["agent"], "publishers": ["alibaba"]})
    )
    assert [hit.url for hit in hits] == [
        "https://developer.aliyun.com/article/2",
        "https://developer.aliyun.com/article/1",
    ]
    assert hits[1].source_name == "阿里云开发者社区" and hits[1].extra["publisher"] == "alibaba"
    assert (
        provider.search(SearchQuery(query="", options={"terms": [], "publishers": ["alibaba"]})) == []
    )  # no topic, no site search


def test_a_page_dated_only_in_its_address_takes_that_date():
    page = "<html><head><title>A post</title></head><body><main><p>" + "正文" * 300 + "</p></main></body></html>"

    def answer(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text=page, headers={"content-type": "text/html; charset=utf-8"})

    service = FetchService(httpx.Client(transport=httpx.MockTransport(answer)))
    read = service._page("https://tech.example.com/2026/9/10/a-post", 5000)
    assert read.published_at is not None and read.published_at.strftime("%Y-%m-%d") == "2026-09-10"


def test_the_sweep_moves_to_the_next_web_search_when_one_refuses():
    class Refusing(FixedWeb):
        name = "tavily"

        def search(self, query):
            self.queries.append(query)
            raise ProviderError("Tavily", "已超出套餐额度")

    refusing, answering = Refusing([]), FixedWeb(["https://mp.weixin.qq.com/official-agent"])
    provider = _wechat()
    provider.webs = [refusing, answering]
    hits = provider.search(SearchQuery(query="", options={"terms": ["agent"], "publishers": ["meituan"]}))
    assert [hit.url for hit in hits] == ["https://mp.weixin.qq.com/official-agent"]
    assert [query.query for query in answering.queries] == [
        "美团技术团队",
        "agent 美团技术团队",
        "agent 美团",
        "agent 美团",
    ]
    assert len(refusing.queries) == 4  # asked first every time, and refused every time
    # when every search refuses, the company's status says so; an empty result would read as "nothing new"
    provider.webs = [refusing]
    status: dict = {}
    hits = provider.search(
        SearchQuery(query="", options={"terms": ["agent"], "publishers": ["meituan"], "wechat_status": status})
    )
    assert hits == [] and status == {"meituan": {"ok": False, "count": 0, "error": "已超出套餐额度"}}

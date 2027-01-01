"""What the followed Chinese companies publish themselves, outside anything with a feed.

Two places are searched, both by topic, both through the web search:

* WeChat accounts. WeChat has no feed and no search of its own. A search for an account's name brings
  back its articles mixed with media writing about the company, so every result is opened and kept only
  when the account that posted it (or the account it reposts, "以下文章来源于…") is an official one.
  Search engines hold no date for these pages; the date is read from the page itself.
* The company's own site, or the part of its developer community that holds articles. The search is
  limited to that part, so a result is already where the company publishes.

A result is kept when it is on the scan's topic, whatever its age, or when it is new inside the scan's
time range, whatever it is about. A date range alone would drop nearly everything: the search returns
the pieces it knows best, most of them months or years old.

Which companies are followed, how to tell an official account and how to read a WeChat page are collect's;
the site ``mp.weixin.qq.com`` is registered under ``SITES`` and read from there."""

from __future__ import annotations

import html
import re
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from typing import Any
from urllib.parse import urlsplit

from app.base.registry import SITES, host_publisher
from app.base.search.base import ProviderError, SearchHit, SearchProvider, SearchQuery, relevance_terms
from app.base.utils import host_of, normalize_url, squash_ws

_DOMAIN = "mp.weixin.qq.com"
_HEAD_BYTES = 5_500_000  # the scripts that name the date move around; most pages end before this
_TITLE = re.compile(
    r'<meta[^>]+property="og:title"[^>]+content="([^"]*)"|<meta[^>]+content="([^"]*)"[^>]+property="og:title"'
)
_DESCRIPTION = re.compile(r'<meta[^>]+(?:property|name)="(?:og:description|description)"[^>]+content="([^"]*)"')
_REPOSTED_FROM = re.compile(r"以下文章来源于\s*([^<，,\s]+)")


def parse_head(markup: str) -> dict[str, Any]:
    """Title, account, date and summary of a WeChat article page, as far as the head of it tells."""
    title = _TITLE.search(markup)
    site = SITES.require(_DOMAIN)
    posted_by = site.page_account(markup)
    if not title or not posted_by:
        return {}  # a page that is not an article: a notice, a removed post or a check
    summary = _DESCRIPTION.search(markup)
    reposted = _REPOSTED_FROM.search(markup)
    reposted_from = squash_ws(reposted.group(1)) if reposted else ""
    return {
        "title": squash_ws(html.unescape(title.group(1) or title.group(2) or "")),
        "summary": squash_ws(html.unescape(summary.group(1)))[:4000] if summary else "",
        "account": posted_by,
        # An account reposting an official article is ranked with the official one; the text says so.
        "original_account": reposted_from
        if site.account_publisher(reposted_from) and not site.account_publisher(posted_by)
        else "",
        "published_at": site.page_date(markup),
    }


def _or_report(one: Callable[[Any], list[SearchHit]], status: dict[str, Any]) -> Callable[[Any], list[SearchHit]]:
    def run(publisher: Any) -> list[SearchHit]:
        try:
            return one(publisher)
        except ProviderError as exc:
            status[publisher.key] = {"ok": False, "count": 0, "error": exc.message}
            return []

    return run


class WechatProvider(SearchProvider):
    name = "wechat"
    label = "公众号与官网"
    kind = "wechat"
    notes = "按主题找腾讯、美团、阿里等公司官方公众号和自己网站上的文章，公众号逐篇核对发布账号"
    check_query = "美团技术团队"

    def __init__(self, http, webs: SearchProvider | list[SearchProvider] | None):
        super().__init__(http)
        # Searched in turn: the first one that answers is used, so a plan that runs out is not the end.
        if webs is None:
            self.webs = []
        else:
            self.webs = [webs] if isinstance(webs, SearchProvider) else list(webs)

    def is_configured(self) -> bool:
        return any(web.is_configured() for web in self.webs)

    def _search(self, query: SearchQuery) -> list[SearchHit]:
        """Ask every configured web search until one answers; the last refusal is what the caller sees."""
        error = ProviderError(self.label, "需要网页搜索（Tavily 或智谱 Web Search）")
        for web in self.webs:
            if not web.is_configured():
                continue
            try:
                return web.search(query)
            except ProviderError as exc:
                error = exc
        raise error

    def check(self) -> dict[str, Any]:
        try:
            hits = self._search(SearchQuery(query=self.check_query, max_results=2, domains=[_DOMAIN]))
        except ProviderError as exc:
            return {"ok": False, "error": exc.message}
        return {"ok": bool(hits), "count": len(hits), **({} if hits else {"error": "没有搜到公众号文章"})}

    def search(self, query: SearchQuery) -> list[SearchHit]:
        if not self.is_configured():
            raise ProviderError(self.label, "需要网页搜索（Tavily 或智谱 Web Search）")
        wanted = [key for key in (query.options.get("publishers") or []) if key] or None
        site = SITES.require(_DOMAIN)
        publishers = [p for p in site.swept() if wanted is None or p.key in wanted]
        terms = [term.lower() for term in (query.options.get("terms") or relevance_terms(query.query)) if term]
        topic = " ".join(term for term in terms if term.isascii() or len(term) <= 4)[:40]  # words, not a clause
        cutoff = query.cutoff()
        known = query.options.get("known") or (lambda keys: set())
        per_publisher = int(query.options.get("per_publisher", 10))
        status: dict[str, dict[str, Any]] = query.options.setdefault("wechat_status", {})

        def kept(hit: SearchHit) -> bool:
            on_topic = any(term in f"{hit.title} {hit.snippet}".lower() for term in terms)
            fresh = hit.published_at is not None and (cutoff is None or hit.published_at >= cutoff)
            return on_topic or fresh

        def one(publisher: Any) -> list[SearchHit]:
            links = self._account_links(publisher, topic, per_publisher)
            found = self._site_hits(publisher, topic, per_publisher)
            # What the knowledge base already holds is not opened again: the search returns the same
            # well-known articles on every scan, and a WeChat page here weighs several megabytes.
            keys = {normalize_url(link)[1] for link in [*(hit.url for hit in found), *links] if normalize_url(link)}
            stored = set(known(list(keys)) or ()) if keys else set()
            hits: list[SearchHit] = []
            for link in links:
                normalized = normalize_url(link)
                if not normalized or normalized[1] in stored:
                    continue
                try:
                    head = parse_head(self._head(link))
                except ProviderError:
                    continue
                if not self._is_official(head, publisher):
                    continue
                hit = self._hit(link, head, publisher)
                if kept(hit):
                    hits.append(hit)
            hits += [
                hit
                for hit in found
                if (normalized := normalize_url(hit.url)) and normalized[1] not in stored and kept(hit)
            ]
            hits.sort(key=lambda hit: hit.published_at or datetime.min, reverse=True)
            status[publisher.key] = {"ok": True, "count": len(hits), "found": len(links) + len(found)}
            return hits

        if not publishers:
            return []
        with ThreadPoolExecutor(max_workers=3) as pool:
            # A search that fails for one company is recorded against it; the others are still read.
            groups = list(pool.map(_or_report(one, status), publishers))
        return [hit for group in groups for hit in group]

    def _account_links(self, publisher: Any, topic: str, per_publisher: int) -> list[str]:
        links: list[str] = []
        for term in publisher.searches:
            # The account's name alone brings back what the search knows of the account, mostly its
            # best-known pieces. With the topic in front of it, it brings back that account's pieces
            # on the topic; a topic word on its own brings back media writing about the company.
            for text in [term] + ([f"{topic} {term}"] if topic else []):
                found = self._search(SearchQuery(query=text, max_results=per_publisher, domains=[_DOMAIN]))
                links += [hit.url for hit in found if hit.url.startswith("https://" + _DOMAIN + "/")]
        return list(dict.fromkeys(links))

    def _site_hits(self, publisher: Any, topic: str, per_publisher: int) -> list[SearchHit]:
        """The company's own site, by topic. Without a topic there is nothing to search it for.

        The search is limited to the site. Not every web search honours that, so when it brings back
        nothing on the site the same words are asked without a limit and the site's own pages are
        picked out by their address."""
        hits: list[SearchHit] = []
        for site in publisher.sites:
            if not topic:
                continue
            text = f"{topic} {site.word}"
            on_site = self._site_hits_in(
                self._search(SearchQuery(query=text, max_results=per_publisher, domains=[site.domain])), site
            )
            if not on_site:
                found = self._search(SearchQuery(query=text, max_results=per_publisher))
                on_site = self._site_hits_in([hit for hit in found if host_publisher(hit.url) == publisher.key], site)
            for hit in on_site:
                hit.source_name, hit.source_type, hit.provider = site.name, "blog", self.name
                for suffix in site.suffixes:  # the site's own name at the end of every title
                    if hit.title.endswith(suffix):
                        hit.title = squash_ws(hit.title[: -len(suffix)].rstrip(" |-｜_—"))
                hit.extra["publisher"] = publisher.key
                hits.append(hit)
        return list({hit.url: hit for hit in hits}.values())

    @staticmethod
    def _site_hits_in(found: list[SearchHit], site: Any) -> list[SearchHit]:
        return [
            hit
            for hit in found
            if host_of(hit.url) == site.domain.split("/", 1)[0] and urlsplit(hit.url).path.startswith(site.path)
        ]

    def _head(self, url: str) -> str:
        """The start of the page, as far as the account name and the date: about a tenth of an article."""
        with self.http.stream("GET", url, follow_redirects=True, headers={"Accept": "text/html,*/*;q=0.5"}) as response:
            if response.status_code >= 400:
                return ""
            site = SITES.require(_DOMAIN)
            buffer = b""
            for chunk in response.iter_bytes():
                buffer += chunk
                if site.page_complete(buffer.decode("utf-8", errors="ignore")) or len(buffer) >= _HEAD_BYTES:
                    break
        return buffer.decode("utf-8", errors="ignore")

    @staticmethod
    def _is_official(head: dict[str, Any], publisher: Any) -> bool:
        site = SITES.require(_DOMAIN)
        return bool(head) and publisher.key in (
            site.account_publisher(head["account"]),
            site.account_publisher(head["original_account"]),
        )

    def _hit(self, link: str, head: dict[str, Any], publisher: Any) -> SearchHit:
        return SearchHit(
            title=head["title"] or "微信公众号文章",
            url=link,
            snippet=head["summary"],
            source_name=head["original_account"] or head["account"],
            source_type="blog",
            published_at=head["published_at"],
            author=head["original_account"] or head["account"],
            provider=self.name,
            extra={"publisher": publisher.key, "account": head["account"]},
        )

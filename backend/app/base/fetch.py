"""Read a page and turn it into text the model and the reader can use.

Search results only carry snippets. Reading a page records how much was actually obtained,
so analysis and reports can say "based on the full text" or "based on the snippet only".
"""

from __future__ import annotations

import logging
import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Any
from urllib.parse import urljoin, urlsplit

import httpx
from bs4 import BeautifulSoup
from markdownify import markdownify as html_to_markdown

from app.base.registry import site_of
from app.base.search.arxiv import ArxivProvider, abstract_text
from app.base.search.base import ProviderError
from app.base.utils import date_in_link, host_of, is_safe_url, parse_date, squash_ws, truncate

logger = logging.getLogger(__name__)

_MAX_BYTES = 6_000_000
# Path prefixes of huggingface.co that are site pages; only <organisation>/<model> addresses hold a model card.
_HF_SITE_SECTIONS = {
    "blog",
    "papers",
    "spaces",
    "datasets",
    "models",
    "collections",
    "tasks",
    "search",
    "settings",
    "login",
    "join",
    "docs",
    "hub",
    "pricing",
    "enterprise",
    "legal",
    "open-source",
}
_REMOVE = [
    "script",
    "style",
    "noscript",
    "svg",
    "canvas",
    "iframe",
    "form",
    "nav",
    "header",
    "footer",
    "aside",
    "button",
    "input",
    "select",
    "textarea",
    "template",
    "dialog",
]
_JSON_LD_DATE = re.compile(r'"datePublished"\s*:\s*"([^"]{8,40})"')
_JSON_LD_AUTHOR = re.compile(r'"author"\s*:\s*(?:\[\s*)?\{[^{}]{0,200}?"name"\s*:\s*"([^"]{1,120})"')
# Text that only a screen reader announces ("opens in a new window" and the like) is chrome, not content.
_HIDDEN = re.compile(r"sr-only|visually-hidden|screen-reader", re.I)
_HAS_SCHEME = re.compile(r"^[a-zA-Z][a-zA-Z0-9+.-]*:")


@dataclass
class PageContent:
    url: str
    final_url: str = ""
    title: str = ""
    text: str = ""
    status: str = "ok"  # ok | partial | failed
    method: str = "html"
    format: str = "text"  # text | markdown
    error: str = ""
    published_at: datetime | None = None
    author: str | None = None
    fulltext: bool = False
    extra: dict[str, Any] | None = None

    @property
    def char_count(self) -> int:
        return len(self.text)


def extract_html(markup: str, base_url: str = "") -> tuple[str, str, datetime | None, str | None]:
    """Return ``(title, main text as Markdown, published_at, author)`` using structural heuristics only."""
    soup = BeautifulSoup(markup, "html.parser")
    title = soup.title.get_text(strip=True) if soup.title else ""
    if not title:
        og = soup.find("meta", attrs={"property": "og:title"})
        title = og.get("content", "") if og else ""
    if not title:
        h1 = soup.find("h1")
        title = h1.get_text(" ", strip=True) if h1 else ""
    published = None
    for attrs in (
        {"property": "article:published_time"},
        {"name": "parsely-pub-date"},
        {"name": "date"},
        {"name": "pubdate"},
        {"itemprop": "datePublished"},
    ):
        tag = soup.find("meta", attrs=attrs)
        if tag and tag.get("content"):
            published = parse_date(tag.get("content"))
            if published:
                break
    if published is None:
        match = _JSON_LD_DATE.search(markup)
        published = parse_date(match.group(1)) if match else None
    author = None
    tag = soup.find("meta", attrs={"name": "author"})
    if tag and tag.get("content"):
        author = squash_ws(tag.get("content")) or None
    if not author:
        match = _JSON_LD_AUTHOR.search(markup)
        author = match.group(1) if match else None

    body = soup.find(id="js_content")
    if body is not None:
        # A WeChat article. Its body is that one element; around it is the reader's own chrome.
        # The page carries the date only as a script variable and the author only as the account name;
        # how to read both is the site's to say (SITES).
        site = site_of(base_url, markup)
        if published is None:
            published = site.page_date(markup) if site else None
        if not author:
            author = (site.page_account(markup) if site else "") or None
        for element in body(_REMOVE):
            element.decompose()
        return squash_ws(title), _markdown(body, base_url), published, author

    for element in soup(_REMOVE):
        element.decompose()
    container = soup.find("article") or soup.find("main") or soup.find(attrs={"role": "main"}) or soup.body or soup
    text = _markdown(container, base_url)
    if len(text) < 400 and container is not soup.body:
        text = _markdown(soup.body or soup, base_url)
    return squash_ws(title), text, published, author


def _gone(element: Any) -> bool:
    """An element inside one removed a moment ago: since beautifulsoup4 4.13 its attributes are gone."""
    return getattr(element, "attrs", None) is None


def _markdown(container, base_url: str = "") -> str:
    """The page as Markdown. Plain text flattened every table into one cell per line and made a heading
    look like a paragraph: it read badly, and the model could no longer tell which number was whose."""
    for image in container.find_all("img"):
        if not str(image.get("alt") or "").strip():
            image.decompose()  # icons and avatars; a figure keeps its alt text
    for element in container.find_all(True):
        if _gone(element):  # the list was made before anything was removed, so it still holds what is gone
            continue
        if _HIDDEN.search(" ".join(element.get("class") or [])):
            element.decompose()
    for anchor in container.find_all(["a", "img"]):
        if _gone(anchor):
            continue
        attribute = "href" if anchor.name == "a" else "src"
        link = str(anchor.get(attribute) or "").strip()
        if not link:
            continue
        if link.startswith("#"):
            anchor.unwrap()  # an in-page anchor would otherwise change the app's own address
        elif base_url and not _HAS_SCHEME.match(link):
            anchor[attribute] = urljoin(base_url, link)
    text = html_to_markdown(
        str(container), heading_style="ATX", bullets="-", table_infer_header=True, escape_underscores=False
    )
    # Emphasis nested in emphasis comes out as long runs of asterisks. Keep bold, or bold and italic, and
    # drop the rest, which renders the same.
    text = re.sub(r"\*{5,}", "***", text)
    text = re.sub(r"\*{4}", "**", text)
    text = re.sub(r"[ \t]+\n", "\n", text)
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def clean_text(text: str, limit: int) -> str:
    text = re.sub(r"\n{3,}", "\n\n", text or "")
    return truncate(text.strip(), limit)


class FetchService:
    def __init__(
        self,
        http: httpx.Client,
        arxiv: ArxivProvider | None = None,
        github_token: str | None = None,
        resolver: Callable[..., list] | None = None,
    ):
        self.http = http
        self.arxiv = arxiv
        self.github_token = (github_token or "").strip()
        self.resolver = resolver

    def is_allowed(self, url: str) -> bool:
        return is_safe_url(url, self.resolver)

    def fetch(self, url: str, max_chars: int = 30000) -> PageContent:
        if not self.is_allowed(url):
            return PageContent(url=url, status="failed", method="blocked", error="拒绝读取非公开地址")
        host = host_of(url)
        try:
            if host == "arxiv.org":
                return self._arxiv(url, max_chars)
            if host == "github.com":
                return self._github(url, max_chars)
            if host == "huggingface.co":
                return self._huggingface(url, max_chars)
            return self._page(url, max_chars)
        except ProviderError as exc:
            return PageContent(url=url, status="failed", error=exc.message)
        except Exception as exc:  # unexpected markup or transport failure must not break a run
            logger.exception("fetch failed: %s", url)
            return PageContent(url=url, status="failed", error=f"读取失败（{exc.__class__.__name__}）")

    # -- transport -----------------------------------------------------------
    def _get(self, url: str, **kwargs: Any) -> httpx.Response:
        response = None
        for attempt in (1, 2):
            try:
                response = self.http.get(url, follow_redirects=True, **kwargs)
                break
            except httpx.ConnectError as exc:
                # A reset or refused connection is usually momentary on an unstable network: one more try.
                if attempt == 2:
                    raise ProviderError(host_of(url), f"无法连接（{exc.__class__.__name__}）") from exc
            except httpx.TimeoutException as exc:
                raise ProviderError(host_of(url), "请求超时") from exc
            except httpx.HTTPError as exc:
                raise ProviderError(host_of(url), f"无法连接（{exc.__class__.__name__}）") from exc
        if response.status_code >= 400:
            hint = {403: "站点拒绝访问", 404: "页面不存在", 429: "请求过于频繁", 401: "需要登录"}.get(
                response.status_code, f"返回 HTTP {response.status_code}"
            )
            raise ProviderError(host_of(url), hint)
        return response

    def _html(self, response: httpx.Response) -> str:
        return response.content[:_MAX_BYTES].decode(response.encoding or "utf-8", errors="replace")

    # -- generic pages -------------------------------------------------------
    def _page(self, url: str, max_chars: int) -> PageContent:
        response = self._get(url, headers={"Accept": "text/html,application/xhtml+xml,text/*;q=0.9,*/*;q=0.5"})
        content_type = response.headers.get("content-type", "").lower()
        page = PageContent(url=url, final_url=str(response.url))
        if "html" in content_type or "xml" in content_type:
            page.title, text, page.published_at, page.author = extract_html(self._html(response), str(response.url))
            if page.published_at is None:
                page.published_at = date_in_link(str(response.url))  # blogs that date only the address
            page.text = clean_text(text, max_chars)
            page.method, page.format = "html", "markdown"
        elif "pdf" in content_type:
            raise ProviderError(host_of(url), "这是 PDF 文件，暂不支持直接解析全文")
        else:
            page.text = clean_text(response.text, max_chars)
            page.method = "raw"
            page.title = host_of(url)
        page.fulltext = len(page.text) >= 800
        page.status = "ok" if page.fulltext else "partial"
        if not page.fulltext and not page.error:
            page.error = "只提取到很少的正文，页面可能需要登录、由脚本渲染或禁止抓取"
        return page

    # -- arXiv ---------------------------------------------------------------
    def _arxiv(self, url: str, max_chars: int) -> PageContent:
        match = re.search(r"(\d{4}\.\d{4,5}|[a-z][\w.-]+/\d{7})", urlsplit(url).path)
        arxiv_id = match.group(1) if match else None
        page = PageContent(
            url=url, final_url=f"https://arxiv.org/abs/{arxiv_id}" if arxiv_id else url, method="arxiv_abstract"
        )
        if arxiv_id and self.arxiv is not None:
            hits = {hit.extra.get("arxiv_id"): hit for hit in self.arxiv.lookup([arxiv_id])}
            hit = hits.get(arxiv_id)
            if hit:
                page.title, page.author, page.published_at = hit.title, hit.author, hit.published_at
                abstract = abstract_text(hit)
                page.extra = dict(hit.extra)
        if not page.title:
            response = self._get(f"https://arxiv.org/abs/{arxiv_id}")
            page.title, abstract, page.published_at, page.author = extract_html(self._html(response), str(response.url))
            page.format = "markdown"
        fulltext = ""
        if arxiv_id:
            try:
                response = self._get(f"https://arxiv.org/html/{arxiv_id}")
                _, body, _, _ = extract_html(self._html(response), str(response.url))
                if len(body) > 1500:
                    fulltext = clean_text(body, max_chars)
            except ProviderError:
                fulltext = ""  # most older papers have no HTML rendering; the abstract still stands
        if fulltext:
            page.method, page.fulltext, page.format = "arxiv_html", True, "markdown"
            page.text = clean_text(f"{abstract}\n\n## 正文\n\n{fulltext}", max_chars)
            page.status = "ok"
        else:
            page.text = clean_text(abstract, max_chars)
            page.status = "partial"
            page.error = "未获取到论文正文（仅摘要）"
        return page

    # -- GitHub --------------------------------------------------------------
    def _github(self, url: str, max_chars: int) -> PageContent:
        segments = [s for s in urlsplit(url).path.split("/") if s]
        if len(segments) not in (2, 4) or (len(segments) == 4 and segments[2] != "tree"):
            return self._page(url, max_chars)
        owner, repo = segments[0], segments[1]
        headers = {"Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28"}
        if self.github_token:
            headers["Authorization"] = f"Bearer {self.github_token}"
        try:
            meta = self._get(f"https://api.github.com/repos/{owner}/{repo}", headers=headers).json()
            readme = self._get(
                f"https://api.github.com/repos/{owner}/{repo}/readme",
                headers={**headers, "Accept": "application/vnd.github.raw+json"},
            ).text
        except ProviderError:
            return self._page(url, max_chars)  # rate limited: fall back to the public page
        facts = [f"Stars {meta.get('stargazers_count', 0)} · Forks {meta.get('forks_count', 0)}"]
        if meta.get("language"):
            facts.append(f"语言 {meta['language']}")
        if meta.get("license") and meta["license"].get("spdx_id") not in (None, "NOASSERTION"):
            facts.append(f"许可证 {meta['license']['spdx_id']}")
        pushed = parse_date(meta.get("pushed_at"))
        if pushed:
            facts.append(f"最近推送 {pushed:%Y-%m-%d}")
        body = (
            f"# {meta.get('full_name') or owner + '/' + repo}\n{meta.get('description') or ''}\n\n{' · '.join(facts)}\n"
        )
        topics = meta.get("topics") or []
        if topics:
            body += f"Topics: {', '.join(topics)}\n"
        page = PageContent(
            url=url,
            final_url=meta.get("html_url") or url,
            title=meta.get("full_name") or f"{owner}/{repo}",
            text=clean_text(body + "\n## README\n\n" + (readme if isinstance(readme, str) else ""), max_chars),
            method="github_readme",
            format="markdown",
            fulltext=bool(readme),
            status="ok" if readme else "partial",
            published_at=parse_date(meta.get("created_at")),
            extra={
                "stars": meta.get("stargazers_count"),
                "forks": meta.get("forks_count"),
                "language": meta.get("language"),
                "topics": topics[:10],
                "license": (meta.get("license") or {}).get("spdx_id"),
                "pushed_at": meta.get("pushed_at"),
            },
        )
        return page

    # -- Hugging Face --------------------------------------------------------
    def _huggingface(self, url: str, max_chars: int) -> PageContent:
        segments = [s for s in urlsplit(url).path.split("/") if s]
        if len(segments) != 2 or segments[0].lower() in _HF_SITE_SECTIONS:
            return self._page(url, max_chars)  # a blog post or site page, not an organisation/model address
        repo_id = "/".join(segments)
        meta = self._get(f"https://huggingface.co/api/models/{repo_id}").json()
        try:
            card = self._get(f"https://huggingface.co/{repo_id}/raw/main/README.md").text
        except ProviderError:
            card = ""
        title = meta.get("id") or repo_id
        facts = [
            f"Hugging Face 模型 · {meta.get('pipeline_tag') or ''} · ❤ {meta.get('likes', 0)}"
            f" · 下载 {meta.get('downloads', 0)}"
        ]
        page = PageContent(
            url=url,
            final_url=url,
            title=title,
            text=clean_text(
                f"# {title}\n" + " ".join(facts).replace("·  ·", "·") + "\n\n## Model Card\n\n" + card, max_chars
            ),
            method="hf_modelcard",
            format="markdown",
            fulltext=len(card) > 300,
            status="ok" if len(card) > 300 else "partial",
            published_at=parse_date(meta.get("createdAt")),
            extra={
                "likes": meta.get("likes"),
                "downloads": meta.get("downloads"),
                "pipeline_tag": meta.get("pipeline_tag"),
                "tags": (meta.get("tags") or [])[:10],
            },
        )
        return page

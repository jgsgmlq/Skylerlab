"""arXiv public API. No key needed; the service asks clients to wait ~3 s between requests."""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET

import httpx

from app.base.search.base import ProviderError, SearchHit, SearchProvider, SearchQuery, rank_by_relevance
from app.base.utils import clamp, parse_date, squash_ws

_NS = {"a": "http://www.w3.org/2005/Atom", "x": "http://arxiv.org/schemas/atom"}
_ID = re.compile(r"(\d{4}\.\d{4,5}|[a-z][\w.-]+/\d{7})(v\d+)?", re.I)
_CJK = re.compile(r"[\u4e00-\u9fff]")


def build_query(query: str) -> str:
    """Turn a free-text question into an arXiv ``all:`` expression (phrases are kept quoted)."""
    phrases = re.findall(r'"([^"]{2,80})"', query)
    remainder = re.sub(r'"[^"]+"', " ", query)
    terms = [t for t in re.split(r"[\s,，、;；]+", remainder) if len(t) >= 2 and not _CJK.search(t)]
    clauses = [f'all:"{phrase}"' for phrase in phrases] + [f"all:{term}" for term in terms[:5]]
    return " AND ".join(clauses) or 'all:"artificial intelligence"'


class ArxivProvider(SearchProvider):
    name = "arxiv"
    label = "arXiv"
    kind = "papers"
    notes = "论文预印本，免 Key；检索词需为英文"
    min_interval = 3.0
    endpoint = "https://export.arxiv.org/api/query"

    def __init__(self, http: httpx.Client):
        super().__init__(http)

    def is_configured(self) -> bool:
        return True

    def search(self, query: SearchQuery) -> list[SearchHit]:
        text = squash_ws(query.query)
        if not text:
            return []
        expression = build_query(text)
        # Newest-first ordering only helps if enough candidates are fetched before re-ranking.
        limit = 60 if query.time_range in ("day", "week") else 100
        hits = self._query(expression, limit, sort="submittedDate" if query.time_range else "relevance")
        if not hits and " AND " in expression:
            hits = self._query(expression.replace(" AND ", " OR "), limit, sort="relevance")
        cutoff = query.cutoff()
        if cutoff:
            hits = [h for h in hits if h.published_at is None or h.published_at >= cutoff]
            hits = rank_by_relevance(hits, text)
        return hits[: query.max_results]

    def lookup(self, arxiv_ids: list[str]) -> list[SearchHit]:
        """Metadata for known ids, used when reading a paper and when loading the sample set."""
        return (
            self._fetch({"id_list": ",".join(arxiv_ids), "max_results": int(clamp(len(arxiv_ids), 1, 100))})
            if arxiv_ids
            else []
        )

    def _query(self, expression: str, max_results: int, sort: str | None = None) -> list[SearchHit]:
        params: dict[str, object] = {
            "search_query": expression,
            "start": 0,
            "max_results": int(clamp(max_results, 1, 100)),
        }
        if sort:
            params.update(sortBy=sort, sortOrder="descending")
        return self._fetch(params)

    def _fetch(self, params: dict[str, object]) -> list[SearchHit]:
        self._throttle()
        response = self._request("GET", self.endpoint, params=params)
        if response.status_code in (429, 503):
            raise ProviderError(self.label, "请求过于频繁，被限流；请稍后再试")
        if response.status_code >= 400:
            raise ProviderError(self.label, f"返回 HTTP {response.status_code}")
        try:
            root = ET.fromstring(response.content)
        except ET.ParseError as exc:
            raise ProviderError(self.label, "返回了无法解析的数据") from exc
        hits = [self._hit(entry) for entry in root.findall("a:entry", _NS)]
        return [hit for hit in hits if hit]

    def _hit(self, entry: ET.Element) -> SearchHit | None:
        entry_id = (entry.findtext("a:id", default="", namespaces=_NS) or "").strip()
        match = _ID.search(entry_id)
        if not match:
            return None
        arxiv_id = match.group(1)
        title = squash_ws(entry.findtext("a:title", default="", namespaces=_NS))
        if not title or title.lower() == "error":
            return None
        authors = [squash_ws(a.findtext("a:name", default="", namespaces=_NS)) for a in entry.findall("a:author", _NS)]
        categories = [c.get("term", "") for c in entry.findall("a:category", _NS)]
        primary = entry.find("x:primary_category", _NS)
        published = parse_date(entry.findtext("a:published", default=None, namespaces=_NS))
        updated = parse_date(entry.findtext("a:updated", default=None, namespaces=_NS))
        author_text = ", ".join(a for a in authors[:3] if a) + (" 等" if len(authors) > 3 else "")
        return SearchHit(
            title=title,
            url=f"https://arxiv.org/abs/{arxiv_id}",
            snippet=squash_ws(entry.findtext("a:summary", default="", namespaces=_NS)),
            source_name="arXiv",
            source_type="paper",
            published_at=published,
            event_at=updated if updated and updated != published else None,
            author=author_text or None,
            lang="en",
            provider=self.name,
            extra={
                "arxiv_id": arxiv_id,
                "categories": categories[:8],
                "primary_category": primary.get("term") if primary is not None else None,
                "comment": squash_ws(entry.findtext("x:comment", default="", namespaces=_NS))[:300],
                "journal_ref": squash_ws(entry.findtext("x:journal_ref", default="", namespaces=_NS))[:200],
                "authors": authors[:12],
            },
        )


def abstract_text(hit: SearchHit) -> str:
    """The reproducible part of a paper when only metadata could be fetched."""
    parts = [f"标题：{hit.title}"]
    if hit.author:
        parts.append(f"作者：{hit.author}")
    if hit.published_at:
        parts.append(f"发布时间：{hit.published_at:%Y-%m-%d}")
    if hit.extra.get("primary_category"):
        parts.append(f"分类：{hit.extra.get('primary_category')}")
    parts.append(f"摘要：{hit.snippet}")
    return "\n".join(parts)

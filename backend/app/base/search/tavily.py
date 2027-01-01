"""Tavily web search (API key). General web and news, with optional domain targeting."""

from __future__ import annotations

import httpx

from app.base.search.base import SearchHit, SearchProvider, SearchQuery
from app.base.utils import clamp, host_of, parse_date, squash_ws

# The plan behind a key is exhausted, not allowed or busy: another key may still work. Anything else
# (a timeout, a broken reply) says nothing about the key and is reported at once.
_REFUSED = {401, 403, 429, 432, 433}


class TavilyProvider(SearchProvider):
    name = "tavily"
    label = "Tavily"
    kind = "web"
    requires_key = True
    notes = "通用网页搜索，可按域名定向到 Reddit、X、知乎等站点"
    check_query = "AI agent"
    endpoint = "https://api.tavily.com/search"

    def __init__(self, http: httpx.Client, api_key: str | None, fallback_key: str | None = None):
        super().__init__(http)
        # Keys are tried in turn: a second one on another plan carries the search when the first runs out.
        self.keys = [key for key in ((api_key or "").strip(), (fallback_key or "").strip()) if key]

    def is_configured(self) -> bool:
        return bool(self.keys)

    def search(self, query: SearchQuery) -> list[SearchHit]:
        body: dict[str, object] = {
            "query": squash_ws(query.query)[:400],
            "max_results": int(clamp(query.max_results, 1, 20)),
            "search_depth": "basic",
            "include_published_date": True,
            "include_domains": [d for d in (query.domains or []) if d][:300],
        }
        if query.time_range:
            body["time_range"] = query.time_range
        if query.topic == "news":
            body["topic"] = "news"
        response = None
        for index, key in enumerate(self.keys):  # a refused key gives way to the next one
            response = self._request("POST", self.endpoint, json=body, headers={"Authorization": f"Bearer {key}"})
            if response.status_code not in _REFUSED or index == len(self.keys) - 1:
                break
        data = self._json(
            response, {401: "API Key 无效或缺失", 432: "已超出套餐额度", 433: "已超出按量额度", 429: "请求过于频繁"}
        )
        hits: list[SearchHit] = []
        for item in data.get("results") or []:
            url = item.get("url") or ""
            if not url:
                continue
            hits.append(
                SearchHit(
                    title=squash_ws(item.get("title") or ""),
                    url=url,
                    snippet=squash_ws(item.get("content") or item.get("raw_content") or "")[:4000],
                    source_name=host_of(url),
                    source_type="news" if query.topic == "news" else "web",
                    published_at=parse_date(item.get("published_date")),
                    provider=self.name,
                    extra={"score": item.get("score")},
                )
            )
        return hits

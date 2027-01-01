"""Hacker News through the public Algolia search API. No key needed.

A hit usually points at an external article. The item is that article; the discussion is
recorded as a mention and its points and comment counts serve as popularity signals.
"""

from __future__ import annotations

import httpx

from app.base.search.base import SearchHit, SearchProvider, SearchQuery, on_topic
from app.base.utils import clamp, host_of, parse_date, squash_ws, strip_html


class HackerNewsProvider(SearchProvider):
    name = "hackernews"
    label = "Hacker News"
    kind = "community"
    notes = "技术社区讨论，提供热度信号，免 Key；检索词需为英文"
    check_query = "LLM"
    endpoint = "https://hn.algolia.com/api/v1/search"

    def __init__(self, http: httpx.Client):
        super().__init__(http)

    def is_configured(self) -> bool:
        return True

    def search(self, query: SearchQuery) -> list[SearchHit]:
        text = squash_ws(query.query)[:200]
        if not text:
            return []
        filters = ["points>=3"]
        cutoff = query.cutoff()
        if cutoff:
            filters.append(f"created_at_i>{int(cutoff.timestamp())}")
        response = self._request(
            "GET",
            self.endpoint,
            params={
                "query": text,
                "tags": "story",
                "hitsPerPage": int(clamp(query.max_results, 1, 50)),
                "numericFilters": ",".join(filters),
            },
        )
        data = self._json(response)
        hits: list[SearchHit] = []
        for hit in data.get("hits") or []:
            object_id = hit.get("objectID") or ""
            discussion = f"https://news.ycombinator.com/item?id={object_id}"
            url = hit.get("url") or discussion
            points, comments = hit.get("points") or 0, hit.get("num_comments") or 0
            external = url != discussion
            body = strip_html(hit.get("story_text") or "")
            title = hit.get("title") or url
            # Algolia's fuzzy matching returns "air purifiers" for "AI"; keep whole-word matches only.
            if not on_topic(f"{title} {body}", text):
                continue
            hits.append(
                SearchHit(
                    title=title,
                    url=url,
                    snippet=squash_ws(f"HN 讨论：{points} 分，{comments} 条评论。" + body)[:1500],
                    source_name=host_of(url) if external else "Hacker News",
                    source_type="web" if external else "community",
                    published_at=parse_date(hit.get("created_at")),
                    author=hit.get("author"),
                    provider=self.name,
                    extra={
                        "points": points,
                        "num_comments": comments,
                        "hn_url": discussion,
                        "found_via": "Hacker News",
                    },
                )
            )
        return hits

"""Hugging Face Hub: model search and the paper index. No key needed."""

from __future__ import annotations

import re
from typing import Any

import httpx

from app.base.search.base import ProviderError, SearchHit, SearchProvider, SearchQuery, response_detail
from app.base.utils import clamp, parse_date, squash_ws

# Community re-uploads are not model releases; quantisations are kept, after the original weights.
_DERIVATIVE = re.compile(
    r"uncensored|heretic|abliterated|nsfw|jailbreak|roleplay|cold[- ]?fusion|turbo|porn|erotic|lewd"
    r"|\blora\b|unbound|[-_]fix(ed)?\b|\bmerge[sd]?\b",
    re.IGNORECASE,
)
_QUANTIZED = re.compile(r"gguf|\bawq\b|\bgptq\b|\bmlx\b|\bfp8\b|\bint[48]\b|\d+\s?bit\b", re.IGNORECASE)


class HuggingFaceProvider(SearchProvider):
    name = "huggingface"
    label = "Hugging Face"
    kind = "models"
    notes = "模型与论文索引，免 Key；检索词需为英文"
    check_query = "llm agent"
    base = "https://huggingface.co/api"

    def __init__(self, http: httpx.Client):
        super().__init__(http)

    def is_configured(self) -> bool:
        return True

    def search(self, query: SearchQuery) -> list[SearchHit]:
        if query.options.get("hf_scope") == "papers":
            return self._papers(query)
        return self._models(query)

    def _models(self, query: SearchQuery) -> list[SearchHit]:
        text = squash_ws(query.query)[:200]
        if not text:
            return []
        cutoff = query.cutoff()
        # The trending score decides the order; the chosen time range still decides what counts as new,
        # so a wider candidate list is fetched and cut down to models created inside the window.
        data = self._get(
            f"{self.base}/models",
            {
                "search": text,
                "limit": 50 if cutoff else int(clamp(query.max_results * 3, 1, 50)),
                "sort": "trendingScore",
                "direction": "-1",
            },
        )
        on_name: list[SearchHit] = []  # the query occurs in the model's own name
        off_name: list[SearchHit] = []  # only in the organisation name
        for item in data if isinstance(data, list) else []:
            repo_id = item.get("id") or item.get("modelId")
            created = parse_date(item.get("createdAt"))
            if not repo_id or _DERIVATIVE.search(repo_id):
                continue
            likes, downloads = item.get("likes") or 0, item.get("downloads") or 0
            hit = SearchHit(
                title=repo_id,
                url=f"https://huggingface.co/{repo_id}",
                snippet=f"Hugging Face 模型 · {item.get('pipeline_tag') or ''} · ❤ {likes} · 下载 {downloads}".replace(
                    "·  ·", "·"
                ),
                source_name="Hugging Face",
                source_type="model",
                published_at=created,
                event_at=parse_date(item.get("lastModified")),
                author=repo_id.split("/")[0] if "/" in repo_id else None,
                lang="en",
                provider=self.name,
                extra={
                    "likes": likes,
                    "downloads": downloads,
                    "pipeline_tag": item.get("pipeline_tag"),
                    "tags": (item.get("tags") or [])[:8],
                },
            )
            (on_name if text.lower() in repo_id.rsplit("/", 1)[-1].lower() else off_name).append(hit)

        def inside_window(hit: SearchHit) -> bool:
            return not (cutoff and hit.published_at and hit.published_at < cutoff)

        hits = [hit for hit in on_name if inside_window(hit)]
        if not hits:
            hits = [hit for hit in off_name if inside_window(hit)]
        # Original releases before community quantisations; the trending order is kept otherwise.
        ordered = [hit for hit in hits if not _QUANTIZED.search(hit.title)] + [
            hit for hit in hits if _QUANTIZED.search(hit.title)
        ]
        return ordered[: query.max_results]

    def _papers(self, query: SearchQuery) -> list[SearchHit]:
        text = squash_ws(query.query)[:200]
        if text:
            data = self._get(f"{self.base}/papers/search", {"q": text})
        else:
            data = self._get(f"{self.base}/daily_papers", {"limit": int(clamp(query.max_results, 1, 50))})
        cutoff = query.cutoff()
        hits: list[SearchHit] = []
        for row in (data if isinstance(data, list) else [])[: query.max_results * 4]:
            paper = row.get("paper") or row
            paper_id = paper.get("id")
            title = squash_ws(paper.get("title") or "")
            published = parse_date(paper.get("publishedAt"))
            if not paper_id or not title or (cutoff and published and published < cutoff):
                continue
            authors = [a.get("name") for a in paper.get("authors") or [] if a.get("name")]
            hits.append(
                SearchHit(
                    title=title,
                    url=f"https://arxiv.org/abs/{paper_id}",  # same key as the arXiv hit, so both merge
                    snippet=squash_ws(paper.get("summary") or ""),
                    source_name="Hugging Face Papers",
                    source_type="paper",
                    published_at=published,
                    author=", ".join(authors[:3]) + (" 等" if len(authors) > 3 else ""),
                    lang="en",
                    provider=self.name,
                    extra={
                        "arxiv_id": paper_id,
                        "upvotes": paper.get("upvotes") or 0,
                        "num_models": row.get("numModels"),
                        "num_spaces": row.get("numSpaces"),
                        "hf_url": f"https://huggingface.co/papers/{paper_id}",
                    },
                )
            )
        return hits[: query.max_results]

    def _get(self, url: str, params: dict[str, Any]) -> Any:
        response = self._request("GET", url, params=params)
        if response.status_code >= 400:
            raise ProviderError(self.label, f"返回 HTTP {response.status_code}（{response_detail(response)}）")
        return response.json()

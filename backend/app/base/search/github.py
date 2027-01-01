"""GitHub repository search. Works without a token (10 searches/minute); a token raises the limit."""

from __future__ import annotations

import re

import httpx

from app.base.search.base import ProviderError, SearchHit, SearchProvider, SearchQuery
from app.base.utils import clamp, parse_date, squash_ws

_CJK = re.compile(r"[\u4e00-\u9fff]")


class GitHubProvider(SearchProvider):
    name = "github"
    label = "GitHub"
    kind = "code"
    notes = "开源项目检索，免 Key（未配置 Token 时限流较严）；检索词需为英文"
    check_query = "llm agent"
    endpoint = "https://api.github.com/search/repositories"

    def __init__(self, http: httpx.Client, token: str | None = None):
        super().__init__(http)
        self.token = (token or "").strip()

    def is_configured(self) -> bool:
        return True

    def search(self, query: SearchQuery) -> list[SearchHit]:
        terms = " ".join(re.split(r"\s+", squash_ws(query.query)))[:200]
        if not terms or _CJK.search(terms):
            raise ProviderError(self.label, "检索词需要是英文")
        qualified = f"{terms} in:name,description"
        cutoff = query.cutoff()
        if cutoff:
            if query.options.get("github_mode", "new") == "new":
                # Repositories created inside the window, by stars: the fastest-growing new projects.
                qualified += f" created:>={cutoff:%Y-%m-%d}"
            else:
                qualified += f" pushed:>={cutoff:%Y-%m-%d}"
        headers = {"Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28"}
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        response = self._request(
            "GET",
            self.endpoint,
            params={"q": qualified, "sort": "stars", "order": "desc", "per_page": int(clamp(query.max_results, 1, 30))},
            headers=headers,
        )
        if response.status_code in (403, 429) and "rate limit" in response.text.lower():
            raise ProviderError(
                self.label, "触发 API 限流（未配置 Token 时每分钟只能搜索 10 次）；可在 .env 设置 GITHUB_TOKEN"
            )
        if response.status_code == 422:
            raise ProviderError(self.label, "查询条件无效，请换一组英文关键词")
        data = self._json(response, {401: "GITHUB_TOKEN 无效", 403: "请求被拒绝"})
        hits: list[SearchHit] = []
        for item in data.get("items") or []:
            url = item.get("html_url") or ""
            if not url:
                continue
            hits.append(
                SearchHit(
                    title=item.get("full_name") or url,
                    url=url,
                    snippet=item.get("description") or "",
                    source_name="GitHub",
                    source_type="repo",
                    published_at=parse_date(item.get("created_at")),
                    event_at=parse_date(item.get("pushed_at")),
                    author=(item.get("owner") or {}).get("login"),
                    lang="en",
                    provider=self.name,
                    extra={
                        "stars": item.get("stargazers_count"),
                        "forks": item.get("forks_count"),
                        "language": item.get("language"),
                        "topics": (item.get("topics") or [])[:10],
                        "license": (item.get("license") or {}).get("spdx_id"),
                        "open_issues": item.get("open_issues_count"),
                    },
                )
            )
        return hits

from __future__ import annotations

import json

import httpx
import pytest

from app.base.search.arxiv import ArxivProvider, build_query
from app.base.search.base import ProviderError, SearchHit, SearchProvider, SearchQuery, on_topic
from app.base.search.github import GitHubProvider
from app.base.search.hackernews import HackerNewsProvider
from app.base.search.huggingface import HuggingFaceProvider
from app.base.search.rss import FeedProvider
from app.base.search.service import SearchService
from app.base.search.tavily import TavilyProvider
from app.base.search.zhipu import ZhipuSearchProvider
from app.base.utils import utcnow
from tests.fixtures import MockWeb


def _iso() -> str:
    return utcnow().strftime("%Y-%m-%dT%H:%M:%S.000Z")


def test_arxiv_query_builder_keeps_phrases_and_drops_chinese():
    assert build_query('agent "long-term memory" 记忆') == 'all:"long-term memory" AND all:agent'


def test_arxiv_filters_by_time_and_ranks_by_relevance(web: MockWeb):
    provider = ArxivProvider(web.client())
    provider.min_interval = 0
    hits = provider.search(SearchQuery(query="agent memory", max_results=5, time_range="week"))
    assert [hit.url for hit in hits] == [
        "https://arxiv.org/abs/2401.00001",
        "https://arxiv.org/abs/2401.00002",
    ], "the 400-day-old paper is outside the window"
    first = hits[0]
    assert first.title == "Agent Memory with Episodic Recall"
    assert first.source_type == "paper" and first.author.startswith("A. Author") and first.author.endswith("等")
    assert first.extra["primary_category"] == "cs.AI" and first.extra["arxiv_id"] == "2401.00001"
    assert "episodic memory architecture" in first.snippet


def test_arxiv_lookup_by_id(web: MockWeb):
    provider = ArxivProvider(web.client())
    provider.min_interval = 0
    hits = {hit.extra["arxiv_id"]: hit for hit in provider.lookup(["2401.00002"])}
    assert hits["2401.00002"].title == "A Benchmark for Long-Horizon Agents"
    assert "2401.00001" in hits and "2301.00003" in hits  # the mock returns the whole feed; ids are still extracted


def test_arxiv_rate_limit_becomes_a_readable_error(web: MockWeb):
    original = web.handler

    def handler(request):
        original(request)
        import httpx

        return httpx.Response(429, text="slow down")

    import httpx

    provider = ArxivProvider(httpx.Client(transport=httpx.MockTransport(handler)))
    provider.min_interval = 0
    with pytest.raises(ProviderError, match="限流"):
        provider.search(SearchQuery(query="agent"))


def test_github_new_mode_and_token(web: MockWeb):
    provider = GitHubProvider(web.client(), token="gh-token")
    hits = provider.search(SearchQuery(query="agent memory", max_results=3, time_range="week"))
    request = web.sent("api.github.com")[0]
    assert "created:>=" in request.url.params["q"] and "in:name,description" in request.url.params["q"]
    assert request.headers["authorization"] == "Bearer gh-token"
    assert hits[0].extra["stars"] == 1200 and hits[0].source_type == "repo" and hits[0].event_at is not None


def test_github_top_mode_and_cjk_rejection(web: MockWeb):
    provider = GitHubProvider(web.client())
    provider.search(SearchQuery(query="agent memory", time_range="week", options={"github_mode": "top"}))
    assert "pushed:>=" in web.sent("api.github.com")[-1].url.params["q"]
    with pytest.raises(ProviderError, match="英文"):
        provider.search(SearchQuery(query="智能体记忆"))


def test_huggingface_models_and_papers(web: MockWeb):
    provider = HuggingFaceProvider(web.client())
    models = provider.search(SearchQuery(query="agent memory", max_results=3))
    assert models[0].url == "https://huggingface.co/acme/agent-mem" and models[0].extra["likes"] == 50
    papers = provider.search(SearchQuery(query="agent memory", max_results=3, options={"hf_scope": "papers"}))
    assert papers[0].url == "https://arxiv.org/abs/2401.00001" and papers[0].extra["upvotes"] == 40


def test_hackernews_records_discussion_signals(web: MockWeb):
    hits = HackerNewsProvider(web.client()).search(SearchQuery(query="agent memory", max_results=5, time_range="week"))
    external, ask = hits
    assert external.url.startswith("https://blog.example.com/agent-memory") and external.source_type == "web"
    assert external.extra["points"] == 300 and "300 分" in external.snippet
    assert ask.source_type == "community" and ask.url.startswith("https://news.ycombinator.com/item")


def test_on_topic_requires_whole_words_and_keeps_acronym_case():
    # Algolia's fuzzy search returns "air purifiers" for "AI" and "chairman" for "AI" inside a word.
    assert on_topic("After Oakland installed classroom air purifiers, kids missed less school", "AI") is False
    assert on_topic("US govt and frontier AI labs plotting to kill off open-weight models?", "AI") is True
    assert on_topic("Google AI Ultra plan in eligible coding agents", "coding agent") is True  # a plural still matches
    assert on_topic("Show HN: A local LLM for notes", "LLM agent") is False  # every content word must appear
    assert on_topic("anything at all", "the a of") is True  # nothing to check


def test_hackernews_drops_fuzzy_false_positives(web: MockWeb):
    web.data["hn"] = json.dumps(
        {
            "hits": [
                {
                    "title": "After Oakland installed classroom air purifiers",
                    "url": "https://oakland.example.com/a",
                    "points": 743,
                    "objectID": "1",
                },
                {
                    "title": "Why are we taking AI executives seriously?",
                    "url": "https://news.example.com/b",
                    "points": 852,
                    "objectID": "2",
                },
            ]
        }
    )
    hits = HackerNewsProvider(web.client()).search(SearchQuery(query="AI", max_results=5, time_range="week"))
    assert [hit.extra["points"] for hit in hits] == [852]


def test_huggingface_models_respect_the_time_window(web: MockWeb):
    import httpx

    models = [
        {"id": "meta-llama/Llama-3.1-8B-Instruct", "likes": 8384, "createdAt": "2024-07-18T00:00:00.000Z"},
        *[{"id": f"acme/model-{i}-new", "likes": 10 + i, "createdAt": _iso()} for i in range(3)],
    ]

    def handler(request: httpx.Request) -> httpx.Response:  # like the hub: only rows containing the search term
        web.requests.append(request)
        term = request.url.params.get("search", "").lower()
        return httpx.Response(200, json=[row for row in models if term in row["id"].lower()])

    provider = HuggingFaceProvider(httpx.Client(transport=httpx.MockTransport(handler)))
    # Still trending, but not created inside the window the user asked for: a week's scan does not list it.
    assert provider.search(SearchQuery(query="Llama", max_results=8, time_range="week")) == []
    week = [hit.title for hit in provider.search(SearchQuery(query="model", max_results=8, time_range="week"))]
    assert week == ["acme/model-0-new", "acme/model-1-new", "acme/model-2-new"]  # the hub's trending order
    evergreen = [hit.title for hit in provider.search(SearchQuery(query="Llama", max_results=8))]
    assert evergreen == ["meta-llama/Llama-3.1-8B-Instruct"]


def test_huggingface_keeps_original_releases_ahead_of_derivatives(web: MockWeb):
    web.data["hf_models"] = json.dumps(
        [
            {
                "id": "llmfan46/gemma-4-uncensored-heretic-GGUF",
                "likes": 405,
                "createdAt": _iso(),
            },  # matched "LLM" in the user name
            {"id": "unsloth/Qwen4-35B-A3B-GGUF", "likes": 3803, "createdAt": _iso()},
            {"id": "someone/Qwen4-35B-A3B-Uncensored", "likes": 3527, "createdAt": _iso()},
            {"id": "Qwen/Qwen4-35B-A3B", "likes": 9431, "createdAt": _iso()},
            {"id": "llmfan46/other-model", "likes": 9, "createdAt": _iso()},
        ]
    )
    hits = HuggingFaceProvider(web.client()).search(SearchQuery(query="Qwen", max_results=5))
    assert [hit.title for hit in hits] == ["Qwen/Qwen4-35B-A3B", "unsloth/Qwen4-35B-A3B-GGUF"]
    # no model *name* contains "LLM": the matches on the organisation are kept rather than returning nothing,
    # still without the derivative re-upload and with the original weights before the quantisation
    by_likes = [
        hit.extra["likes"] for hit in HuggingFaceProvider(web.client()).search(SearchQuery(query="LLM", max_results=5))
    ]
    assert by_likes == [9431, 9, 3803]


def test_feed_provider_filters_by_window_and_reports_status(web: MockWeb):
    status: dict = {}
    feeds = [
        {"id": "f1", "url": "https://blog.example.com/feed.xml", "name": "Example AI Blog"},
        {"id": "f2", "url": "https://missing.example.com/feed.xml", "name": "Broken"},
    ]
    query = SearchQuery(query="model", time_range="month", options={"feeds": feeds, "feed_status": status})
    hits = FeedProvider(web.client()).search(query)
    assert [hit.title for hit in hits] == ["Introducing Example Model 3"]
    assert hits[0].source_type == "blog" and hits[0].published_at is not None and "<p>" not in hits[0].snippet
    assert status["f1"]["ok"] is True and status["f1"]["count"] == 1
    assert status["f2"]["ok"] is False and "404" in status["f2"]["error"]


def test_a_feed_that_moved_names_its_new_address():
    def answer(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(301, headers={"location": "https://latent.space/feed"}, text="<html>moved</html>")

    provider = FeedProvider(httpx.Client(transport=httpx.MockTransport(answer)))
    with pytest.raises(ProviderError) as caught:
        provider.fetch_feed("https://www.latent.space/feed")
    assert "https://latent.space/feed" in caught.value.message  # the address has to be updated, not the parser


def test_web_search_providers_send_the_documented_request(web: MockWeb):
    tavily = TavilyProvider(web.client(), "tvly-key")
    hits = tavily.search(SearchQuery(query="agent memory", max_results=3, time_range="week", domains=["reddit.com"]))
    request = web.sent("api.tavily.com")[0]
    body = json.loads(request.content)
    assert request.headers["authorization"] == "Bearer tvly-key"
    assert body["time_range"] == "week" and body["include_domains"] == ["reddit.com"] and body["max_results"] == 3
    assert hits[0].published_at is not None and hits[1].published_at is None

    # the Coding Plan search service: a session is opened once, then the tool is called by its real name
    zhipu = ZhipuSearchProvider(web.client(), "zp-key")
    hits = zhipu.search(SearchQuery(query="智能体记忆", max_results=3, time_range="week"))
    sent = web.sent("open.bigmodel.cn")
    assert [json.loads(r.content)["method"] for r in sent] == ["initialize", "notifications/initialized", "tools/call"]
    assert sent[1].headers["mcp-session-id"] == "s-1" and sent[0].headers["authorization"] == "Bearer zp-key"
    body = json.loads(sent[2].content)["params"]
    assert body["name"] == "web_search_prime" and body["arguments"]["search_recency_filter"] == "oneWeek"
    assert hits[0].url == "https://zhuanlan.example.com/p/1" and hits[0].source_name == "示例专栏"
    zhipu.search(SearchQuery(query="再搜一次"))  # the session is reused
    assert len(web.sent("open.bigmodel.cn")) == 4


def test_a_tavily_key_whose_plan_is_exhausted_gives_way_to_the_next(web: MockWeb):
    both = TavilyProvider(web.client(), "tvly-spent", "tvly-next")
    assert both.search(SearchQuery(query="agent memory", max_results=3))
    assert [request.headers["authorization"] for request in web.sent("api.tavily.com")] == [
        "Bearer tvly-spent",
        "Bearer tvly-next",
    ]
    web.sent("api.tavily.com").clear()
    both.search(SearchQuery(query="agent memory", max_results=3))  # asked in the same order every time
    assert [request.headers["authorization"] for request in web.sent("api.tavily.com")][0] == "Bearer tvly-spent"
    with pytest.raises(ProviderError, match="套餐额度"):
        TavilyProvider(web.client(), "tvly-spent").search(SearchQuery(query="agent memory", max_results=3))


def test_provider_without_key_reports_itself_unconfigured(web: MockWeb):
    assert TavilyProvider(web.client(), None).is_configured() is False
    assert ZhipuSearchProvider(web.client(), "", "search_std").is_configured() is False


def test_service_runs_a_group_and_isolates_failures():
    class Broken(SearchProvider):
        name, label, kind = "tavily", "Tavily", "web"

        def is_configured(self):
            return True

        def search(self, query):
            raise ProviderError(self.label, "挂了")

    class Fine(SearchProvider):
        name, label, kind = "zhipu_search", "Zhipu", "web"

        def is_configured(self):
            return True

        def search(self, query):
            return [SearchHit(title="t", url="https://a.example.com/1")]

    service = SearchService([Broken(None), Fine(None)])
    result = service.search_multi("web", SearchQuery(query="x"))
    assert [hit.title for hit in result.hits] == ["t"]
    assert result.status["tavily"] == {"ok": False, "count": 0, "error": "Tavily：挂了"}
    assert result.status["zhipu_search"]["ok"] is True
    assert result.errors == ""  # one source answered: the other being down is the fallback working

    class AlsoBroken(Broken):
        name, label = "zhipu_search", "Zhipu"

    both_down = SearchService([Broken(None), AlsoBroken(None)])  # two refusals and no answer
    assert (
        both_down.search_multi("web", SearchQuery(query="x")).errors
        == "tavily：Tavily：挂了；zhipu_search：Zhipu：挂了"
    )
    assert service.health["tavily"]["last_error"] == "Tavily：挂了"
    assert service.groups() == {
        "web": ["tavily", "zhipu_search"],
        "papers": [],
        "code": [],
        "models": [],
        "community": [],
        "feeds": [],
        "wechat": [],
    }


def test_service_leaves_huggingface_scope_to_the_caller():
    class Scope(SearchProvider):
        name, label, kind = "huggingface", "Hugging Face", "models"
        seen = []

        def is_configured(self):
            return True

        def search(self, query):
            Scope.seen.append(query.options.get("hf_scope"))
            return []

    SearchService([Scope(None)]).search_multi("papers", SearchQuery(query="x"))
    assert Scope.seen == ["papers"]

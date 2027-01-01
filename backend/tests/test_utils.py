from __future__ import annotations

import pytest

from app.base.llm.json_utils import extract_json
from app.base.search.base import normalize_time_range, rank_by_relevance, relevance_terms
from app.base.search.rss import _struct_time
from app.base.utils import clamp, normalize_url, parse_date, similarity, title_key


@pytest.mark.parametrize(
    ("url", "canonical", "key"),
    [
        ("https://arxiv.org/pdf/2401.12345v2", "https://arxiv.org/abs/2401.12345", "arxiv:2401.12345"),
        ("http://arxiv.org/abs/2401.12345", "https://arxiv.org/abs/2401.12345", "arxiv:2401.12345"),
        ("https://huggingface.co/papers/2401.12345", "https://arxiv.org/abs/2401.12345", "arxiv:2401.12345"),
        ("https://doi.org/10.48550/arXiv.2401.12345", "https://arxiv.org/abs/2401.12345", "arxiv:2401.12345"),
        ("https://www.GitHub.com/Acme/Repo.git/", "https://github.com/acme/Repo", "https://github.com/acme/Repo"),
        ("https://github.com/acme/Repo/tree/main", "https://github.com/acme/Repo", "https://github.com/acme/Repo"),
        (
            "https://blog.example.com/a/?utm_source=x&id=3&b=2&a=1#frag",
            "https://blog.example.com/a/?a=1&b=2&id=3",
            "https://blog.example.com/a/?a=1&b=2&id=3",
        ),
        (
            "https://www.reddit.com/r/ml/comments/abc/x/?utm_source=hi",
            "https://reddit.com/r/ml/comments/abc/x/",
            "https://reddit.com/r/ml/comments/abc/x/",
        ),
        ("https://twitter.com/user/status/123?s=20", "https://x.com/user/status/123", "https://x.com/user/status/123"),
        ("blog.example.com/no-scheme", "https://blog.example.com/no-scheme", "https://blog.example.com/no-scheme"),
        ("https://www.youtube.com/watch?v=abc&t=3", "https://www.youtube.com/watch?v=abc", "youtube:abc"),
        ("https://youtu.be/abc", "https://www.youtube.com/watch?v=abc", "youtube:abc"),
    ],
)
def test_urls_that_name_the_same_document_share_a_key(url, canonical, key):
    assert normalize_url(url) == (canonical, key)


@pytest.mark.parametrize("url", ["mailto:a@b.c", "javascript:alert(1)", "ftp://x/y", "https://", ""])
def test_non_web_urls_are_rejected(url):
    assert normalize_url(url) is None


def test_parse_date_accepts_common_formats_and_rejects_implausible_ones():
    assert parse_date("Tue, 11 Mar 2025 17:00:00 GMT") is not None
    assert parse_date("2026-01-02T03:04:05Z") is not None
    assert parse_date("2025年03月04日 09:30") is not None
    assert parse_date(1_700_000_000) is not None
    assert parse_date("2099-01-01") is None
    assert parse_date("1980-01-01") is None
    assert parse_date("not a date") is None


def test_helpers():
    assert clamp("7", 1, 5) == 5.0
    assert clamp(None, 1, 5, 3) == 3.0
    assert title_key("ReAct: Synergizing  Reasoning & Acting!") == "reactsynergizingreasoningacting"
    assert similarity("agent memory", "Agent Memory!") > 0.9
    assert similarity("agent memory", "gpu kernels") == 0.0
    assert normalize_time_range("oneWeek") == "week"
    assert normalize_time_range("2 fortnights") is None
    assert relevance_terms('the "agent memory" framework') == ["agent memory", "framework"]


def test_struct_time_conversion():
    import calendar
    import time as time_module

    struct = time_module.gmtime(calendar.timegm((2026, 1, 2, 3, 4, 5, 0, 0, 0)))
    assert _struct_time(struct) is not None
    assert _struct_time("bad") is None


def test_rank_by_relevance_prefers_title_matches():
    from datetime import datetime

    from app.base.search.base import SearchHit

    newer_off_topic = SearchHit(
        title="Compilers for GPUs",
        url="a",
        snippet="agent memory mentioned in passing",
        published_at=datetime(2026, 1, 2),
    )
    older_on_topic = SearchHit(title="Agent Memory", url="b", snippet="x", published_at=datetime(2026, 1, 1))
    assert [hit.url for hit in rank_by_relevance([newer_off_topic, older_on_topic], "agent memory")] == ["b", "a"]


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ('{"a": 1}', {"a": 1}),
        ('Here you go:\n```json\n{"a": [1, 2]}\n```\n', {"a": [1, 2]}),
        ('result {"a": {"b": "}"}, "c": 2} trailing', {"a": {"b": "}"}, "c": 2}),
        ('{"a": 1,}', {"a": 1}),
        ('[1, 2, 3]', [1, 2, 3]),
        ("no json here", None),
        ("", None),
    ],
)
def test_extract_json(text, expected):
    assert extract_json(text) == expected

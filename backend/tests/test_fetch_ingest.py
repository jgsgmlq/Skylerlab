from __future__ import annotations

from datetime import timedelta

from app.base.fetch import FetchService, extract_html
from app.base.search.arxiv import ArxivProvider
from app.base.search.base import SearchHit
from app.base.utils import is_safe_url, utcnow
from app.services.ingest import create_item_from_page, ingest_hits, store_content
from app.services.knowledge import ItemFilter, query_items


def test_extract_html_keeps_the_article_and_drops_chrome(web):
    title, text, published, author = extract_html(web.data["article"])
    assert title.startswith("Agent memory that works")
    assert "Home About Contact" not in text and "track();" not in text and "© Example" not in text
    assert "Agents need memory that survives across sessions." in text
    # headings and code keep their marks, so a reader and the model both see the structure
    assert "# Agent memory that works" in text and "## Design" in text
    assert "```\nmemory.write(event)" in text
    assert published is not None and author == "Bob Writer"


STRUCTURED = """<html><head><title>T</title></head><body><main>
<h2>Benchmarks</h2>
<table><thead><tr><th>Model</th><th>Score</th></tr></thead>
<tbody><tr><td><strong>A</strong></td><td><strong><em>71.7%</em></strong></td></tr><tr><td>B</td><td>68.6%</td></tr></tbody></table>
<ul><li>First <a href="/docs/x">doc</a></li><li>Second <a href="#notes">note</a></li></ul>
<p><img src="/avatar.png"> <img src="/fig.png" alt="A figure">
<span class="sr-only">(opens in a new window)</span>by <a href="https://example.org/a" title="x">Example</a></p>
<p>A <strong><em><strong>deep</strong></em></strong> run and <strong><strong>four</strong></strong>.</p>
</main></body></html>"""


def test_extract_html_keeps_structure_and_makes_links_safe():
    _, text, _, _ = extract_html(STRUCTURED, "https://example.org/blog/post")
    # a table stays a table: flattened to plain text it turned into one cell per line
    assert "| Model | Score |\n| --- | --- |" in text
    assert "| **A** | ***71.7%*** |" in text and "| B | 68.6% |" in text
    # nested emphasis collapses to what it renders as
    assert "***deep*** run and **four**" in text
    assert "- First [doc](https://example.org/docs/x)" in text  # a relative link points at the source site
    assert "Second note" in text and "#notes" not in text  # an in-page anchor would change the app's address
    assert "avatar.png" not in text and "![A figure](https://example.org/fig.png)" in text
    assert "opens in a new window" not in text and "[Example](https://example.org/a" in text


HIDDEN_WITH_CHILDREN = """<html><head><title>T</title></head><body><main>
<h2>A study</h2>
<div class="sr-only"><span>skip</span><a href="#toc">to the contents</a></div>
<p>Read <a href="/p/1">the paper</a>.</p>
</main></body></html>"""


def test_a_hidden_element_with_elements_inside_it_does_not_break_the_page():
    _, text, _, _ = extract_html(HIDDEN_WITH_CHILDREN, "https://example.org/blog/post")
    assert "skip" not in text and "to the contents" not in text
    assert "[the paper](https://example.org/p/1)" in text


def test_fetch_arxiv_paper_falls_back_to_abstract(web):
    service = _fetch(web, arxiv=ArxivProvider(web.client()))
    page = service.fetch("https://arxiv.org/abs/2401.00001")
    assert page.status == "partial" and page.fulltext is False
    assert "未获取到论文正文" in page.error
    assert page.title == "Agent Memory with Episodic Recall" and "episodic memory architecture" in page.text
    assert page.format == "text"  # an abstract on its own has no structure to keep


def test_fetch_github_repo_reads_readme(web):
    page = _fetch(web, github_token="t").fetch("https://github.com/acme/agent-memory")
    assert page.fulltext and "A memory layer for LLM agents." in page.text and "Stars 1200" in page.text
    assert page.extra["stars"] == 1200 and page.method == "github_readme" and page.format == "markdown"


def test_fetch_huggingface_model_card(web):
    page = _fetch(web).fetch("https://huggingface.co/acme/agent-mem")
    assert page.fulltext and "agent-mem" in page.text and page.extra["likes"] == 50
    assert page.format == "markdown"


def test_fetch_reads_huggingface_site_pages_as_pages(web):
    page = _fetch(web).fetch("https://huggingface.co/blog/swarms")  # also two path segments, but a blog post
    assert page.method == "html" and page.fulltext and page.format == "markdown"
    assert not [request for request in web.requests if request.url.path.startswith("/api/models/")]


def _fetch(web, **kwargs):
    return FetchService(web.client(), resolver=web.resolver, **kwargs)


def test_fetch_generic_page_pdf_and_blocked(web):
    service = _fetch(web)
    page = service.fetch("https://blog.example.com/agent-memory")
    assert page.fulltext and page.status == "ok" and page.published_at is not None
    assert service.fetch("https://pdf.example.com/paper.pdf").status == "failed"
    blocked = service.fetch("https://blocked.example.com/x")
    assert blocked.status == "failed" and "站点拒绝访问" in blocked.error


def test_fetch_refuses_non_public_addresses(web):
    page = _fetch(web).fetch("http://127.0.0.1:8000/api/system/status")
    assert page.status == "failed" and page.method == "blocked" and not web.requests
    assert is_safe_url("http://localhost/x", web.resolver) is False
    assert is_safe_url("ftp://example.com/x", web.resolver) is False
    assert is_safe_url("https://10.0.0.5/admin", web.resolver) is False
    assert is_safe_url("https://169.254.169.254/latest/meta-data", web.resolver) is False
    assert is_safe_url("https://blog.example.com/a", web.resolver) is True
    assert (
        is_safe_url("https://does-not-resolve.example.com", lambda host, port: (_ for _ in ()).throw(OSError()))
        is False
    )


def test_fake_ip_answers_from_a_local_proxy_are_not_taken_for_private_addresses():
    import socket

    def answers(*ips):
        return lambda host, _port=None: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (ip, 443)) for ip in ips]

    # A proxy in TUN mode answers every name from 198.18.0.0/15 and makes the real connection itself.
    assert is_safe_url("https://openai.com/index/x", answers("198.18.9.127")) is True
    # One private address among the answers still fails the name.
    assert is_safe_url("https://openai.com/index/x", answers("198.18.9.127", "10.0.0.5")) is False
    assert is_safe_url("https://printer.example/", answers("192.168.1.1")) is False
    assert is_safe_url("http://198.18.9.127/") is False  # a literal from that range gets no benefit


def _hit(**overrides) -> SearchHit:
    base = {
        "title": "Agent Memory with Episodic Recall",
        "url": "https://arxiv.org/abs/2401.00001",
        "snippet": "short",
        "source_name": "Hacker News",
        "source_type": "community",
        "provider": "hackernews",
        "published_at": utcnow() - timedelta(days=1),
    }
    return SearchHit(**{**base, **overrides})


def test_ingest_merges_duplicates_and_keeps_the_most_first_hand_address(services):
    with services.db.session() as session:
        first = ingest_hits(session, [_hit(), _hit(url="https://arxiv.org/pdf/2401.00001v1")])
        assert len(first.items) == 1 and len(first.created) == 1  # the second hit has the same key within one pass
        assert first.items[0].mention_count == 1  # one source finding it twice is not corroboration

        again = ingest_hits(
            session,
            [
                _hit(url="https://news.example.com/x", title="Other"),
                _hit(
                    url="https://huggingface.co/papers/2401.00001",
                    provider="huggingface",
                    source_name="Hugging Face Papers",
                    source_type="paper",
                    snippet="a longer snippet about memory",
                ),
            ],
            query="agent memory",
        )
        item = first.items[0]
        assert item.mention_count == 2 and item.snippet == "a longer snippet about memory"  # a second source found it
        assert (
            item.url == "https://arxiv.org/abs/2401.00001" and item.source_type == "paper"
        )  # upgraded to the first-hand source
        assert len(again.created) == 1 and again.items[1].id == item.id


def test_ingest_merges_same_title_within_window(services):
    with services.db.session() as session:
        result = ingest_hits(
            session,
            [
                _hit(url="https://mirror.example.com/a"),
                _hit(
                    url="https://other-mirror.example.com/b",
                    source_name="Other",
                    published_at=utcnow() - timedelta(days=5),
                ),
            ],
        )
        assert len(result.created) == 1 and result.items[0].id == result.items[1].id
        # a separate pass later: the title match still joins them
        second = ingest_hits(
            session, [_hit(url="https://third.example.com/c", published_at=utcnow() - timedelta(days=3))]
        )
        assert second.items[0].id == result.items[0].id


def test_ingest_fills_missing_metadata_and_signals(services):
    with services.db.session() as session:
        result = ingest_hits(
            session,
            [
                _hit(
                    url="https://github.com/acme/agent-memory",
                    title="acme/agent-memory",
                    source_name="GitHub",
                    source_type="repo",
                    published_at=None,
                    extra={"stars": 10},
                )
            ],
        )
        item = result.items[0]
        ingest_hits(
            session,
            [
                _hit(
                    url="https://github.com/acme/agent-memory",
                    title="acme/agent-memory",
                    source_name="GitHub",
                    source_type="repo",
                    published_at=utcnow(),
                    extra={"stars": 25},
                )
            ],
        )
        assert item.published_at is not None and item.extra["stars"] == 25 and item.kind == "repo"


def test_store_content_and_page_items(services, web):
    with services.db.session() as session:
        result = ingest_hits(
            session,
            [_hit(url="https://blog.example.com/agent-memory", source_type="web", source_name="blog.example.com")],
        )
        item = result.items[0]
        page = _fetch(web).fetch(item.url)
        content = store_content(session, item, page)
        assert len(content.text) > 800 and content.method == "html" and content.format == "markdown"
        assert item.content_status == "fulltext" and item.published_at is not None and item.author == "Bob Writer"

        other = create_item_from_page(session, _fetch(web).fetch("https://blog.example.com/agent-memory"))
        assert other.id == item.id  # already known by address

        items, total = query_items(session, ItemFilter(q="episodic", page_size=5))
        assert total == 1 and items[0].id == item.id


def test_search_matches_chinese_without_spaces(services):
    with services.db.session() as session:
        from app.pipeline.seed import seed

        seed(session)
        ingest_hits(
            session,
            [
                _hit(
                    url="https://zh.example.com/1",
                    title="智能体记忆系统设计",
                    snippet="介绍智能体的记忆机制",
                    source_type="web",
                )
            ],
        )
        ingest_hits(
            session,
            [
                _hit(
                    url="https://en.example.com/2",
                    title="Unrelated GPU kernels",
                    snippet="compilers",
                    source_type="web",
                )
            ],
        )
        _, total = query_items(session, ItemFilter(q="智能体记忆", page_size=10))
        assert total == 1


def test_network_errors_surface_as_provider_errors(web):
    web.fail_hosts.add("blog.example.com")
    page = _fetch(web).fetch("https://blog.example.com/agent-memory")
    assert page.status == "failed" and page.error == "请求超时"
    assert page.fulltext is False

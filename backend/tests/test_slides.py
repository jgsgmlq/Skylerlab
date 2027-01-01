"""Slides: the template that is read, the content that is checked, the pages that are written, and the runs
that put it all together in both modes."""

from __future__ import annotations

import json
import zipfile
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from PIL import Image
from pptx import Presentation
from sqlalchemy import select

from app.base.agent import SourceRegistry
from app.base.config import load_settings
from app.base.llm.base import LLMResponse
from app.base.search.base import SearchHit
from app.container import Services
from app.main import create_app
from app.models import ItemContent, ModelCall, Run, Slide
from app.services import ingest
from app.services.slides import capture, render, spec, template
from tests.conftest import use_test_feeds, wait_run
from tests.fixtures import ScriptedLLM


def sample_template(path: Path, pages: int = 2) -> bytes:
    presentation = Presentation()
    for index in range(pages):
        slide = presentation.slides.add_slide(presentation.slide_layouts[1])
        slide.shapes.title.text = f"模板原页 {index + 1}"
        slide.placeholders[1].text = "占位"
    presentation.save(path)
    return path.read_bytes()


def registry_with(*rows: Any) -> SourceRegistry:
    registry = SourceRegistry()
    for row in rows:
        registry.register(row, "kb")
    return registry


class Entry:
    """Stands in for an item of the knowledge base."""

    def __init__(self, identifier: str, title: str, url: str = "https://example.com/a"):
        self.id, self.title, self.url = identifier, title, url
        self.source_name, self.source_type, self.published_at, self.snippet = "example.com", "blog", None, ""


def upload(client: TestClient, data: bytes, name: str = "模板.pptx") -> dict[str, Any]:
    response = client.post(
        "/api/slides/decks",
        files={"file": (name, data, "application/vnd.openxmlformats-officedocument.presentationml.presentation")},
    )
    assert response.status_code == 201, response.text
    return response.json()


def seed_knowledge_base(client: TestClient) -> None:
    """Two entries the question below finds; the first has its text, with two first-hand numbers in it."""
    with client.app.state.services.db.session() as session:
        result = ingest.ingest_hits(
            session,
            [
                SearchHit(
                    title="Agent 评测的五种做法",
                    url="https://blog.example.com/eval-five",
                    snippet="端到端任务评测的完成率是 62%，人工复核占 10%。",
                    provider="seed",
                ),
                SearchHit(
                    title="Harness evaluation at Anthropic",
                    url="https://blog.example.com/harness",
                    snippet="Anthropic 的做法是先写 graded criteria，再让两位工程师独立打分。",
                    provider="seed",
                ),
            ],
            query="评测",
        )
        first = result.items[0]
        first.content_status = "fulltext"
        session.add(
            ItemContent(
                item_id=first.id,
                text=(
                    "端到端任务评测的完成率是 62%，人工复核占 10%。\n\n"
                    "评测的第一步是定能力清单，列出 10 到 20 项可以观察的行为。\n\n"
                    "静态基准便宜，但覆盖窄；线上灰度最真实，但慢。"
                ),
                status="ok",
            )
        )
        session.commit()


@contextmanager
def live_client(settings, web, model, **overrides: Any) -> Iterator[tuple[TestClient, ScriptedLLM]]:
    """An app in live mode around a scripted model, with the model and search keys set.

    Search keys are none unless a test passes one. ``load_settings`` reads the developer's ``.env`` first, so without
    this every test here would see whatever search sources that machine has, and the ones about "no web search" would
    fail there and pass elsewhere."""
    keys: dict[str, Any] = {
        "tavily_api_key": None,
        "tavily_fallback_key": None,
        "zhipu_search_api_key": None,
        "github_token": None,
        **overrides,
    }
    live = load_settings(
        data_dir=settings.data_dir,
        database_path=settings.database_path,
        frontend_dist=settings.frontend_dist,
        log_level="WARNING",
        llm_provider="custom",
        llm_api_key="key",
        llm_base_url="https://chat.mock/v1",
        chrome_path="off",  # no browser is started from a test
        **keys,
    )
    app = create_app(
        live,
        services=Services.build(live, http=web.client(), llm=model, url_resolver=web.resolver),
        start_scheduler=False,
    )
    with TestClient(app) as client:
        use_test_feeds(app)
        yield client, model
    app.state.services.close()


# -- the template -------------------------------------------------------------------
def test_a_template_is_read_for_what_a_page_needs(tmp_path):
    meta = template.read_upload(sample_template(tmp_path / "t.pptx"), "培训模板.pptx")

    assert meta["ratio"] == "4:3"
    assert meta["pages"] == 2
    assert meta["content_layout"] == {"master": 0, "index": 5}  # "Title Only": a page brings its own shapes
    assert meta["title"] == {"left": 457200, "top": 274638, "width": 8229600, "height": 1143000}
    # the Office default theme names no East Asian face; one is chosen so Chinese is not left to the reader's system
    assert meta["fonts"]["body"] == {"latin": "Calibri", "east_asian": "Microsoft YaHei"}
    assert meta["theme"]["accent1"] == "4F81BD"
    assert meta["theme"]["text"] == "000000"  # a system colour is read by the colour it resolved to
    assert {row["kind"] for row in meta["layouts"]} >= {"title", "title_content", "title_only", "blank"}


def test_a_file_that_is_not_a_powerpoint_template_is_refused(tmp_path):
    with pytest.raises(template.TemplateError, match="PowerPoint"):
        template.read_upload(b"<html>not a deck</html>", "x.pptx")
    with pytest.raises(template.TemplateError, match="空的"):
        template.read_upload(b"", "empty.pptx")
    zipped = tmp_path / "z.pptx"
    with zipfile.ZipFile(zipped, "w") as archive:
        archive.writestr("hello.txt", "no presentation inside")
    with pytest.raises(template.TemplateError):
        template.read_upload(zipped.read_bytes(), "z.pptx")


# -- the content of a page ----------------------------------------------------------
def test_a_page_falls_back_to_the_body_it_has_and_checks_its_citations():
    registry = registry_with(Entry("a", "Agent 评测的五种做法"))
    figures = {"F1": {"file": "1.png", "caption": "A chart", "cite": 1, "url": "https://example.com/a"}}

    page, problems = spec.normalize(
        {"kind": "figure", "title": "先定清单 [1]", "figure": {"id": "F9"}, "points": ["端到端：看完成率 [7]"]},
        figures=figures,
        registry=registry,
    )
    assert page["kind"] == "bullets" and problems[0].startswith("图示页缺少内容")
    assert page["points"] == ["端到端：看完成率 [未核实]"] and page["citations"] == [1]

    page, problems = spec.normalize(
        {
            "kind": "chart",
            "title": "五种做法的代价",
            "chart": {
                "type": "bar",
                "categories": ["静态基准", "人评", "灰度"],
                "series": [{"name": "完成率", "values": ["62%", "1.2万", 3]}],
                "unit": "%",
                "source": "内部统计 [1]",
            },
        },
        figures={},
        registry=registry,
    )
    assert page["chart"]["series"][0]["values"] == [62.0, 12000.0, 3.0]
    assert not problems
    assert spec.unverified_values(page, "完成率是 62%，1.2 万次调用，3 轮") == []
    assert spec.unverified_values(page, "完成率是 62%") == ["12000%", "3%"]  # the unit is shown with the number

    page, _ = spec.normalize(
        {
            "kind": "table",
            "title": "对照",
            "table": {"header": ["方式", "成本"], "rows": [["基准", "低", "多余的一格"], ["灰度"]], "source": "[1]"},
        },
        figures={},
        registry=registry,
    )
    assert page["table"]["rows"] == [["基准", "低"]]  # a row with one cell filled in is not a row

    page, problems = spec.normalize(
        {"kind": "flow", "title": "T", "flow": {"steps": ["只有一步"]}}, figures={}, registry=registry
    )
    assert page["kind"] == "bullets" and any("流程页缺少内容" in problem for problem in problems)

    # a picture's page counts as a source even when the text does not name it
    page, _ = spec.normalize(
        {"kind": "figure", "title": "看图", "figure": {"id": "f1"}}, figures=figures, registry=registry
    )
    assert page["figure"]["file"] == "1.png" and page["citations"] == [1]


def test_a_title_too_long_is_cut_at_the_end_of_a_clause():
    long = "DeepSeek 检出 bug 多 26%，但精确率比 Sonnet 低 17 个百分点"
    page, _problems = spec.normalize({"title": long, "points": ["一", "二"]}, figures={}, registry=registry_with())
    assert page["title"] == "DeepSeek 检出 bug 多 26%"
    page, _problems = spec.normalize(
        {"title": "Balanced mode finds 26 percent more bugs than Opus", "points": ["一", "二"]},
        figures={},
        registry=registry_with(),
        title_max=20,
    )
    assert page["title"] == "Balanced mode finds"


def test_every_number_is_read_in_its_common_spellings():
    assert spec.parse_number("1,234") == 1234
    assert spec.parse_number("12%") == 12
    assert spec.parse_number("1.2万") == 12000
    assert spec.parse_number("3.5亿") == 350000000
    assert spec.parse_number("约 7") is None
    assert spec.parse_number(True) is None


# -- the pages that are written -----------------------------------------------------
def test_pages_are_written_as_objects_powerpoint_can_change(tmp_path):
    data = sample_template(tmp_path / "t.pptx")
    meta = template.read_upload(data, "t.pptx")
    assets = tmp_path / "assets"
    assets.mkdir()
    Image.new("RGB", (40, 24), (10, 138, 128)).save(assets / "pic.png")
    registry = registry_with(Entry("a", "Agent 评测的五种做法"))
    raws = [
        {
            "kind": "bullets",
            "title": "先定能力清单",
            "takeaway": "清单决定测什么。",
            "points": ["端到端：看完成率 [1]"],
            "notes": "讲稿。",
        },
        {
            "kind": "chart",
            "title": "代价",
            "chart": {"categories": ["甲", "乙"], "series": [{"name": "完成率", "values": [62, 48]}], "source": "[1]"},
        },
        {
            "kind": "table",
            "title": "对照",
            "table": {"header": ["方式", "成本"], "rows": [["基准", "低"]], "source": "[1]"},
        },
        {"kind": "figure", "title": "看图", "figure": {"id": "F1"}, "points": ["一点"]},
        {"kind": "flow", "title": "步骤", "flow": {"steps": [{"label": "定清单", "note": "10 项"}, {"label": "跑"}]}},
    ]
    figures = {"F1": {"file": "pic.png", "caption": "A chart", "cite": 1, "url": "https://example.com/a"}}
    pages = []
    for raw in raws:
        page, problems = spec.normalize(raw, figures=figures, registry=registry)
        assert not problems
        pages.append({"spec": page, "sources": [registry.get(1).to_dict()], "assets_dir": str(assets)})

    out = render.write_deck(tmp_path / "t.pptx", meta, pages, tmp_path / "deck.pptx", keep_template=True)
    deck = Presentation(out)
    assert len(deck.slides) == 7  # the two the template came with, then the five made here
    made = list(deck.slides)[2:]
    assert [slide.shapes.title.text for slide in made] == ["先定能力清单", "代价", "对照", "看图", "步骤"]
    assert made[1].shapes[1].has_chart and list(made[1].shapes[1].chart.plots[0].categories) == ["甲", "乙"]
    assert made[2].shapes[1].has_table and made[2].shapes[1].table.cell(1, 1).text == "低"
    assert sum(1 for shape in made[3].shapes if shape.shape_type == 13) == 1  # the picture, and no other
    boxes = [
        shape.text_frame.text for shape in list(made[4].shapes)[1:] if shape.has_text_frame and shape.text_frame.text
    ]
    assert boxes[:2] == ["定清单\n10 项", "跑"]  # then the source line
    notes = made[0].notes_slide.notes_text_frame.text
    assert notes.startswith("讲稿。") and "[1] Agent 评测的五种做法 — https://example.com/a" in notes
    # only the title placeholder of the layout is kept; no empty body frame is left for the reader to delete
    assert [[ph.placeholder_format.idx for ph in slide.placeholders] for slide in made] == [[0]] * 5

    stripped = render.write_deck(tmp_path / "t.pptx", meta, pages[:1], tmp_path / "deck-only.pptx", keep_template=False)
    assert len(Presentation(stripped).slides) == 1


def test_a_page_whose_picture_is_missing_still_shows_its_points(tmp_path):
    data = sample_template(tmp_path / "t.pptx")
    meta = template.read_upload(data, "t.pptx")
    registry = registry_with(Entry("a", "Agent 评测的五种做法"))
    page, _ = spec.normalize(
        {"kind": "figure", "title": "看图", "figure": {"id": "F1"}, "points": ["图没了，要点还在 [1]"]},
        figures={"F1": {"file": "gone.png", "caption": "", "cite": 1, "url": "u"}},
        registry=registry,
    )
    out = render.write_deck(
        tmp_path / "t.pptx",
        meta,
        [{"spec": page, "sources": [], "assets_dir": str(tmp_path)}],
        tmp_path / "d.pptx",
        keep_template=False,
    )
    texts = [shape.text_frame.text for shape in Presentation(out).slides[0].shapes if shape.has_text_frame]
    assert "图没了，要点还在 [1]" in texts


def test_a_line_is_cut_at_the_end_of_a_word_and_a_wrapping_point_is_broken_evenly(tmp_path):
    text = "New DeepSeek Flash beats Sonnet 5.5 and GPT-6 Astra on our coding benchmark"
    limit = render._text_width(text[:40], 9)
    cut = render._clip_width(text, limit, 9)
    assert cut.endswith("…") and render._text_width(cut, 9) <= limit
    assert cut[:-1] in text and text[len(cut) - 1] == " "  # whole words, a number kept whole
    assert render._clip_width(text, render._text_width(text, 9) + 1, 9) == text  # what fits is kept
    assert render._clip_width(text, 20, 9) == ""  # and nothing is written when a word would not fit

    # a point that would wrap with a stray character on its second line is broken by hand instead
    point = "实验闭环：决定 AI 研发竞争胜负 [1]"
    broken = render._fair_break(point, 215, 16)
    head, tail = broken.split("\v")
    assert render._text_width(head, 16) <= 215 and render._text_width(tail, 16) >= 48
    assert render._fair_break("一点 [1]", 215, 16) == "一点 [1]"  # what fits on one line is left alone

    # and the break reaches the page as a line break: beside a picture the column is narrow
    data = sample_template(tmp_path / "t.pptx")
    meta = template.read_upload(data, "t.pptx")
    Image.new("RGB", (400, 240), (10, 138, 128)).save(tmp_path / "pic.png")
    registry = registry_with(Entry("a", "Agent 评测的五种做法"))
    figures = {"F1": {"file": "pic.png", "caption": "", "cite": 1, "url": "u"}}
    page, _ = spec.normalize(
        {"kind": "figure", "title": "看图", "figure": {"id": "F1"}, "points": [point], "cited": [1]},
        figures=figures,
        registry=registry,
    )
    out = render.write_deck(
        tmp_path / "t.pptx",
        meta,
        [{"spec": page, "sources": [registry.get(1).to_dict()], "assets_dir": str(tmp_path)}],
        tmp_path / "d.pptx",
        keep_template=False,
    )
    shapes = list(Presentation(out).slides[0].shapes)[1:]
    written = next(
        shape.text_frame.text for shape in shapes if shape.has_text_frame and "实验闭环" in shape.text_frame.text
    )
    assert written == broken


def test_a_page_without_a_source_says_so_on_the_page(tmp_path):
    data = sample_template(tmp_path / "t.pptx")
    meta = template.read_upload(data, "t.pptx")
    page, _ = spec.normalize(
        {"kind": "bullets", "title": "对照", "points": ["一点"]}, figures={}, registry=registry_with()
    )

    def texts(flags: list[str]) -> list[str]:
        out = render.write_deck(
            tmp_path / "t.pptx",
            meta,
            [{"spec": page, "sources": [], "assets_dir": str(tmp_path), "flags": flags}],
            tmp_path / "d.pptx",
            keep_template=False,
        )
        shapes = list(Presentation(out).slides[0].shapes)[1:]
        return [shape.text_frame.text for shape in shapes if shape.has_text_frame]

    assert texts(["no_source"])[-1] == render.UNSOURCED
    assert texts([]) == ["一点"]  # a page made in demo mode has no source line and no warning


def test_the_margin_of_a_capture_is_cut_only_when_it_is_one_colour(tmp_path):
    from PIL import Image

    plain = tmp_path / "plain.png"
    image = Image.new("RGB", (400, 300), (255, 255, 255))
    image.paste(Image.new("RGB", (120, 80), (10, 138, 128)), (140, 110))
    image.save(plain)
    assert capture._trim(plain) == (132, 92)
    assert Image.open(plain).size == (132, 92)

    framed = tmp_path / "framed.png"
    image = Image.new("RGB", (400, 300), (255, 255, 255))
    image.paste(Image.new("RGB", (400, 300), (200, 200, 200)), (1, 1))
    image.save(framed)
    assert capture._trim(framed) == (400, 300)


# -- the runs -----------------------------------------------------------------------
def test_a_page_is_made_from_the_knowledge_base_in_demo_mode(client, tmp_path):
    seed_knowledge_base(client)
    deck = upload(client, sample_template(tmp_path / "t.pptx"))
    assert deck["slides"] == [] and deck["ratio"] == "4:3" and deck["title"] == "模板"

    response = client.post(f"/api/slides/decks/{deck['id']}/slides", json={"question": "Agent 评测有哪些做法？"})
    assert response.status_code == 202, response.text
    run_id = response.json()["run"]["id"]
    slide_id = response.json()["slide"]["id"]
    finished = wait_run(client, run_id)
    assert finished["status"] == "completed"

    detail = client.get(f"/api/slides/decks/{deck['id']}").json()
    slide = detail["slides"][0]
    assert slide["id"] == slide_id and slide["status"] == "completed" and slide["mode"] == "demo"
    assert slide["spec"]["kind"] == "bullets" and slide["spec"]["demo"] is True
    assert "演示模式" in slide["spec"]["takeaway"]
    assert slide["sources"] and slide["sources"][0]["n"] == 1
    assert any("62%" in point for point in slide["spec"]["points"])

    run = client.get(f"/api/runs/{run_id}").json()
    assert run["type"] == "slide" and run["deck_id"] == deck["id"] and run["slide_id"] == slide_id
    assert run["stats"]["mode"] == "demo" and run["total_tokens"] == 0
    assert [row["id"] for row in client.get("/api/runs?type=slide").json()["runs"]] == [run_id]

    # the deck is one file, the template's own pages first
    download = client.get(f"/api/slides/decks/{deck['id']}/download")
    assert download.status_code == 200 and download.content[:2] == b"PK"
    assert "attachment" in download.headers["content-disposition"]
    path = client.app.state.settings.data_dir / "decks" / deck["id"] / "export.pptx"
    assert len(Presentation(path).slides) == 3
    client.patch(f"/api/slides/decks/{deck['id']}", json={"keep_template_slides": False, "title": "评测培训"})
    client.get(f"/api/slides/decks/{deck['id']}/download")
    assert len(Presentation(path).slides) == 1


def test_pages_are_ordered_moved_and_removed(client, tmp_path):
    deck = upload(client, sample_template(tmp_path / "t.pptx"))
    ids = []
    for question in ("第一个问题是什么？", "第二个问题是什么？", "第三个问题是什么？"):
        response = client.post(f"/api/slides/decks/{deck['id']}/slides", json={"question": question})
        ids.append(response.json()["slide"]["id"])
        wait_run(client, response.json()["run"]["id"])
    slides = client.get(f"/api/slides/decks/{deck['id']}").json()["slides"]
    assert [slide["position"] for slide in slides] == [1, 2, 3]

    moved = client.patch(f"/api/slides/{ids[2]}", json={"position": 1}).json()
    assert moved["position"] == 1
    assert [slide["id"] for slide in client.get(f"/api/slides/decks/{deck['id']}").json()["slides"]] == [
        ids[2],
        ids[0],
        ids[1],
    ]
    client.delete(f"/api/slides/{ids[0]}")
    slides = client.get(f"/api/slides/decks/{deck['id']}").json()["slides"]
    assert [slide["position"] for slide in slides] == [1, 2] and ids[0] not in {slide["id"] for slide in slides}

    assert client.delete(f"/api/slides/decks/{deck['id']}").status_code == 204
    assert not (client.app.state.settings.data_dir / "decks" / deck["id"]).exists()
    assert client.get(f"/api/slides/decks/{deck['id']}").status_code == 404
    assert client.get("/api/slides/decks/none/assets/x.png").status_code == 404


def test_a_page_is_made_again_in_its_place(client, tmp_path):
    deck = upload(client, sample_template(tmp_path / "t.pptx"))
    first = client.post(f"/api/slides/decks/{deck['id']}/slides", json={"question": "评测有哪些做法？"}).json()
    wait_run(client, first["run"]["id"])

    again = client.post(f"/api/slides/{first['slide']['id']}/revise", json={"instruction": "只留两条"})
    assert again.status_code == 202
    assert again.json()["slide"]["id"] == first["slide"]["id"] and again.json()["slide"]["instruction"] == "只留两条"
    wait_run(client, again.json()["run"]["id"])
    slides = client.get(f"/api/slides/decks/{deck['id']}").json()["slides"]
    assert len(slides) == 1 and slides[0]["position"] == 1 and slides[0]["status"] == "completed"
    assert slides[0]["run_id"] == again.json()["run"]["id"]
    # a page that is being made cannot be started once more, nor removed
    with client.app.state.services.db.session() as session:
        session.get(Slide, first["slide"]["id"]).status = "running"
        session.commit()
    assert client.post(f"/api/slides/{first['slide']['id']}/revise", json={"instruction": "再改"}).status_code == 400
    assert client.delete(f"/api/slides/{first['slide']['id']}").status_code == 400
    assert client.delete(f"/api/slides/decks/{deck['id']}").status_code == 400
    with client.app.state.services.db.session() as session:
        session.get(Slide, first["slide"]["id"]).status = "completed"
        session.commit()
    assert client.delete(f"/api/slides/{first['slide']['id']}").status_code == 204


def _slide_model(plan_words: str | None = None) -> ScriptedLLM:
    plan = LLMResponse(
        content=plan_words
        or json.dumps({"zh": ["Agent 评测 做法"], "en": ["agent evaluation methods"]}, ensure_ascii=False),
        usage={"prompt_tokens": 300, "completion_tokens": 80},
    )
    page = LLMResponse(
        content=json.dumps(
            {
                "kind": "chart",
                "title": "端到端评测的完成率是 62%",
                "takeaway": "数字来自内部统计。",
                "points": [],
                "chart": {
                    "type": "column",
                    "categories": ["端到端", "人评"],
                    "series": [{"name": "占比", "values": [62, 10]}],
                    "unit": "%",
                    "source": "内部统计 [1]",
                },
                "notes": "这一页看两个数字。",
            },
            ensure_ascii=False,
        ),
        usage={"prompt_tokens": 300, "completion_tokens": 80},
    )
    return ScriptedLLM([plan, page])


def test_a_live_page_searches_the_web_reads_the_pages_and_books_its_tokens(settings, web):
    with live_client(settings, web, _slide_model(), tavily_api_key="tvily-test") as (client, model):
        assert client.app.state.settings.chrome_binary is None  # nothing is photographed from a test
        seed_knowledge_base(client)
        deck = upload(client, sample_template(settings.data_dir / "t.pptx"))
        response = client.post(f"/api/slides/decks/{deck['id']}/slides", json={"question": "Agent 评测有哪些做法？"})
        finished = wait_run(client, response.json()["run"]["id"])
        assert finished["status"] == "completed", finished
        kinds = [event["kind"] for event in finished["events"]]
        assert "search" in kinds and "warn" in kinds  # the web was searched; without a browser nothing was photographed

        slide = client.get(f"/api/slides/decks/{deck['id']}").json()["slides"][0]
        assert slide["mode"] == "live" and slide["spec"]["kind"] == "chart" and slide["spec"]["demo"] is False
        assert slide["spec"]["chart"]["series"][0]["values"] == [62.0, 10.0]
        assert slide["flags"] == []  # both numbers are in what was read
        # the searches used the planned wording, Chinese first, and what they found went into the knowledge base
        queries = [json.loads(request.content)["query"] for request in web.sent("api.tavily.com")]
        assert queries == ["Agent 评测 做法", "agent evaluation methods"]
        brief = model.calls[1]["messages"][1]["content"]
        assert "【可用截图】无" in brief and "[1] Agent 评测的五种做法" in brief

        services = client.app.state.services
        assert services.usage.flush()
        with services.db.session() as session:
            run = session.get(Run, response.json()["run"]["id"])
            assert (run.prompt_tokens, run.completion_tokens) == (600, 160)
            rows = session.execute(select(ModelCall).where(ModelCall.kind == "slide")).scalars().all()
            assert [row.run_id for row in rows] == [run.id, run.id]


def test_numbers_that_are_nowhere_in_the_material_are_flagged(settings, web):
    model = ScriptedLLM(
        [
            LLMResponse(content='{"zh": ["评测"], "en": []}'),
            LLMResponse(
                content=json.dumps(
                    {
                        "kind": "chart",
                        "title": "完成率",
                        "chart": {
                            "categories": ["甲", "乙"],
                            "series": [{"name": "占比", "values": [62, 91]}],
                            "source": "[1]",
                        },
                    },
                    ensure_ascii=False,
                )
            ),
        ]
    )
    with live_client(settings, web, model) as (client, _model):
        seed_knowledge_base(client)
        deck = upload(client, sample_template(settings.data_dir / "t.pptx"))
        response = client.post(f"/api/slides/decks/{deck['id']}/slides", json={"question": "评测的完成率是多少？"})
        finished = wait_run(client, response.json()["run"]["id"])
        slide = client.get(f"/api/slides/decks/{deck['id']}").json()["slides"][0]
        assert slide["flags"] == ["unverified_values"]
        assert any("91" in event["message"] for event in finished["events"] if event["kind"] == "warn")
        assert any("联网检索未启用" in event["message"] for event in finished["events"])


def test_a_question_asked_as_a_sentence_still_finds_what_the_knowledge_base_holds(settings, web):
    """The keyword match is asked for each word on its own. Put to it whole, a sentence in which
    every word would have to appear, it finds nothing."""
    plan = json.dumps({"zh": ["评测 人工复核 成本"], "en": ["evaluation cost"]}, ensure_ascii=False)
    with live_client(settings, web, _slide_model(plan)) as (client, model):
        seed_knowledge_base(client)
        deck = upload(client, sample_template(settings.data_dir / "t.pptx"))
        response = client.post(
            f"/api/slides/decks/{deck['id']}/slides", json={"question": "用人工复核去做端到端评测，要花多少工夫？"}
        )
        finished = wait_run(client, response.json()["run"]["id"])
        found = next(event for event in finished["events"] if event["kind"] == "kb")
        assert "0 条" not in found["message"]
        # and it is the entry the page is written from first
        assert "[1] Agent 评测的五种做法" in model.calls[1]["messages"][1]["content"]


def test_a_model_that_fails_leaves_the_page_to_say_so(make_client, tmp_path):
    class Failing(ScriptedLLM):
        def chat(self, messages, **kwargs):
            raise RuntimeError("model down")

    with make_client(Failing([])) as (client, _model):
        deck = upload(client, sample_template(tmp_path / "t.pptx"))
        response = client.post(f"/api/slides/decks/{deck['id']}/slides", json={"question": "评测的做法有哪些？"})
        finished = wait_run(client, response.json()["run"]["id"])
        assert finished["status"] == "failed"
        slide = client.get(f"/api/slides/decks/{deck['id']}").json()["slides"][0]
        assert slide["status"] == "failed" and "RuntimeError" in slide["error"] and slide["spec"] is None
        # the failed page is not in the file
        assert client.get(f"/api/slides/decks/{deck['id']}/download").status_code == 200
        assert len(Presentation(client.app.state.settings.data_dir / "decks" / deck["id"] / "export.pptx").slides) == 2


def test_an_upload_that_is_no_template_is_refused(client):
    assert (
        client.post("/api/slides/decks", files={"file": ("x.pptx", b"", "application/octet-stream")}).status_code == 400
    )
    assert (
        client.post("/api/slides/decks", files={"file": ("x.pptx", b"nope", "application/octet-stream")}).status_code
        == 400
    )
    assert client.post("/api/slides/decks/none/slides", json={"question": "评测的做法有哪些？"}).status_code == 404
    assert client.post("/api/slides/decks", files={"file": ("x.txt", b"nope", "text/plain")}).status_code == 400


def _uncited_model(text: dict[str, Any]) -> ScriptedLLM:
    return ScriptedLLM(
        [
            LLMResponse(content='{"zh": ["评测"], "en": []}'),
            LLMResponse(content=json.dumps(text, ensure_ascii=False)),
        ]
    )


def test_a_page_that_names_no_source_gets_the_one_it_was_written_from(settings, web):
    model = _uncited_model(
        {
            "kind": "bullets",
            "title": "端到端任务评测的完成率是 62%",
            "points": ["第一步是定能力清单", "人工复核占 10%"],
            "notes": "讲稿。",
        }
    )
    with live_client(settings, web, model) as (client, _model):
        seed_knowledge_base(client)
        deck = upload(client, sample_template(settings.data_dir / "t.pptx"))
        response = client.post(f"/api/slides/decks/{deck['id']}/slides", json={"question": "评测的完成率是多少？"})
        finished = wait_run(client, response.json()["run"]["id"])
        slide = client.get(f"/api/slides/decks/{deck['id']}").json()["slides"][0]
        assert slide["flags"] == [] and [source["n"] for source in slide["sources"]] == [1]
        assert any("按内容补上了来源" in event["message"] for event in finished["events"])


def test_a_page_with_nothing_behind_it_says_so(settings, web):
    model = _uncited_model(
        {"kind": "bullets", "title": "先做小步快跑", "points": ["保持简单"], "notes": "讲稿。", "cited": [9]}
    )
    with live_client(settings, web, model) as (client, _model):
        seed_knowledge_base(client)
        deck = upload(client, sample_template(settings.data_dir / "t.pptx"))
        response = client.post(f"/api/slides/decks/{deck['id']}/slides", json={"question": "评测的完成率是多少？"})
        finished = wait_run(client, response.json()["run"]["id"])
        slide = client.get(f"/api/slides/decks/{deck['id']}").json()["slides"][0]
        assert slide["flags"] == ["no_source"] and slide["sources"] == []  # 9 was never handed out
        assert any("没有注明来源" in event["message"] for event in finished["events"])

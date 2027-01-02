"""Writes pages into a copy of the template with python-pptx.

Everything put on a page is a native PowerPoint object: text frames, a chart, a table, shapes, a picture
and the notes. The reader can change all of it afterwards. The template's own masters, layouts and
theme stay as they are; its colours and fonts are what a page is drawn with, so a page belongs to the
deck it was made for.
"""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any

from lxml import etree
from PIL import Image
from pptx import Presentation
from pptx.chart.data import CategoryChartData
from pptx.dml.color import RGBColor
from pptx.enum.chart import XL_CHART_TYPE, XL_LABEL_POSITION, XL_LEGEND_POSITION, XL_MARKER_STYLE, XL_TICK_MARK
from pptx.enum.shapes import MSO_SHAPE, PP_PLACEHOLDER
from pptx.enum.text import MSO_ANCHOR, MSO_AUTO_SIZE, PP_ALIGN
from pptx.oxml.ns import qn
from pptx.util import Emu, Pt

BASE_HEIGHT = 6858000  # a 7.5 in page; the sizes below are for it and scale with the template's height
IN = 914400
_TITLE_TYPES = (PP_PLACEHOLDER.TITLE, PP_PLACEHOLDER.CENTER_TITLE)
_FALLBACK_THEME = {
    "text": "1F2933",
    "background": "FFFFFF",
    "accent1": "0A8A80",
    "accent2": "3A72C4",
    "accent3": "16976A",
    "accent4": "A8680B",
    "accent5": "585CC9",
    "accent6": "C2453B",
}
_CHART_TYPE = {
    "column": XL_CHART_TYPE.COLUMN_CLUSTERED,
    "bar": XL_CHART_TYPE.BAR_CLUSTERED,
    "line": XL_CHART_TYPE.LINE_MARKERS,
    "pie": XL_CHART_TYPE.PIE,
}
_DEFAULT_FACE = "Microsoft YaHei"


def write_deck(
    template: Path, meta: dict[str, Any], pages: list[dict[str, Any]], out: Path, *, keep_template: bool
) -> Path:
    """Copy ``template`` to ``out`` and add each page to it, in order.

    ``meta`` is what ``template.describe`` read off the template when it was uploaded. ``pages`` holds, for
    each page, its ``spec`` (see ``spec.py``), its ``sources`` and the directory its captured figures are
    in. With ``keep_template`` the pages the template came with stay ahead of them.
    """
    out.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(template, out)
    presentation = Presentation(out)
    if not keep_template:
        _drop_slides(presentation)
    writer = PageWriter(presentation, meta)
    for page in pages:
        if page.get("spec"):
            writer.add(
                page["spec"],
                page.get("sources") or [],
                Path(page.get("assets_dir") or "."),
                flags=page.get("flags") or [],
            )
    presentation.save(out)
    return out


def _drop_slides(presentation: Any) -> None:
    """Take out every page of the template, keeping its masters and layouts."""
    id_list = presentation.slides._sldIdLst
    for slide_id in list(id_list):
        presentation.part.drop_rel(slide_id.rId)
        id_list.remove(slide_id)


def _rgb(value: str | None) -> RGBColor:
    return RGBColor.from_string((value or "").strip("#").upper()[-6:] or "FFFFFF")


def _mix(first: str, second: str, weight: float) -> RGBColor:
    """``first`` stepped ``weight`` of the way towards ``second``: a tint of a theme colour."""
    a, b = _rgb(first), _rgb(second)
    channels = zip((a[0], a[1], a[2]), (b[0], b[1], b[2]), strict=True)
    return RGBColor(*tuple(round(x + (y - x) * weight) for x, y in channels))


def _set_face(run_properties: Any, faces: dict[str, str]) -> None:
    """Name the fonts of a run for Latin and for East Asian text each, so Chinese does not fall back to
    whatever the reader's system picks."""
    latin = run_properties.find(qn("a:latin"))
    if latin is None:
        latin = etree.SubElement(run_properties, qn("a:latin"))
    latin.set("typeface", faces.get("latin") or _DEFAULT_FACE)
    east_asian = run_properties.find(qn("a:ea"))
    if east_asian is None:
        east_asian = etree.Element(qn("a:ea"))
        latin.addnext(east_asian)
    east_asian.set("typeface", faces.get("east_asian") or _DEFAULT_FACE)


class PageWriter:
    """Draws the pages of one deck into one opened presentation, with what ``describe`` read off its template."""

    def __init__(self, presentation: Any, meta: dict[str, Any]):
        self.prs = presentation
        self.width, self.height = int(presentation.slide_width), int(presentation.slide_height)
        self.k = max(0.5, min(2.0, self.height / BASE_HEIGHT))
        self.theme = {**_FALLBACK_THEME, **{key: value for key, value in (meta.get("theme") or {}).items() if value}}
        fonts = meta.get("fonts") or {}
        self.font_title = fonts.get("title") or {"latin": _DEFAULT_FACE, "east_asian": _DEFAULT_FACE}
        self.font_body = fonts.get("body") or self.font_title
        self.layout = _content_layout(presentation, meta.get("content_layout"))
        # Where the title goes on a layout that has no title placeholder of its own.
        self.title_box = meta.get("title") or {}
        self.margin = round(self.width * 0.052)
        self.text = self.theme["text"]  # a hex string, for mixing
        self.ink = _rgb(self.text)
        self.muted = _mix(self.theme["background"], self.text, 0.46)
        self.accent = self.theme["accent1"]
        self.palette = [self.theme[f"accent{i}"] for i in range(1, 7)]

    # -- one page -------------------------------------------------------------------
    def add(self, spec: dict[str, Any], sources: list[dict[str, Any]], assets: Path, *, flags: Any = ()) -> Any:
        slide = self.prs.slides.add_slide(self.layout)
        for placeholder in list(slide.placeholders):
            if placeholder.placeholder_format.type not in _TITLE_TYPES:
                placeholder._element.getparent().remove(placeholder._element)
        self._title(slide, spec["title"])
        title_bottom = self._title_bottom(slide)
        cursor = title_bottom + self._em(0.1)
        if spec.get("takeaway"):
            title = self._title_shape(slide)
            box = self._box(slide, int(title.left), cursor, int(title.width), self._em(0.5))
            self._write(box, [spec["takeaway"]], size=15, color=self.muted, line=1.25)
            cursor += self._em(0.5) + self._em(0.12)
        else:
            cursor += self._em(0.1)
        footer_top = self.height - self._em(0.52)
        body = {
            "x": self.margin,
            "y": cursor,
            "w": self.width - 2 * self.margin,
            "h": footer_top - cursor - self._em(0.12),
        }
        kind = spec.get("kind", "bullets")
        if kind == "chart":
            self._chart(slide, spec["chart"], body)
        elif kind == "table":
            self._table(slide, spec["table"], body)
        elif kind == "figure":
            self._figure(slide, spec, sources, assets, body)
        elif kind == "flow":
            self._flow(slide, spec["flow"], body)
        else:
            self._bullets(slide, spec.get("points") or [], body)
        self._footer(slide, spec, sources, flags)
        self._notes(slide, spec, sources)
        return slide

    # -- frame ----------------------------------------------------------------------
    def _em(self, inches: float) -> int:
        return round(inches * IN * self.k)

    def _title_shape(self, slide: Any) -> Any:
        """The page's title placeholder, or a text box standing in for it at the template's title position."""
        shape = slide.shapes.title
        if shape is not None:
            return shape
        box = self.title_box
        return self._box(
            slide,
            box.get("left", self.margin),
            box.get("top", self._em(0.5)),
            box.get("width", self.width - 2 * self.margin),
            box.get("height", self._em(0.85)),
            anchor=MSO_ANCHOR.MIDDLE,
        )

    def _title_bottom(self, slide: Any) -> int:
        shape = slide.shapes.title
        if shape is None or None in (shape.top, shape.height):
            shape = self._title_shape(slide)
        return int(shape.top + shape.height)

    def _title(self, slide: Any, text: str) -> None:
        shape = self._title_shape(slide)
        frame = shape.text_frame
        frame.word_wrap = True
        frame.auto_size = MSO_AUTO_SIZE.NONE
        self._write(shape, [text], size=26, font=self.font_title, color=self.ink, bold=True, line=1.12)

    def _box(self, slide: Any, x: int, y: int, w: int, h: int, *, anchor: MSO_ANCHOR = MSO_ANCHOR.TOP) -> Any:
        shape = slide.shapes.add_textbox(Emu(x), Emu(y), Emu(w), Emu(h))
        frame = shape.text_frame
        frame.word_wrap = True
        frame.auto_size = MSO_AUTO_SIZE.NONE
        frame.margin_left = frame.margin_right = frame.margin_top = frame.margin_bottom = 0
        frame.vertical_anchor = anchor
        return shape

    def _write(
        self,
        shape: Any,
        lines: list[str],
        *,
        size: float,
        color: RGBColor | None = None,
        font: dict[str, str] | None = None,
        bold: bool = False,
        line: float = 1.2,
        after: float = 0,
        align=PP_ALIGN.LEFT,
        lead: bool = False,
        bullet: RGBColor | None = None,
    ) -> None:
        """Fill a shape's frame with one paragraph per line. With ``lead``, text before a colon is set in bold."""
        frame = shape.text_frame
        paragraphs = [frame.paragraphs[0], *(frame.add_paragraph() for _ in lines[1:])]
        for paragraph, text in zip(paragraphs, lines, strict=True):
            paragraph.alignment = align
            paragraph.line_spacing = line
            paragraph.space_after = Pt(after * self.k)
            pieces = [(text, bold)]
            if lead and "：" in text[1:]:
                head, tail = text.split("：", 1)
                pieces = [(head + "：", True), (tail, False)]
            for piece, piece_bold in pieces:
                for at, part in enumerate(piece.split("\v")):
                    if at:
                        paragraph.add_line_break()
                    if not part:
                        continue
                    run = paragraph.add_run()
                    run.text = part
                    run.font.size = Pt(size * self.k)
                    run.font.bold = piece_bold
                    run.font.color.rgb = color or self.ink
                    _set_face(run._r.get_or_add_rPr(), font or self.font_body)
            if bullet is not None:
                _bullet(paragraph, bullet, round(0.24 * IN * self.k))

    # -- bodies ---------------------------------------------------------------------
    def _bullets(self, slide: Any, points: list[str], body: dict[str, int], *, width: int | None = None) -> None:
        if not points:
            return
        count = len(points)
        narrow = width is not None and width < body["w"] * 0.5  # beside a picture: three short points in a column
        size = (16 if narrow else 22) if count <= 3 else (15 if narrow else 19)
        box = self._box(slide, body["x"], body["y"], width or body["w"], body["h"], anchor=MSO_ANCHOR.MIDDLE)
        inner = (width or body["w"]) / 12700 - 0.24 * 72 * self.k  # the box less the bullet's indent
        points = [_fair_break(point, inner, size * self.k) for point in points]
        self._write(
            box,
            points,
            size=size,
            color=self.ink,
            line=1.3,
            after=(14 if count > 1 else 0),
            lead=True,
            bullet=_rgb(self.accent),
        )

    def _chart(self, slide: Any, chart: dict[str, Any], body: dict[str, int]) -> None:
        kind = chart.get("type", "column")
        data = CategoryChartData()
        data.categories = chart["categories"]
        for series in chart["series"]:
            data.add_series(series.get("name") or "系列", series["values"])
        note = chart.get("source") or ""
        note_h = self._em(0.3) if note else 0
        frame = slide.shapes.add_chart(
            _CHART_TYPE.get(kind, XL_CHART_TYPE.COLUMN_CLUSTERED),
            Emu(body["x"]),
            Emu(body["y"]),
            Emu(body["w"]),
            Emu(max(body["h"] - note_h, self._em(1.5))),
            data,
        )
        graphic = frame._element.nvGraphicFramePr.cNvPr
        graphic.set("name", f"图表：{chart['title'] or ''}".strip("："))
        chart_object = frame.chart
        _chart_colors(chart_object, self.font_body, self.palette, kind, self.k, self.text, self.ink)
        if note:
            unit = f"单位：{chart['unit']} · " if chart.get("unit") else ""
            box = self._box(slide, body["x"], body["y"] + body["h"] - note_h, body["w"], note_h)
            self._write(box, [f"{unit}数据来源：{note}"], size=9.5, color=self.muted)

    def _table(self, slide: Any, table: dict[str, Any], body: dict[str, int]) -> None:
        header, rows = table["header"], table["rows"]
        columns = len(header)
        note = table.get("source") or ""
        note_h = self._em(0.3) if note else 0
        head_h = self._em(0.46)
        room = body["h"] - note_h
        row_h = max(self._em(0.4), min(self._em(0.74), (room - head_h) // max(1, len(rows))))
        height = head_h + row_h * len(rows)
        top = body["y"] + max(0, (room - height) // 2)
        shape = slide.shapes.add_table(len(rows) + 1, columns, Emu(body["x"]), Emu(top), Emu(body["w"]), Emu(height))
        shape._element.nvGraphicFramePr.cNvPr.set("name", "表格")
        table_object = shape.table
        table_object.first_row = True
        table_object.horz_banding = False
        # the first column names the rows and is usually the longest
        weights = [1.35] + [1] * (columns - 1)
        unit = body["w"] / sum(weights)
        for column, weight in zip(table_object.columns, weights, strict=True):
            column.width = Emu(round(unit * weight))
        table_object.rows[0].height = Emu(head_h)
        for row in list(table_object.rows)[1:]:
            row.height = Emu(row_h)
        band = _mix(self.theme["background"], self.accent, 0.08)
        for index, values in enumerate([header, *rows]):
            for column_index, value in enumerate(values):
                cell = table_object.cell(index, column_index)
                cell.margin_left = cell.margin_right = self._em(0.1)
                cell.margin_top = cell.margin_bottom = self._em(0.02)
                cell.vertical_anchor = MSO_ANCHOR.MIDDLE
                cell.fill.solid()
                if index == 0:
                    cell.fill.fore_color.rgb = _rgb(self.accent)
                    self._write(cell, [value], size=12.5, color=_mix("FFFFFF", self.accent, 0.08), bold=True)
                else:
                    cell.fill.fore_color.rgb = band if index % 2 else _rgb(self.theme["background"])
                    numeric = column_index > 0 and _looks_numeric(value)
                    self._write(
                        cell,
                        [value],
                        size=12,
                        color=self.ink,
                        align=PP_ALIGN.RIGHT if numeric else PP_ALIGN.LEFT,
                        bold=False,
                    )
                    _cell_rule(cell, _mix(self.text, self.theme["background"], 0.82).__str__())
        if note:
            box = self._box(slide, body["x"], top + height + self._em(0.1), body["w"], note_h)
            self._write(box, [f"数据来源：{note}"], size=9.5, color=self.muted)

    def _figure(
        self, slide: Any, spec: dict[str, Any], sources: list[dict[str, Any]], assets: Path, body: dict[str, int]
    ) -> None:
        figure = spec.get("figure") or {}
        path = assets / figure.get("file", "")
        if not figure.get("file") or not path.is_file():
            self._bullets(slide, spec.get("points") or [spec.get("takeaway", "")], body)
            return
        points = spec.get("points") or []
        caption = figure.get("caption") or ""
        credit = _credit(figure.get("cite"), sources)
        caption_h = self._em(0.32) if (caption or credit) else 0
        box = dict(body)
        box["h"] -= caption_h
        text_w = 0
        if points:
            # the picture on the right, three points on the left
            text_w = round(body["w"] * 0.36)
            self._bullets(slide, points, {**body, "w": text_w}, width=text_w)
            box["x"] += text_w + self._em(0.4)
            box["w"] -= text_w + self._em(0.4)
        with Image.open(path) as image:
            pixel_w, pixel_h = image.size
        scale = min(box["w"] / pixel_w, box["h"] / pixel_h)
        w, h = round(pixel_w * scale), round(pixel_h * scale)
        x = box["x"] + (box["w"] - w) // 2
        y = box["y"] + (box["h"] - h) // 2
        picture = slide.shapes.add_picture(str(path), Emu(x), Emu(y), Emu(w), Emu(h))
        picture.line.color.rgb = _mix(self.text, self.theme["background"], 0.8)
        picture.line.width = Pt(0.75)
        if caption or credit:
            line = "，".join(
                part for part in (f"图：{caption}" if caption else "", f"来源：{credit}" if credit else "") if part
            )
            note = self._box(slide, body["x"], body["y"] + body["h"] - caption_h, body["w"], caption_h)
            self._write(note, [_clip_width(line, body["w"] / 12700, 9.5 * self.k)], size=9.5, color=self.muted)

    def _flow(self, slide: Any, flow: dict[str, Any], body: dict[str, int]) -> None:
        steps = flow.get("steps") or []
        if not steps:
            return
        count = len(steps)
        gap = round(body["w"] * 0.05)
        box_w = (body["w"] - gap * (count - 1)) // count
        with_notes = any(step.get("note") for step in steps)
        box_h = self._em(1.45 if with_notes else 0.95)
        box_h = min(box_h, body["h"])
        top = body["y"] + (body["h"] - box_h) // 2
        size = 14 if count <= 4 else 12.5
        for index, step in enumerate(steps):
            x = body["x"] + index * (box_w + gap)
            box = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, Emu(x), Emu(top), Emu(box_w), Emu(box_h))
            box.adjustments[0] = 0.1
            box.fill.solid()
            box.fill.fore_color.rgb = _mix(self.theme["background"], self.accent, 0.1)
            box.line.color.rgb = _mix(self.accent, self.theme["background"], 0.35)
            box.line.width = Pt(0.75)
            box.shadow.inherit = False
            box._element.nvSpPr.cNvPr.set("name", f"步骤 {index + 1}：{step['label']}")
            frame = box.text_frame
            frame.word_wrap = True
            frame.margin_left = frame.margin_right = self._em(0.1)
            frame.margin_top = frame.margin_bottom = self._em(0.06)
            frame.vertical_anchor = MSO_ANCHOR.MIDDLE
            frame.paragraphs[0].text = ""
            lines = [step["label"]] + ([step["note"]] if step.get("note") else [])
            self._write(
                box,
                lines,
                size=size,
                color=_mix(self.accent, self.text, 0.55),
                bold=True,
                line=1.2,
                align=PP_ALIGN.CENTER,
            )
            if step.get("note"):
                for run in frame.paragraphs[1].runs:
                    run.font.size = Pt((10 if count >= 5 else 10.5) * self.k)
                    run.font.bold = False
                    run.font.color.rgb = self.muted
            if index < count - 1:
                arrow = slide.shapes.add_shape(
                    MSO_SHAPE.RIGHT_ARROW,
                    Emu(x + box_w + round(gap * 0.12)),
                    Emu(top + box_h // 2 - self._em(0.09)),
                    Emu(round(gap * 0.76)),
                    Emu(self._em(0.18)),
                )
                arrow.adjustments[0] = 0.45
                arrow.adjustments[1] = 0.5
                arrow.fill.solid()
                arrow.fill.fore_color.rgb = _mix(self.accent, self.theme["background"], 0.15)
                arrow.line.fill.background()
                arrow.shadow.inherit = False
                arrow._element.nvSpPr.cNvPr.set("name", "箭头")

    # -- notes and sources ----------------------------------------------------------
    def _footer(self, slide: Any, spec: dict[str, Any], sources: list[dict[str, Any]], flags: Any = ()) -> None:
        if sources:
            size = 9 * self.k
            width = (self.width - 2 * self.margin) / 12700
            credits = [f"[{source['n']}] {source['title']}" for source in sources[:4]]
            credits[-1] += f" 等 {len(sources)} 条" if len(sources) > 4 else ""
            line = "来源："
            for at, credit in enumerate(credits):
                separator = " · " if at else ""
                if _text_width(line + separator + credit, size) > width:
                    room = width - _text_width(line + separator, size)
                    line += separator + _clip_width(credit, room, size)
                    break
                line += separator + credit
        elif "no_source" in flags:
            line = UNSOURCED  # said out loud on the page, as it is on the site
        else:
            return
        box = self._box(slide, self.margin, self.height - self._em(0.46), self.width - 2 * self.margin, self._em(0.3))
        self._write(box, [line], size=9, color=self.muted)

    def _notes(self, slide: Any, spec: dict[str, Any], sources: list[dict[str, Any]]) -> None:
        frame = slide.notes_slide.notes_text_frame
        lines = [spec.get("notes") or "（这一页还没有讲稿）"]
        if spec.get("demo"):
            lines.append("演示模式：这一页由程序拼出，没有经过模型分析，数字和说法请自行核对。")
        if sources:
            lines += ["", "来源"] + [f"[{source['n']}] {source['title']} — {source['url']}" for source in sources]
        frame.text = "\n".join(lines)


# -- measuring text -----------------------------------------------------------------
_WIDE_FROM = 0x2E80  # CJK radicals: a character from here on is one em wide
_NO_BREAK_BEFORE = "，。、；：？！）】》”’,.;:?!)]}%"
_NO_BREAK_AFTER = "（【《“‘([{"
UNSOURCED = "来源：未注明。这一页的说法不是来自检索到的资料，讲之前请核对。"


def _is_wide(ch: str) -> bool:
    return ord(ch) >= _WIDE_FROM and not 0xFF61 <= ord(ch) <= 0xFF9F  # half-width kana


def _text_width(text: str, size: float) -> float:
    """The width of a line in points, estimated: a Chinese character is one em, a Latin letter about half."""
    total = 0.0
    for ch in text:
        if ch == "—":
            total += 1.0
        elif _is_wide(ch):
            total += 1.04
        elif ch == " ":
            total += 0.27
        elif ch.isupper():
            total += 0.66
        elif ch.islower() or ch.isdigit():
            total += 0.53
        else:
            total += 0.32
    return total * size


def _breakable(text: str, at: int) -> bool:
    """Whether a line may be broken before ``text[at]``: after a Chinese character or a space, at the
    edge between Latin and Chinese, never inside a word or beside punctuation that needs its neighbour."""
    before, after = text[at - 1], text[at]
    if after in _NO_BREAK_BEFORE or before in _NO_BREAK_AFTER or after == " ":
        return False
    return before == " " or _is_wide(before) or (_is_wide(after) and before.isascii())


def _fair_break(text: str, width: float, size: float) -> str:
    """A line that would wrap onto a second one, broken by hand where the two lines come out even, so
    that the second is never a stray character or two. Text that fits, or that has no fair break, is
    returned as it is. The break is marked with a vertical tab."""
    need = _text_width(text, size)
    if need <= width * 0.86 or need > width * 1.8:
        return text
    best: tuple[float, str, str] | None = None
    for at in range(3, len(text) - 2):
        if not _breakable(text, at):
            continue
        head, tail = text[:at].rstrip(), text[at:]
        first, second = _text_width(head, size), _text_width(tail, size)
        if first > width * 0.94 or second > width * 0.94 or second < size * 3 or first < size * 3:
            continue
        if best is None or abs(first - need / 2) < best[0]:
            best = (abs(first - need / 2), head, tail)
    return f"{best[1]}\v{best[2]}" if best else text


def _clip_width(text: str, limit: float, size: float) -> str:
    """``text`` cut to fit ``limit`` points, at the end of a word and marked with an ellipsis. Empty
    when less than a few characters would fit."""
    if _text_width(text, size) <= limit:
        return text
    if _text_width("…", size) + size * 4 > limit:
        return ""
    low, high = 0, len(text)
    while low < high:
        middle = (low + high + 1) // 2
        if _text_width(text[:middle] + "…", size) <= limit:
            low = middle
        else:
            high = middle - 1
    cut = text[:low]
    if cut[-1].isascii() and cut[-1].isalnum() and text[low].isascii() and text[low] != " ":
        cut = cut[: cut.rfind(" ")]
    cut = cut.rstrip(" ，、；,;·")
    return cut + "…" if len(cut) >= 4 and _text_width(cut + "…", size) <= limit else ""


# -- drawing details -----------------------------------------------------------------
def _content_layout(presentation: Any, chosen: dict[str, int] | None) -> Any:
    """The layout pages are built on: the one chosen when the template was read, if it is still there."""
    masters = presentation.slide_masters
    if chosen:
        try:
            return masters[chosen["master"]].slide_layouts[chosen["index"]]
        except (IndexError, KeyError):
            pass
    layouts = [layout for master in masters for layout in master.slide_layouts]
    preferred = {"titleOnly": 0, "blank": 1, "obj": 2, "title": 3}
    return min(layouts, key=lambda layout: preferred.get(layout._element.get("type") or "", 9)) if layouts else None


def _bullet(paragraph: Any, color: RGBColor, indent: int) -> None:
    """A round bullet in the theme's colour. python-pptx has no call for it; the markup goes in by hand,
    after the spacing it set and before anything that would follow."""
    properties = paragraph._p.get_or_add_pPr()
    properties.set("marL", str(indent))
    properties.set("indent", str(-indent))
    bullet_color = etree.SubElement(properties, qn("a:buClr"))
    etree.SubElement(bullet_color, qn("a:srgbClr")).set("val", str(color))
    etree.SubElement(properties, qn("a:buFont")).set("typeface", "Arial")
    etree.SubElement(properties, qn("a:buChar")).set("char", "•")


def _cell_rule(cell: Any, color: str) -> None:
    """A hairline under a table cell, drawn before the cell's fill as the schema wants."""
    properties = cell._tc.get_or_add_tcPr()
    line = etree.Element(qn("a:lnB"))
    line.set("w", str(round(0.75 * 12700)))
    fill = etree.SubElement(line, qn("a:solidFill"))
    etree.SubElement(fill, qn("a:srgbClr")).set("val", color)
    etree.SubElement(line, qn("a:prstDash")).set("val", "solid")
    properties.insert(0, line)


def _looks_numeric(value: str) -> bool:
    cleaned = value.strip().replace(",", "").replace("%", "").replace("％", "").replace("‰", "")
    if cleaned.startswith(("+", "-", "≈", "~", "约")):
        cleaned = cleaned[1:].strip()
    return bool(cleaned) and cleaned.replace(".", "", 1).replace("/", "", 1).isdigit()


def _credit(cite: Any, sources: list[dict[str, Any]]) -> str:
    number = int(cite) if str(cite or "").isdigit() else None
    source = next((row for row in sources if row.get("n") == number), None)
    return f"[{number}] {source['title']}" if source else ""


def _chart_colors(
    chart: Any, faces: dict[str, str], palette: list[str], kind: str, k: float, text: str, ink: RGBColor
) -> None:
    """Strip a chart down to what it says: no frame, no grid, no value axis, labels on the marks, theme colours."""
    chart.font.size = Pt(11 * k)
    chart.font.color.rgb = ink
    for properties in chart._chartSpace.iter(qn("c:defRPr")):
        _set_face(properties, faces)
    chart.has_title = False
    series = list(chart.series)
    chart.has_legend = len(series) > 1 or kind == "pie"
    if chart.has_legend:
        chart.legend.position = XL_LEGEND_POSITION.BOTTOM if kind != "pie" else XL_LEGEND_POSITION.RIGHT
        chart.legend.include_in_layout = False
        chart.legend.font.size = Pt(10.5 * k)
    plot = chart.plots[0]
    plot.vary_by_categories = kind == "pie"
    plot.has_data_labels = True
    labels = plot.data_labels
    labels.font.size = Pt(10.5 * k)
    labels.font.color.rgb = ink
    labels.font.bold = kind == "pie"
    labels.number_format = "0.0%" if kind == "pie" else "#,##0.##"
    labels.number_format_is_linked = False
    labels.position = {
        "column": XL_LABEL_POSITION.OUTSIDE_END,
        "bar": XL_LABEL_POSITION.OUTSIDE_END,
        "line": XL_LABEL_POSITION.ABOVE,
        "pie": XL_LABEL_POSITION.OUTSIDE_END,
    }.get(kind, XL_LABEL_POSITION.OUTSIDE_END)
    if kind == "pie":
        labels.show_value = False
        labels.show_percentage = True
    if kind != "pie":  # a pie has no axes
        value_axis = chart.value_axis
        value_axis.has_major_gridlines = False
        value_axis.visible = False
        category_axis = chart.category_axis
        category_axis.major_tick_mark = XL_TICK_MARK.NONE
        category_axis.minor_tick_mark = XL_TICK_MARK.NONE
        category_axis.tick_labels.font.size = Pt(11 * k)
        category_axis.format.line.color.rgb = _mix(text, "FFFFFF", 0.7)
    if hasattr(plot, "gap_width"):
        plot.gap_width = 65 if kind != "bar" else 45
    for index, item in enumerate(series):
        color = _rgb(palette[index % len(palette)])
        if kind == "line":
            item.smooth = False
            item.format.line.color.rgb = color
            item.format.line.width = Pt(2.25 * k)
            item.marker.style = XL_MARKER_STYLE.CIRCLE
            item.marker.size = 7
            item.marker.format.fill.solid()
            item.marker.format.fill.fore_color.rgb = color
            item.marker.format.line.color.rgb = color
        else:
            item.format.fill.solid()
            item.format.fill.fore_color.rgb = color
            item.format.line.fill.background()
    if kind == "pie":
        for point_index, point in enumerate(series[0].points):
            point.format.fill.solid()
            point.format.fill.fore_color.rgb = _rgb(palette[point_index % len(palette)])
            point.format.line.color.rgb = _rgb("FFFFFF")
            point.format.line.width = Pt(1.5)
    _no_frame(chart._chartSpace)


def _no_frame(chart_space: Any) -> None:
    """No fill and no outline around the chart, so the page's own background shows."""
    chart = chart_space.find(qn("c:chart"))
    if chart is None or chart_space.find(qn("c:spPr")) is not None:
        return
    shape_properties = etree.Element(qn("c:spPr"))
    etree.SubElement(shape_properties, qn("a:noFill"))
    line = etree.SubElement(shape_properties, qn("a:ln"))
    etree.SubElement(line, qn("a:noFill"))
    chart.addnext(shape_properties)

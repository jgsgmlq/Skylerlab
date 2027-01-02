"""The PowerPoint template a deck is made from. The file is kept as it was uploaded and read once, for
what the writer of a page needs from it: the size of a page, the layout to build on, where its title
sits, and the colours and fonts of its theme."""

from __future__ import annotations

import io
import math
import re
import zipfile
from pathlib import Path
from typing import Any

from lxml import etree
from pptx import Presentation
from pptx.enum.shapes import PP_PLACEHOLDER
from pptx.opc.constants import RELATIONSHIP_TYPE as RT

EMU_PER_INCH = 914400
_A = "http://schemas.openxmlformats.org/drawingml/2006/main"
_NS = {"a": _A, "p": "http://schemas.openxmlformats.org/presentationml/2006/main"}
# Layouts a generated page can be built on, the most suitable first. A page brings its own shapes, so
# the best layout holds nothing but the title; a layout with a body placeholder would leave an empty
# "Click to add text" frame behind for the reader to delete.
_PREFERRED = ("title_only", "blank", "title_content", "title")
_TITLE_TYPES = (PP_PLACEHOLDER.TITLE, PP_PLACEHOLDER.CENTER_TITLE)
_DEFAULT_FONT = "Microsoft YaHei"
_RATIOS = ((16 / 9, "16:9"), (4 / 3, "4:3"), (16 / 10, "16:10"), (3 / 2, "3:2"))


class TemplateError(ValueError):
    """The uploaded file cannot be used as a template."""


def read_upload(data: bytes, filename: str) -> dict[str, Any]:
    """Check that ``data`` is a PowerPoint file and return what a page is written with."""
    name = (filename or "").strip()
    if not data:
        raise TemplateError("文件是空的")
    if not zipfile.is_zipfile(io.BytesIO(data)):
        raise TemplateError("这不是 PowerPoint 文件，请上传 .pptx")
    try:
        presentation = Presentation(io.BytesIO(data))
        meta = describe(presentation, name)
    except TemplateError:
        raise
    except Exception as exc:
        raise TemplateError("打不开这个文件。只支持 .pptx；.potx 或 .ppt 请先另存为 .pptx") from exc
    return meta


def save_template(decks_dir: Path, deck_id: str, data: bytes) -> Path:
    """Keep the template under the deck's own directory, in the data directory."""
    directory = decks_dir / deck_id
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / "template.pptx"
    path.write_bytes(data)
    return path


def describe(presentation: Any, filename: str = "") -> dict[str, Any]:
    """Everything the writer of a page needs from an opened template."""
    width, height = int(presentation.slide_width), int(presentation.slide_height)
    if not width or not height:
        raise TemplateError("这个文件没有页面尺寸")
    layouts: list[dict[str, Any]] = []
    chosen: dict[str, Any] | None = None
    best = len(_PREFERRED)
    for m, master in enumerate(presentation.slide_masters):
        title_size = _master_title_size(master)
        for index, layout in enumerate(master.slide_layouts):
            row = {
                "name": layout.name,
                "kind": _kind(layout),
                "master": m,
                "index": index,
                "title": _title_box(layout, master),
            }
            layouts.append(row)
            rank = _PREFERRED.index(row["kind"]) if row["kind"] in _PREFERRED else best
            if rank < best:
                chosen, best = {**row, "title_size": title_size}, rank
    theme, fonts = _theme(presentation.slide_masters[0])
    return {
        "filename": filename,
        "width": width,
        "height": height,
        "ratio": _ratio(width, height),
        "pages": len(presentation.slides),
        "layouts": layouts,
        "content_layout": None if chosen is None else {"master": chosen["master"], "index": chosen["index"]},
        "title": None if chosen is None else chosen["title"],
        # The title size of the template, in hundredths of a point; the page's title is never set larger.
        "title_size": 0 if chosen is None else chosen["title_size"],
        "theme": theme,
        "fonts": fonts,
    }


_LAYOUT_KINDS = {
    "title": "title",
    "obj": "title_content",
    "secHead": "section",
    "twoObj": "two_content",
    "twoTxTwoObj": "comparison",
    "titleOnly": "title_only",
    "blank": "blank",
    "objTx": "content_caption",
    "picTx": "picture_caption",
    "vertTx": "vertical",
    "vertTitleAndTx": "vertical",
}


def _kind(layout: Any) -> str:
    """The layout's type as the file names it, in words; ``custom`` for one PowerPoint does not name."""
    return _LAYOUT_KINDS.get(layout._element.get("type") or "", "custom")


def _box(shape: Any) -> dict[str, int] | None:
    if shape is None or None in (shape.left, shape.top, shape.width, shape.height):
        return None
    return {"left": int(shape.left), "top": int(shape.top), "width": int(shape.width), "height": int(shape.height)}


def _title_box(layout: Any, master: Any) -> dict[str, int] | None:
    """Where the title of a page goes on this layout: its own placeholder, else the master's."""
    for placeholder in layout.placeholders:
        if placeholder.placeholder_format.type in _TITLE_TYPES:
            box = _box(placeholder)
            if box is not None:
                return box
            index = placeholder.placeholder_format.idx
            return _box(next((ph for ph in master.placeholders if ph.placeholder_format.idx == index), None))
    return None


def _master_title_size(master: Any) -> int:
    try:
        found = master._element.xpath("./p:txStyles/p:titleStyle/a:lvl1pPr/a:defRPr/@sz")
    except Exception:
        return 0
    return int(found[0]) if found and str(found[0]).isdigit() else 0


def _theme(master: Any) -> tuple[dict[str, str], dict[str, str]]:
    """``(colours, fonts)`` of the first master's theme. A theme may be missing or unusual; then both are empty."""
    try:
        root = etree.fromstring(master.part.part_related_by(RT.THEME).blob)
    except Exception:
        return {}, {}
    colors: dict[str, str] = {}
    for tag in ("dk1", "lt1", "dk2", "lt2", "accent1", "accent2", "accent3", "accent4", "accent5", "accent6", "hlink"):
        element = root.find(f".//a:clrScheme/a:{tag}", _NS)
        if element is None or len(element) == 0:
            continue
        child = element[0]
        # a system colour ("window text") is named by val; the colour it resolved to when the file was saved is lastClr
        value = child.get("lastClr") if child.get("lastClr") else child.get("val")
        if value and re.fullmatch("[0-9A-Fa-f]{6}", value):
            colors[tag] = value.upper()
    # The master's colour map says which of the two dark and light colours is text and which is the page.
    mapping = master._element.find("p:clrMap", _NS)
    text, background = colors.get("dk1", ""), colors.get("lt1", "FFFFFF")
    if mapping is not None:
        text = colors.get(mapping.get("tx1", "dk1"), text)
        background = colors.get(mapping.get("bg1", "lt1"), background)
    theme = {"text": text, "background": background}
    theme.update({key: value for key, value in colors.items() if key.startswith("accent")})
    # Latin and East Asian text each take their own face of the theme. A theme that names no East Asian
    # face (the Office default) leaves Chinese to whatever the reader's system picks; one is chosen here instead.
    fonts = {}
    for role, which in (("title", "major"), ("body", "minor")):
        fonts[role] = {
            "latin": _font(root, which, "latin") or _DEFAULT_FONT,
            "east_asian": _font(root, which, "ea") or _DEFAULT_FONT,
        }
    return theme, fonts


def _font(root: etree._Element, which: str, tag: str) -> str:
    element = root.find(f".//a:fontScheme/a:{which}Font/a:{tag}", _NS)
    return (element.get("typeface") or "").strip() if element is not None else ""


def _ratio(width: int, height: int) -> str:
    for value, label in _RATIOS:
        if math.isclose(width / height, value, rel_tol=0.015):
            return label
    divisor = math.gcd(width, height)
    return f"{width // divisor}:{height // divisor}"

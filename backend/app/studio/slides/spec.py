"""The content of one page, in a form both the preview and the PowerPoint writer draw from.

The model chooses one of five kinds of page and fills in its fields. This module brings whatever came
back into that shape: strings are cleaned, lists are cut to their length, numbers are read out of text,
a page that asks for a figure that was never captured falls back to what it does have, and every
citation number is checked against what was really retrieved.
"""

from __future__ import annotations

import re
from typing import Any

from app.base.agent import SourceRegistry, citation_numbers, validate_citations
from app.base.utils import squash_ws

KINDS = ("figure", "chart", "table", "flow", "bullets")
KIND_LABEL = {"figure": "图示页", "chart": "图表页", "table": "表格页", "flow": "流程页", "bullets": "要点页"}
CHART_TYPES = ("column", "bar", "line", "pie")
MAX_POINTS = 4
MAX_FIGURE_POINTS = 3
# Characters a field may hold on a page of 16:9. The page is for the audience; what does not fit goes to the notes.
LIMITS = {
    "title": 40,
    "takeaway": 64,
    "point": 36,
    "notes": 900,
    "caption": 70,
    "source": 90,
    "cell": 28,
    "category": 14,
    "label": 14,
    "note": 28,
    "unit": 10,
    "name": 16,
}
_SCALE = {"%": 1, "％": 1, "万": 1e4, "亿": 1e8, "千": 1e3, "k": 1e3, "K": 1e3, "M": 1e6, "m": 1e6, "B": 1e9, "b": 1e9}
_NUMBER = re.compile(r"(-?[\d,]*\.?\d+)\s*(%|％|万|亿|千|[kKmMbB])?")
_CELL_NUMBER = re.compile(r"-?\d[\d,]*(?:\.\d+)?")
_MARKUP = re.compile(r"[*_`#>]+")
_TAIL = re.compile(r"[，、；,;:：\s]+$")
_CLAUSE_END = "，；。：,;:"


def parse_number(value: Any) -> float | None:
    """Read a number out of what the model wrote: ``"1,234"``, ``"12%"``, ``"1.2万"`` or a plain float."""
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    text = squash_ws(str(value or "")).replace("−", "-").replace("－", "-").replace("，", ",")
    match = _NUMBER.fullmatch(text)
    if not match:
        return None
    return float(match.group(1).replace(",", "")) * _SCALE.get(match.group(2) or "", 1)


def normalize(
    raw: Any, *, figures: dict[str, dict[str, Any]], registry: SourceRegistry, title_max: int = 30
) -> tuple[dict[str, Any], list[str]]:
    """``(spec, problems)``. The spec is always complete enough to draw; the problems say what was changed or
    still wants a look."""
    raw = raw if isinstance(raw, dict) else {}
    title = _text(raw.get("title"), min(LIMITS["title"], title_max))
    takeaway = _text(raw.get("takeaway"), LIMITS["takeaway"])
    points = _points(raw.get("points"))
    figure = _figure(raw.get("figure"), figures)
    chart = _chart(raw.get("chart"))
    table = _table(raw.get("table"))
    flow = _flow(raw.get("flow"))
    notes = _text(raw.get("notes"), LIMITS["notes"], multiline=True)
    kind = str(raw.get("kind") or "").strip().lower()
    problems: list[str] = []

    if kind not in KINDS:
        kind = ""
    # A page that lacks the body it asked for keeps what it does have, the most visual first.
    for name, body in (("figure", figure), ("chart", chart), ("table", table), ("flow", flow)):
        if kind == name and body is None:
            problems.append(f"{KIND_LABEL[name]}缺少内容，已换一种版式")
            kind = ""
    if not kind:
        kind = next(
            (name for name, body in (("figure", figure), ("chart", chart), ("table", table), ("flow", flow)) if body),
            "bullets",
        )
    if kind == "figure" and points:
        points = points[:MAX_FIGURE_POINTS]
    if kind == "bullets" and figure is not None:
        kind = "figure"  # points beside a picture: the same page, drawn as a split
    if kind == "bullets" and not points and not takeaway:
        problems.append("这一页没有可显示的内容")

    spec: dict[str, Any] = {
        "kind": kind,
        "label": KIND_LABEL[kind],
        "title": title,
        "takeaway": takeaway,
        "points": points if kind in ("bullets", "figure") else [],
        "chart": chart if kind == "chart" else None,
        "table": table if kind == "table" else None,
        "figure": figure,
        "flow": flow if kind == "flow" else None,
        "notes": notes,
    }
    if not title:
        problems.append("这一页没有标题")
    for name in ("chart", "table"):
        body = spec[name]
        if body is not None and not citation_numbers(body.get("source", "")):
            problems.append(f"{KIND_LABEL[name]}的数据没有注明来源")
    spec["citations"] = _citations(spec, registry)
    # the page a picture was taken from is a source of the page, whether or not the text names it
    cited = []
    for value in [(spec["figure"] or {}).get("cite"), *_list(raw.get("cited"))]:
        try:
            cited.append(int(value))
        except (TypeError, ValueError):
            continue  # true, blank or a word: not a number
    for number in cited:
        if registry.get(number) is not None and number not in spec["citations"]:
            spec["citations"].append(number)
    return spec, problems


def _citations(spec: dict[str, Any], registry: SourceRegistry) -> list[int]:
    """Replace citation numbers that were never handed out and list the valid ones in order of appearance."""
    numbers: list[int] = []

    def check(text: str) -> str:
        cleaned, valid, _ = validate_citations(text, registry)
        numbers.extend(valid)
        return cleaned

    spec["title"] = check(spec["title"])
    spec["takeaway"] = check(spec["takeaway"])
    spec["points"] = [check(point) for point in spec["points"]]
    spec["notes"] = check(spec["notes"])
    for name in ("chart", "table"):
        if spec[name] is not None:
            spec[name]["source"] = check(spec[name].get("source", ""))
    if spec["figure"] is not None:
        spec["figure"]["caption"] = check(spec["figure"].get("caption", ""))
    if spec["flow"] is not None:
        for step in spec["flow"]["steps"]:
            step["note"] = check(step.get("note", ""))
    return list(dict.fromkeys(numbers))


def unverified_values(spec: dict[str, Any], evidence: str) -> list[str]:
    """The numbers of a chart or a table that do not occur anywhere in the material the model was given.
    They may still be right (a sum, a share it worked out); they are what the reader should check."""
    haystack = _compact(evidence)
    found: list[str] = []
    chart = spec.get("chart")
    if chart:
        unit = chart.get("unit", "")
        for series in chart["series"]:
            for value in series["values"]:
                if value and not any(_compact(form) in haystack for form in _forms(value, unit)):
                    found.append(f"{value:g}{unit if '%' in unit else ''}")
    table = spec.get("table")
    if table:
        for row in table["rows"]:
            for cell in row:
                for match in _CELL_NUMBER.findall(cell):
                    number = parse_number(match)
                    if number is None or not number:
                        continue
                    if not any(_compact(form) in haystack for form in _forms(number, "")):
                        found.append(match)
    return list(dict.fromkeys(found))


def _forms(value: float, unit: str) -> list[str]:
    """The spellings a number may take in a text: with and without decimals, with a Chinese scale word."""
    forms: set[str] = set()
    for digits in range(3):
        forms.add(f"{value:.{digits}f}")
    for scale, word in ((1e8, "亿"), (1e4, "万")):
        if abs(value) >= scale:
            forms.add(f"{value / scale:.2f}".rstrip("0").rstrip(".") + word)
            forms.add(f"{value / scale:.1f}".rstrip("0").rstrip(".") + word)
    if "%" in unit:
        forms.update(f"{value:.0f}%" for value in (value,))
    return [form for form in forms if form not in ("", "0", "0.0", "0.00")]


def _compact(text: str) -> str:
    return re.sub(r"[\s,，、]+", "", text or "")


def _text(value: Any, limit: int, *, multiline: bool = False) -> str:
    if value is None:
        return ""
    text = str(value).replace("\u00a0", " ").replace("\r", "")
    text = text if multiline else squash_ws(text)
    text = _MARKUP.sub("", text).strip()
    if len(text) > limit:
        # cut at the end of a clause when there is one this far in, then between words, never in
        # the middle of one
        head = text[:limit]
        at = max(head.rfind(mark) for mark in _CLAUSE_END)
        if at < limit * 0.6:
            at = head.rfind(" ")
        text = text[:at] if at >= limit * 0.6 else head
        # a cut line does not end on a comma that promised more
        text = _TAIL.sub("", text) or text
    return text.strip()


def _list(value: Any) -> list[Any]:
    if value is None:
        return []
    return value if isinstance(value, list) else [value]


def _points(value: Any) -> list[str]:
    points = []
    for entry in _list(value)[:MAX_POINTS]:
        if isinstance(entry, dict):
            entry = entry.get("text") or entry.get("point") or ""
        text = _text(entry, LIMITS["point"])
        if text:
            points.append(text)
    return points[:MAX_POINTS]


def _figure(value: Any, figures: dict[str, dict[str, Any]]) -> dict[str, Any] | None:
    """The captured figure the page shows. Only one from the list the model was given qualifies."""
    if isinstance(value, str):
        identifier, caption = value, ""
    elif isinstance(value, dict):
        identifier, caption = value.get("id") or value.get("figure") or "", value.get("caption")
    else:
        return None
    identifier = str(identifier).strip().upper()
    found = figures.get(identifier)
    if found is None:
        return None
    # the capture's own file and source travel with the page, so the writer needs nothing else
    return {
        "id": identifier,
        "caption": _text(caption, LIMITS["caption"]),
        "page_caption": _text(found.get("caption"), LIMITS["caption"]),
        "file": found.get("file", ""),
        "cite": found.get("cite"),
        "url": found.get("url", ""),
    }


def _chart(value: Any) -> dict[str, Any] | None:
    if not isinstance(value, dict):
        return None
    kind = str(value.get("type") or "column").strip().lower()
    kind = kind if kind in CHART_TYPES else "column"
    categories = [_text(entry, LIMITS["category"]) for entry in _list(value.get("categories"))][:8]
    categories = [entry for entry in categories if entry]
    if len(categories) < 2:
        return None
    series = []
    for row in _list(value.get("series"))[:2]:
        if not isinstance(row, dict):
            continue
        values = [parse_number(entry) for entry in _list(row.get("values"))][: len(categories)]
        values += [0.0] * (len(categories) - len(values))
        if any(number is None for number in values):
            continue
        series.append({"name": _text(row.get("name"), LIMITS["name"]), "values": [float(number) for number in values]})
    if kind == "pie":
        series = series[:1]
        if series and any(number < 0 for number in series[0]["values"]):
            series = []
    if not series:
        return None
    return {
        "type": kind,
        "title": _text(value.get("title"), 40),
        "categories": categories,
        "series": series,
        "unit": _text(value.get("unit"), LIMITS["unit"]),
        "source": _text(value.get("source"), LIMITS["source"]),
    }


def _table(value: Any) -> dict[str, Any] | None:
    if not isinstance(value, dict):
        return None
    header = [_text(entry, LIMITS["cell"]) for entry in _list(value.get("header"))][:4]
    header = [entry for entry in header if entry]
    if len(header) < 2:
        return None
    rows = []
    for row in _list(value.get("rows"))[:6]:
        cells = [_text(entry, LIMITS["cell"]) for entry in (_list(row) if isinstance(row, list) else [row])]
        if sum(1 for cell in cells if cell) < 2:
            continue
        cells = (cells + [""] * len(header))[: len(header)]
        rows.append(cells)
    if not rows:
        return None
    return {"header": header, "rows": rows, "source": _text(value.get("source"), LIMITS["source"])}


def _flow(value: Any) -> dict[str, Any] | None:
    if not isinstance(value, dict):
        return None
    steps = []
    for step in _list(value.get("steps"))[:5]:
        label, note = (step.get("label"), step.get("note")) if isinstance(step, dict) else (step, "")
        label = _text(label, LIMITS["label"])
        if label:
            steps.append({"label": label, "note": _text(note, LIMITS["note"])})
    return {"steps": steps} if len(steps) >= 2 else None

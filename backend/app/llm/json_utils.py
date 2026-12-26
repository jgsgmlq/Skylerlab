"""Robust extraction of a JSON value from model output."""

from __future__ import annotations

import json
import re
from collections.abc import Iterator
from typing import Any

_FENCE = re.compile(r"```(?:json|JSON)?\s*\n?(.+?)\n?```", re.S)


def extract_json(text: str | None) -> Any | None:
    """Return the first JSON object or array found in ``text``, or ``None``.

    Models wrap JSON in code fences, prepend prose or leave trailing commas, so plain
    ``json.loads`` is the first attempt, not the only one.
    """
    if not text or not text.strip():
        return None
    fenced = _FENCE.search(text)
    source = fenced.group(1) if fenced else text
    for candidate in _candidates(source):
        try:
            return json.loads(candidate)
        except ValueError:
            continue
    for candidate in _candidates(source):
        try:
            return json.loads(_repair(candidate))
        except ValueError:
            continue
    return None


def _repair(text: str) -> str:
    text = re.sub(r",\s*([}\]])", r"\1", text)  # trailing commas
    text = text.replace("\u201c", '"').replace("\u201d", '"').replace("\u2018", "'").replace("\u2019", "'")
    return text


def _candidates(text: str) -> Iterator[str]:
    stripped = text.strip()
    yield stripped
    start = next((i for i, ch in enumerate(stripped) if ch in "{["), None)
    if start is None:
        return
    opener = stripped[start]
    closer = "}" if opener == "{" else "]"
    depth = 0
    in_string = False
    escaped = False
    for index in range(start, len(stripped)):
        ch = stripped[index]
        if in_string:
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == '"':
                in_string = False
            continue
        if ch == '"':
            in_string = True
        elif ch in "{[":
            depth += 1
        elif ch in "}]":
            depth -= 1
            if depth == 0 and ch == closer:
                yield stripped[start : index + 1]
                return
    yield stripped[start:]

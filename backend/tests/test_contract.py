"""The contract between the back end and the pages, pinned at the HTTP seam.

Every endpoint the front end reads is asked once on a seeded database and its JSON compared with a file under
``golden/``. The seed (``tests/contract.py``) runs through the API on a frozen clock with numbered ids, so the
same seed gives the same bytes on any machine and on any day; the test runs it twice to prove that.

To accept a new shape on purpose: ``UPDATE_GOLDEN=1 pytest tests/test_contract.py``, then read the diff.
"""

from __future__ import annotations

import json
import os
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from tests.contract import Clock, SeedModel, frozen_clock, read_all, seed

GOLDEN = Path(__file__).parent / "golden"


@pytest.fixture
def frozen() -> Iterator[Clock]:
    """Pins the clock and the ids. Asked for before ``make_client``, so the app starts on the pinned clock."""
    with frozen_clock() as clock:
        yield clock


@pytest.fixture
def seeded(frozen, make_client, tmp_path, web):
    model = SeedModel()
    with make_client(model) as (client, _):
        yield seed(client, model, frozen, tmp_path, web)


def _shown(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False)[:200]


def _first_difference(expected: Any, got: Any, path: str = "$") -> str:
    """Where the two stop being the same, as a path into the JSON, or an empty string."""
    if isinstance(expected, dict) and isinstance(got, dict):
        for key in sorted(expected.keys() | got.keys()):
            if key not in got:
                return f"{path}.{key}: only in the golden file"
            if key not in expected:
                return f"{path}.{key}: only in the answer"
            found = _first_difference(expected[key], got[key], f"{path}.{key}")
            if found:
                return found
        return ""
    if isinstance(expected, list) and isinstance(got, list):
        if len(expected) != len(got):
            return f"{path}: {len(got)} items in the answer, {len(expected)} in the golden file"
        for index, (want, have) in enumerate(zip(expected, got, strict=True)):
            found = _first_difference(want, have, f"{path}[{index}]")
            if found:
                return found
        return ""
    if expected == got:
        return ""
    return f"{path}: golden {_shown(expected)} / answer {_shown(got)}"


def _write(path: Path, record: dict[str, Any]) -> None:
    path.write_text(json.dumps(record, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")


@pytest.mark.parametrize("pass_", [1, 2])
def test_every_read_matches_its_golden_file(seeded, pass_):
    ids, journey = seeded
    assert not journey.model.unanswered, "the scripted model was asked for something it has no answer for"
    got = read_all(journey.client, ids, journey.data_dir)
    if os.environ.get("CONTRACT_DUMP"):
        dump = {"ids": ids, "reads": got, "raw": journey.raw, "unanswered": journey.model.unanswered}
        Path(os.environ["CONTRACT_DUMP"]).write_text(json.dumps(dump, ensure_ascii=False, indent=1), encoding="utf-8")
    if os.environ.get("UPDATE_GOLDEN") and pass_ == 1:  # the second pass then checks the first one's files
        GOLDEN.mkdir(exist_ok=True)
        for name, record in got.items():
            _write(GOLDEN / f"{name}.json", record)
    failures = []
    missing = []
    for name, record in got.items():
        file = GOLDEN / f"{name}.json"
        if not file.is_file():
            missing.append(name)
            continue
        expected = json.loads(file.read_text(encoding="utf-8"))
        if record != expected:
            failures.append(f"{name} ({record['path']}): {_first_difference(expected, record)}")
        elif _dumped(expected) != _dumped(record):  # same JSON, other key order
            failures.append(f"{name}: keys come in another order than the golden file")
    assert not missing, f"no golden file for: {', '.join(missing)}"
    assert not failures, "\n".join(failures)


def _dumped(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False)


# What each read must hold to count as covered (spec, 覆盖规则): a list of at least so many, or a text of at least
# so many characters, at a path into the answer. An empty list on a seeded database proves nothing about its rows.
REQUIRED: dict[str, list[tuple[str, int]]] = {
    "models": [("models", 1)],
    "usage": [("calls", 1)],
    "backups": [("backups", 1)],
    "runs": [("runs", 1)],
    "run": [("result.sources", 1), ("events", 3)],
    "run-events": [("events", 3)],
    "items": [("items", 1)],
    "item": [("relations", 1), ("topics", 1)],
    "item-content": [("text", 200)],
    "item-related": [("related", 1)],
    "radar-runs": [("runs", 1)],
    "presets": [("presets", 1)],
    "questions": [("active", 1), ("proposed", 1)],
    "leads": [("leads", 1)],
    "feeds": [("feeds", 1)],
    "topics": [("tree", 1)],
    "cases": [("cases", 1), ("teams", 1)],
    "authors": [("authors", 1)],
    "node": [("facets", 1)],
    "points": [("points", 1)],
    "proposals": [("proposals", 1)],
    "research-topics": [("topics", 1)],
    "research-topic": [("versions", 2), ("notes", 1), ("cards", 1), ("runs", 1)],
    "topic-card-search": [("cards", 1)],
    "topic-diff": [("new", 1)],
    "topic-version": [("version.claims", 1)],
    "topic-estimate": [("evidence", 0)],
    "research-list": [("runs", 1)],
    "docs": [("docs", 1)],
    "decks": [("decks", 1)],
    "deck": [("slides", 1)],
    "slide": [("slide.sources", 1)],
    "deck-plan": [("pages", 1), ("templates", 1)],
    "reviews": [("reviews", 1)],
    "review-material": [("lines", 1)],
    "dashboard": [("focus", 1), ("sections", 1)],
    "trails": [("trails", 1)],
    "conversations": [("conversations", 1)],
    "conversation-current": [("messages", 1)],
    "conversation-messages": [("messages", 1)],
    "explainer": [("explainer.citations", 1)],
    "tutor-messages": [("messages", 2)],
    "briefs": [("briefs", 1)],
}


def _at(value: Any, path: str) -> Any:
    for key in path.split("."):
        value = value[int(key)] if isinstance(value, list) else value[key]
    return value


def test_every_read_holds_something(seeded):
    """The seed makes every list non-empty; a golden of empty lists would whatever the rows become."""
    ids, journey = seeded
    got = read_all(journey.client, ids, journey.data_dir)
    thin = []
    for name, wanted in REQUIRED.items():
        if name == "deck-asset":
            continue
        for path, least in wanted:
            try:
                value = _at(got[name]["json"], path)
            except (KeyError, IndexError, TypeError):
                thin.append(f"{name}: {path} is missing")
                continue
            size = len(value) if isinstance(value, (list, dict, str)) else 1
            if size < max(least, 1):
                thin.append(f"{name}: {path} has {size}, fewer than {least}")
    cards = sum(1 for root in got["tree"]["json"]["roots"] for card in _cards(root))
    if cards < 4:
        thin.append(f"tree: {cards} cards under the roots, fewer than 4")
    assert not thin, "\n".join(thin)


def _cards(node: dict[str, Any]) -> list[dict[str, Any]]:
    mine = [node] if node["kind"] == "card" else []
    return mine + [card for child in node["children"] for card in _cards(child)]

"""The rest of the contract: what the documents promise, what an error looks like, what a file endpoint is.

``test_contract.py`` pins the JSON of every read against its golden file; this module pins three things around
it: every read declares its response in the OpenAPI document (so the types can be generated from it, ADR 0016),
a wrong id or a wrong argument answers with the error shape the pages already meet, and the two file endpoints
answer with a file.
"""

from __future__ import annotations

import re
from typing import Any

from fastapi.testclient import TestClient

from tests import test_contract as contract_tests
from tests.contract import FILE_READS, READS, fill

frozen = contract_tests.frozen  # the seed's fixtures, by assignment: pytest finds them, ruff sees them used
seeded = contract_tests.seeded

ID_STAMPS = ("paper", "run", "item", "card", "topic", "conversation", "deck", "slide")


def _alike(path: str) -> str:
    """A path with whatever is between the braces dropped: the tests name their placeholders their own way."""
    return re.sub(r"\{[^}]+\}", "{}", path)


def _operation(paths: dict[str, Any], path: str) -> dict[str, Any]:
    wanted = _alike(f"/api{path}")
    for known, item in paths.items():
        if _alike(known) == wanted:
            return item.get("get") or {}
    return {}


def _response_schema(paths: dict[str, Any], path: str, content_type: str) -> dict[str, Any]:
    responses = _operation(paths, path).get("responses") or {}
    content = (responses.get("200") or {}).get("content") or {}
    return (content.get(content_type) or {}).get("schema") or {}


def _declares(schema: dict[str, Any]) -> bool:
    """A schema that says something: a reference, an object, a list, or a choice between those."""
    named = ("$ref", "properties", "anyOf")
    return any(schema.get(key) for key in named) or schema.get("type") == "array"


def test_every_read_declares_what_it_returns(client: TestClient):
    paths = client.get("/api/openapi.json").json()["paths"]
    missing = []
    for name, path, _ in READS:
        if not _declares(_response_schema(paths, path, "application/json")):
            missing.append(name)
    for name, path in FILE_READS:
        content = (_operation(paths, path).get("responses") or {}).get("200", {}).get("content") or {}
        wanted = (
            "application/vnd.openxmlformats-officedocument.presentationml.presentation"
            if name == "deck-download"
            else "image/png"
        )
        if wanted not in content:  # a file is declared by its type, not by a JSON schema
            missing.append(name)
    assert not missing, f"no response declared for: {', '.join(missing)}"


def test_a_wrong_id_is_a_not_found_with_a_sentence(client: TestClient):
    """Every read that names an object refuses an id that does not exist the same way: 404 and a string."""
    checked = []
    for name, path, query in READS:
        stamps = [stamp for stamp in ID_STAMPS if "{" + stamp + "}" in path]
        if not stamps:
            continue
        wrong = (path + query).replace("{n}", "99")  # a version that does not exist
        for stamp in stamps:
            wrong = wrong.replace("{" + stamp + "}", "nope")
        response = client.get(f"/api{wrong}")
        assert response.status_code == 404, f"{name}: {response.status_code} {response.text[:120]}"
        body = response.json()
        assert isinstance(body, dict) and isinstance(body.get("detail"), str) and body["detail"], name
        checked.append(name)
    assert len(checked) >= 15


def test_a_wrong_argument_answers_with_the_error_shape_the_pages_know(seeded):
    """A value the service refuses is a 400 with a sentence; a value the framework cannot read is a 422 with a
    list of what was wrong and where. Reads clamp paging silently today: there is no 400 of that kind to pin."""
    ids, journey = seeded
    client = journey.client
    refused = client.get(f"/api/research-topics/{ids['topic']}/diff?from=1")
    assert refused.status_code == 400 and isinstance(refused.json()["detail"], str)
    assert refused.json()["detail"]
    unreadable = client.get(f"/api/research-topics/{ids['topic']}/versions/x")
    assert unreadable.status_code == 422
    (problem,) = unreadable.json()["detail"]
    assert set(problem) == {"type", "loc", "msg", "input"} and problem["loc"] == ["path", "number"]
    too_small = client.get("/api/kb/cases?limit=0")
    assert too_small.status_code == 422 and too_small.json()["detail"][0]["loc"] == ["query", "limit"]


def test_the_two_file_endpoints_answer_with_a_file(seeded):
    """A deck downloads as a pptx. An asset is a screenshot of a page, which needs Chrome: with none taken the
    address answers 404 with a sentence, and that is what is pinned here."""
    ids, journey = seeded
    client = journey.client
    download = fill("/slides/decks/{deck}/download", ids)
    response = client.get(f"/api{download}")
    kind = response.headers.get("content-type", "")
    assert response.status_code == 200, response.text[:120]
    assert kind.startswith("application/vnd.openxmlformats-officedocument.presentationml"), kind
    assert len(response.content) > 1000
    asset = fill("/slides/decks/{deck}/assets/{asset}", ids)
    response = client.get(f"/api{asset}")
    assert response.status_code == 404 and response.json()["detail"] == "文件不存在"

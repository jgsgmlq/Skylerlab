"""The front end under web/ is read from disk with no build and no versioned file names, so every page, script and
stylesheet goes out with ``Cache-Control: no-cache``: the browser stores it and revalidates on each load. On
2026-12-30 Chrome kept a heuristically fresh old ``app.js`` across a normal reload, and a fix looked not to work."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from app.base.config import load_settings
from app.container import Services
from app.main import create_app

PAGE = "<!doctype html><title>t</title>"


def test_pages_scripts_and_stylesheets_are_asked_about_on_every_load(tmp_path: Path) -> None:
    dist = tmp_path / "dist"
    dist.mkdir()
    (dist / "index.html").write_text(PAGE, encoding="utf-8")
    (dist / "app.js").write_text("console.log(1)", encoding="utf-8")
    (dist / "style.css").write_text("body{}", encoding="utf-8")
    settings = load_settings(
        data_dir=tmp_path / "data",
        database_path=tmp_path / "data" / "hub.db",
        frontend_dist=dist,
        log_level="WARNING",
        llm_provider="demo",
        tavily_api_key=None,
        tavily_fallback_key=None,
        zhipu_search_api_key=None,
        github_token=None,
        chrome_path="off",  # no browser is started from a test
    )
    app = create_app(settings, services=Services.build(settings), start_scheduler=False)
    try:
        with TestClient(app) as client:
            for path in ("/", "/index.html", "/app.js", "/style.css", "/topics/anything"):
                response = client.get(path)
                assert response.status_code == 200, path
                assert response.headers["cache-control"] == "no-cache", path
            assert client.get("/app.js").text == "console.log(1)"
            assert client.get("/topics/anything").text == PAGE  # the catch-all answers with the page
            assert client.get("/api/nothing").status_code == 404  # and keeps its hands off the API
    finally:
        app.state.services.close()

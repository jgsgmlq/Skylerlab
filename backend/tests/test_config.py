from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.config import _ALIASES, ROOT_DIR, Settings, load_settings
from app.container import Services

TEMPLATE = ROOT_DIR / ".env.example"


@pytest.fixture(autouse=True)
def no_ambient_configuration(monkeypatch) -> None:
    """Keep whatever the developer's shell exports from leaking into these tests."""
    names = {name.upper() for name in Settings.model_fields}
    names.update(alias for aliases in _ALIASES.values() for alias in aliases)
    for name in names:
        monkeypatch.delenv(name, raising=False)


def from_template(tmp_path: Path, **replace: str) -> Settings:
    """Load settings from a copy of the shipped template, which is what ``cp .env.example .env`` produces."""
    lines = []
    for line in TEMPLATE.read_text(encoding="utf-8").splitlines():
        name = line.partition("=")[0]
        if name in replace:
            line = f"{name}={replace.pop(name)}"
        lines.append(line)
    env_file = tmp_path / ".env"
    env_file.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return Settings(_env_file=env_file)


def test_shipped_template_loads_and_keeps_the_defaults(tmp_path: Path):
    settings = from_template(tmp_path)

    assert settings.llm_provider == "glm"
    assert settings.llm_mode == "demo"
    assert settings.llm_max_tokens is None
    assert settings.database_path is None
    assert settings.data_dir == ROOT_DIR / "data"
    assert settings.frontend_dist == ROOT_DIR / "frontend" / "dist"
    assert settings.db_path == ROOT_DIR / "data" / "hub.db"
    assert settings.http_timeout == 40.0
    assert settings.chrome_path is None  # blank: the browser is looked for, the step is not turned off
    assert settings.capture_timeout == 20.0 and settings.max_upload_mb == 60


def test_the_browser_for_captures_is_looked_for_unless_the_step_is_turned_off(tmp_path: Path):
    assert from_template(tmp_path, CHROME_PATH="off").chrome_binary is None
    assert from_template(tmp_path, CHROME_PATH=str(tmp_path / "nowhere")).chrome_binary is None
    browser = tmp_path / "chrome"
    browser.write_bytes(b"")
    assert from_template(tmp_path, CHROME_PATH=str(browser)).chrome_binary == browser


def test_standard_key_pasted_into_the_template_enables_glm_and_web_search(tmp_path: Path):
    settings = from_template(tmp_path, LLM_API_KEY="test-key")

    assert settings.provider_key == "glm"
    assert settings.resolved_base_url == "https://open.bigmodel.cn/api/paas/v4"
    assert settings.resolved_model == "glm-5.4"
    assert settings.zhipu_search_key_effective == "test-key"
    assert settings.public()["has_key"] is True
    assert "test-key" not in json.dumps(settings.public())


def test_blank_environment_variable_means_unset(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("LLM_API_KEY", "")
    monkeypatch.setenv("LLM_MAX_TOKENS", "")

    settings = Settings(_env_file=tmp_path / "missing.env")

    assert settings.llm_mode == "demo"
    assert settings.llm_max_tokens is None


def test_model_calls_wait_for_the_llm_timeout_not_the_source_timeout(tmp_path: Path):
    settings = load_settings(
        data_dir=tmp_path / "data",
        frontend_dist=tmp_path / "no-dist",
        llm_provider="glm",
        llm_api_key="test-key",
        http_timeout=5,
        llm_timeout=123,
    )
    services = Services.build(settings)
    try:
        assert services.http.timeout.read == 5  # sources give up quickly
        assert services.llm.http.timeout.read == 123 and services.llm.http is not services.http
    finally:
        services.close()
    assert services.llm.http.is_closed

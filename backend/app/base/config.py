"""Runtime configuration.

Every secret comes from the environment or from a `.env` file; nothing here is hard-coded.
Provider presets only map a short name to a base URL (and, where verified, a default model).
Business code reads ``Settings`` values and never names a vendor.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from dotenv import dotenv_values
from pydantic import PrivateAttr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parents[2]  # backend/, three up from app/base/config.py
ROOT_DIR = BACKEND_DIR.parent
ENV_FILES = (ROOT_DIR / ".env", BACKEND_DIR / ".env")

# name -> (label, base_url, default model or None)
PRESETS: dict[str, tuple[str, str | None, str | None]] = {
    "glm": ("智谱 GLM（标准 API Key）", "https://open.bigmodel.cn/api/paas/v4", "glm-5.4"),
    "glm-coding-plan": ("智谱 GLM（Coding Plan Key）", "https://open.bigmodel.cn/api/coding/paas/v4", "glm-5.4"),
    "deepseek": ("DeepSeek", "https://api.deepseek.com/v1", None),
    "qwen": ("通义千问（百炼兼容模式）", "https://dashscope.aliyuncs.com/compatible-mode/v1", None),
    "moonshot": ("Moonshot Kimi", "https://api.moonshot.cn/v1", None),
    "openai": ("OpenAI", "https://api.openai.com/v1", None),
    "ollama": ("Ollama（本地）", "http://localhost:11434/v1", None),
}

_PROVIDER_ALIASES = {
    "auto": "auto",
    "demo": "demo",
    "none": "demo",
    "mock": "demo",
    "glm": "glm",
    "zhipu": "glm",
    "bigmodel": "glm",
    "zai": "glm",
    "glm-coding-plan": "glm-coding-plan",
    "glm_coding_plan": "glm-coding-plan",
    "coding-plan": "glm-coding-plan",
    "coding_plan": "glm-coding-plan",
    "openai_compatible": "custom",
    "custom": "custom",
    "openai": "openai",
    "deepseek": "deepseek",
    "qwen": "qwen",
    "dashscope": "qwen",
    "moonshot": "moonshot",
    "kimi": "moonshot",
    "ollama": "ollama",
}

# Alternative variable names accepted for the same setting.
_ALIASES: dict[str, tuple[str, ...]] = {
    "llm_api_key": ("ZAI_API_KEY", "ZHIPUAI_API_KEY", "ZHIPU_API_KEY", "GLM_API_KEY"),
    "zhipu_search_api_key": ("ZHIPU_SEARCH_KEY", "ZHIPU_WEB_SEARCH_KEY"),
    "tavily_api_key": ("TAVILY_KEY",),
}

LOCAL_PROVIDERS = {"ollama"}


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=tuple(str(p) for p in ENV_FILES),
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
        # A variable left blank means "use the default", the same as leaving the line out. Without this a
        # blank integer fails validation and a blank path becomes the working directory.
        env_ignore_empty=True,
    )

    # App
    app_name: str = "My AI Intelligence Hub"
    data_dir: Path = ROOT_DIR / "data"
    database_path: Path | None = None
    # The front end is the static folder web/, served by this process.
    # FRONTEND_DIST points elsewhere to serve another one (frontend/dist is the old React build).
    frontend_dist: Path = ROOT_DIR / "web"
    cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173"
    log_level: str = "INFO"
    host: str = "127.0.0.1"
    port: int = 8000

    # LLM
    llm_provider: str = "auto"
    llm_api_key: str | None = None
    llm_base_url: str | None = None
    llm_model: str | None = None
    llm_fast_model: str | None = None
    llm_temperature: float = 0.6
    # A model that thinks before answering takes minutes on a long reply; 240 s cut off real analysis batches.
    llm_timeout: float = 600.0
    llm_max_tokens: int | None = None
    llm_extra_json: str = "{}"

    # Search providers
    tavily_api_key: str | None = None
    tavily_fallback_key: str | None = None  # asked when the first key's plan is exhausted
    zhipu_search_api_key: str | None = None
    zhipu_search_engine: str = "search_std"
    github_token: str | None = None
    # Official blog pages can take over 20 s to answer from some networks; a timed-out read is reported as such.
    http_timeout: float = 40.0
    http_user_agent: str = (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/126.0 Safari/537.36 AIIntelligenceHub/0.1"
    )

    # Runtime budget
    max_concurrent_jobs: int = 2
    # Items per analysis request.
    analysis_batch_size: int = 8
    # Analysis requests in flight at once. One batch takes minutes and accounts allow a few concurrent
    # requests, so this is what keeps a scan from waiting a quarter of an hour at the end.
    analysis_workers: int = 4

    # Slides
    # Browser that photographs the figures of a source page for a slide. Unset or blank, the usual macOS,
    # Linux and Windows installations are looked in; "off" or "none" turns the step off.
    chrome_path: str | None = None
    # Seconds a page is given to load before its figures are taken, and the longest a capture may take in all.
    capture_timeout: float = 20.0
    max_upload_mb: int = 60

    _provider_key: str = PrivateAttr(default="demo")
    _resolved_base_url: str | None = PrivateAttr(default=None)
    _resolved_model: str | None = PrivateAttr(default=None)

    @field_validator("chrome_path", mode="before")
    @classmethod
    def _blank_browser_is_unset(cls, value: Any) -> Any:
        # the shipped template leaves the variable blank, and a blank variable means "not filled in"
        return None if isinstance(value, str) and not value.strip() else value

    @model_validator(mode="after")
    def _resolve_provider(self) -> Settings:
        raw = (self.llm_provider or "auto").strip().lower()
        key = _PROVIDER_ALIASES.get(raw, "custom")
        has_key = bool(self.llm_api_key)
        if key == "auto":
            if not has_key:
                key = "demo"
            elif self.llm_base_url:
                key = "custom"
            else:
                key = "glm"
        if key != "demo" and key not in LOCAL_PROVIDERS and not has_key:
            key = "demo"
        if key == "demo":
            return self
        _, base_url, model = PRESETS.get(key, ("自定义 OpenAI 兼容服务", None, None))
        self._provider_key = key
        self._resolved_base_url = (self.llm_base_url or base_url or "").rstrip("/") or None
        self._resolved_model = self.llm_model or model
        return self

    # -- derived values ---------------------------------------------------
    @property
    def llm_mode(self) -> str:
        return "demo" if self._provider_key == "demo" else "live"

    @property
    def provider_key(self) -> str:
        return self._provider_key

    @property
    def provider_label(self) -> str:
        return PRESETS.get(self._provider_key, ("自定义 OpenAI 兼容服务", None, None))[0]

    @property
    def resolved_base_url(self) -> str | None:
        return self._resolved_base_url

    @property
    def resolved_model(self) -> str | None:
        return self._resolved_model

    @property
    def fast_model(self) -> str | None:
        return self.llm_fast_model or self._resolved_model

    @property
    def zhipu_search_key_effective(self) -> str | None:
        """A standard GLM key also authorises the Web Search API, so it is reused unless overridden."""
        if self.zhipu_search_api_key:
            return self.zhipu_search_api_key
        if self._provider_key == "glm" and self.llm_api_key:
            return self.llm_api_key
        return None

    @property
    def db_path(self) -> Path:
        return self.database_path or (self.data_dir / "hub.db")

    @property
    def reports_dir(self) -> Path:
        return self.data_dir / "reports"

    @property
    def decks_dir(self) -> Path:
        return self.data_dir / "decks"

    @property
    def chrome_binary(self) -> Path | None:
        """The browser to capture with, or ``None`` when there is none to use."""
        if self.chrome_path is not None:
            wanted = self.chrome_path.strip().lower()
            if wanted in ("none", "off"):
                return None
            if wanted != "auto":
                candidate = Path(self.chrome_path.strip()).expanduser()
                return candidate if candidate.is_file() else None
        for candidate in (
            Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"),
            Path("/Applications/Chromium.app/Contents/MacOS/Chromium"),
            Path("/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge"),
            *(
                Path(root, name)
                for root in ("/usr/bin", "/usr/local/bin", "/opt/homebrew/bin", "/snap/bin")
                for name in ("google-chrome", "google-chrome-stable", "chromium", "chromium-browser", "microsoft-edge")
            ),
        ):
            if candidate.is_file():
                return candidate
        return None

    @property
    def extra_body(self) -> dict[str, Any]:
        if not self.llm_extra_json or self.llm_extra_json.strip() in ("", "{}"):
            return {}
        try:
            value = json.loads(self.llm_extra_json)
            return value if isinstance(value, dict) else {}
        except ValueError:
            return {}

    def public(self) -> dict[str, Any]:
        """Configuration that is safe to show in the UI or logs."""
        return {
            "provider": self._provider_key,
            "provider_label": self.provider_label,
            "mode": self.llm_mode,
            "base_url": self._resolved_base_url,
            "model": self._resolved_model,
            "fast_model": self.fast_model,
            "has_key": bool(self.llm_api_key),
            "data_dir": str(self.data_dir),
        }


def load_settings(**overrides: Any) -> Settings:
    """Build settings from defaults < ``.env`` < environment < ``overrides``.

    Vendor-style variable names (``ZAI_API_KEY``…) are mapped onto the canonical names so an
    existing shell setup keeps working.
    """
    file_values: dict[str, str] = {}
    for path in ENV_FILES:
        if path.is_file():
            file_values.update({k: v for k, v in dotenv_values(path).items() if v not in (None, "")})

    def pick(canonical: str) -> str | None:
        names = (canonical, *_ALIASES.get(canonical, ()))
        for source in (os.environ, file_values):
            for name in names:
                if source.get(name):
                    return source[name]
        return None

    resolved = {
        "llm_api_key": pick("LLM_API_KEY"),
        "tavily_api_key": pick("TAVILY_API_KEY"),
        "tavily_fallback_key": pick("TAVILY_FALLBACK_API_KEY"),
        "zhipu_search_api_key": pick("ZHIPU_SEARCH_API_KEY"),
        "github_token": pick("GITHUB_TOKEN"),
    }
    values = {key: value for key, value in resolved.items() if value is not None}
    return Settings(**{**values, **overrides})


def redact(value: str | None) -> str:
    """Mask everything but the last four characters of a secret."""
    if not value:
        return ""
    return "…" + value[-4:] if len(value) > 8 else "…"

"""``python -m app`` starts the server with the configured host and port."""

from __future__ import annotations

import sys

import uvicorn

from app.base.config import load_settings
from app.base.db import SchemaBehind
from app.main import create_app

settings = load_settings()

try:
    app = create_app(settings)
except SchemaBehind as behind:  # the tables of this database are behind the code; they move by command only
    print(f"没有启动：{behind}", file=sys.stderr)
    raise SystemExit(2) from behind

if __name__ == "__main__":
    uvicorn.run(app, host=settings.host, port=settings.port, log_level=settings.log_level.lower())

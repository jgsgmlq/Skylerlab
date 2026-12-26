"""``python -m app`` starts the server with the configured host and port."""

from __future__ import annotations

import uvicorn

from app.config import load_settings
from app.main import create_app

settings = load_settings()

app = create_app(settings)

if __name__ == "__main__":
    uvicorn.run(app, host=settings.host, port=settings.port, log_level=settings.log_level.lower())

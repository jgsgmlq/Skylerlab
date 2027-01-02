"""The OpenAPI document of the back end, as JSON on standard output, without starting a server.

    cd backend && PYTHONPATH=. .venv/bin/python ../tools/openapi-dump.py

``tools/types.mjs`` runs this and feeds the document to ``tools/lib/gen-web-types.mjs``: the front end's types come
from here, so the two sides cannot drift without ``npm run check`` saying so. The settings are the demo ones with
every key removed; the routes and the models do not depend on them.
"""

import json
import pathlib
import sys
import tempfile

from app.base.config import load_settings
from app.main import create_app


def main() -> None:
    d = tempfile.mkdtemp()
    settings = load_settings(
        data_dir=pathlib.Path(d),
        database_path=pathlib.Path(d) / "hub.db",
        frontend_dist=pathlib.Path(d) / "none",
        log_level="ERROR",
        llm_provider="demo",
        tavily_api_key=None,
        tavily_fallback_key=None,
        zhipu_search_api_key=None,
        github_token=None,
        chrome_path="off",
    )
    app = create_app(settings, start_scheduler=False)
    json.dump(app.openapi(), sys.stdout, ensure_ascii=False, indent=1, default=str)
    sys.stdout.write("\n")


if __name__ == "__main__":
    main()

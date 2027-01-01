"""The Hub on a copy of the database, for development and acceptance checks.

The pages come from the working tree's web/, the scheduler is off, search and GitHub keys are absent and the model key is
a placeholder that cannot reach anything, so nothing here can spend money or touch the daily scan. Start and stop it with
tools/dev-instance.sh, not by hand. The live database is read once, to copy it, and is refused as a working database."""

from __future__ import annotations

import argparse
import os
import sqlite3
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LIVE_DB = ROOT / "data" / "hub.db"


def is_live(database: Path) -> bool:
    """Compare resolved paths so that a symlink or a stray ``..`` cannot make the copy be the live file."""
    return database.resolve() == LIVE_DB.resolve()


def copy_live_database(target: Path) -> None:
    if is_live(target):
        raise SystemExit(f"{target} is the live database; the development copy is made somewhere else")
    target.parent.mkdir(parents=True, exist_ok=True)
    for stale in (target, target.with_name(target.name + "-wal"), target.with_name(target.name + "-shm")):
        stale.unlink(missing_ok=True)
    # sqlite3's backup API reads a consistent snapshot of a WAL database; copying the file would not
    source = sqlite3.connect(f"file:{LIVE_DB}?mode=ro", uri=True)
    destination = sqlite3.connect(target)
    try:
        source.backup(destination)
    finally:
        destination.close()
        source.close()


def serve(data_dir: Path, port: int) -> None:
    database = data_dir / "hub.db"
    if is_live(database):
        raise SystemExit("the development instance refuses to open the live database")
    if not database.is_file():
        raise SystemExit(f"no database copy at {database}; run: bash tools/dev-instance.sh start (it makes one)")
    sys.path.insert(0, str(ROOT / "backend"))
    os.chdir(ROOT / "backend")

    import uvicorn

    from app.base.config import load_settings
    from app.base.db import SchemaBehind
    from app.main import create_app

    settings = load_settings(
        data_dir=data_dir,
        database_path=database,
        frontend_dist=ROOT / "web",
        log_level="WARNING",
        llm_provider="glm",
        llm_api_key="not-a-key-only-for-the-development-instance",
        tavily_api_key=None,
        tavily_fallback_key=None,
        zhipu_search_api_key=None,
        github_token=None,
        chrome_path="off",
    )
    try:
        app = create_app(settings, start_scheduler=False)
    except SchemaBehind as behind:
        # the copy comes from a database that was not brought up yet (copies made before 2027-01-01 did)
        raise SystemExit(
            f"the tables of this copy are behind the code: {behind}\n"
            f"move the copy first: cd backend && .venv/bin/python -m app.migrate upgrade --data-dir {data_dir} --apply"
        ) from behind
    uvicorn.run(app, host="127.0.0.1", port=port, log_level="warning")


def spawn(data_dir: Path, port: int) -> None:
    """Start ``serve`` in a session of its own, so the instance outlives the shell that started it."""
    log = open(data_dir / "server.out", "ab")
    try:
        subprocess.Popen(
            [sys.executable, __file__, "serve", "--data-dir", str(data_dir), "--port", str(port)],
            stdin=subprocess.DEVNULL,
            stdout=log,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )
    finally:
        log.close()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    copy = commands.add_parser("copy", help="copy the live database to DATA_DIR/hub.db")
    serve_command = commands.add_parser("serve", help="serve DATA_DIR on PORT (foreground)")
    spawn_command = commands.add_parser("spawn", help="start serve in the background, in its own session")
    for sub in (copy, serve_command, spawn_command):
        sub.add_argument("--data-dir", type=Path, default=Path("/tmp/hub-live/data"))
    for sub in (serve_command, spawn_command):
        sub.add_argument("--port", type=int, default=8031)
    args = parser.parse_args()
    if args.command == "copy":
        copy_live_database(args.data_dir / "hub.db")
        print(f"copied {LIVE_DB.stat().st_size // 1_000_000} MB to {args.data_dir / 'hub.db'}")
    elif args.command == "spawn":
        spawn(args.data_dir, args.port)
    else:
        serve(args.data_dir, args.port)


if __name__ == "__main__":
    main()

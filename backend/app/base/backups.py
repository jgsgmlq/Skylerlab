"""Copies of the database, made with SQLite's own backup API: consistent while other connections keep reading and
writing, and whole even when the making is cut off.

``api/data.py`` makes one when the reader clicks; ``app/research/migrate_topics.py`` makes one before it changes the
old rows. Both are named the same way, and a file that is there is never overwritten."""

from __future__ import annotations

import sqlite3
from datetime import datetime
from itertools import count
from pathlib import Path
from typing import Any


def _free_name(folder: Path, stem: str, now: datetime) -> Path:
    """``<stem>.db`` in ``folder``; when a file of that name is there, ``<stem>-HHMMSS.db``, then
    ``<stem>-HHMMSS-2.db`` and so on. A stem that ends with the time of now is not given it twice."""
    time = f"-{now:%H%M%S}"
    suffixes = [""] if stem.endswith(time) else ["", time]
    for suffix in suffixes:
        if not (folder / f"{stem}{suffix}.db").exists():
            return folder / f"{stem}{suffix}.db"
    for number in count(2):
        if not (folder / f"{stem}{time}-{number}.db").exists():
            return folder / f"{stem}{time}-{number}.db"
    raise AssertionError("unreachable")  # pragma: no cover


def create_backup(source: Path, folder: Path, stem: str | None = None) -> Path:
    """Copy ``source`` into ``folder`` and return the copy.

    The copy is ``hub-YYYYMMDD-HHMMSS.db``, or ``<stem>.db`` when the caller names one, such as
    ``hub-before-topics-20261230``. A file of that name is never overwritten: a time is added to the name instead."""
    source, folder = Path(source), Path(folder)
    if not source.is_file():
        raise FileNotFoundError(f"数据库不存在：{source}")
    folder.mkdir(parents=True, exist_ok=True)
    now = datetime.now()
    target = _free_name(folder, stem or f"hub-{now:%Y%m%d-%H%M%S}", now)
    origin = sqlite3.connect(str(source))
    try:
        dest = sqlite3.connect(str(target))
        try:
            origin.backup(dest)
        except Exception:
            dest.close()
            target.unlink(missing_ok=True)  # not half a copy
            raise
        dest.close()
    finally:
        origin.close()
    return target


def _one(path: Path) -> dict[str, Any]:
    stat = path.stat()
    return {
        "name": path.name,
        "mb": round(stat.st_size / 1_000_000, 1),
        "at": datetime.fromtimestamp(stat.st_mtime).isoformat(),
    }


def list_backups(folder: Path) -> list[dict[str, Any]]:
    """The copies in ``folder``, newest first: the file's name, its size in MB and when it was made."""
    files = (
        sorted(folder.glob("*.db"), key=lambda path: path.stat().st_mtime, reverse=True) if folder.is_dir() else []
    )
    return [_one(path) for path in files]

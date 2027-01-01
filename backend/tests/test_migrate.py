"""``python -m app.migrate``: the rehearsal on a copy decides, ``--apply`` moves the database after a backup, and
a server that is still running stops the whole thing.
"""

from __future__ import annotations

import http.server
import socket
import sqlite3
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from sqlalchemy import create_engine

from app.base import migrations
from app.base.config import Settings, load_settings
from app.migrate import main, status, upgrade
from tests import old_database
from tests.old_database import rows


def _a_port_nobody_listens_on() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


def _old_database_in(folder: Path, port: int | None = None) -> Settings:
    """Settings for a data folder that holds a database from before Alembic, on a port nobody listens on."""
    folder.mkdir(parents=True, exist_ok=True)
    settings = load_settings(
        data_dir=folder, database_path=folder / "hub.db", port=port or _a_port_nobody_listens_on(), log_level="WARNING"
    )
    old_database.build(settings.db_path)
    return settings


def _revision(path: Path) -> str | None:
    engine = create_engine(f"sqlite:///{path}")
    try:
        return migrations.current_revision(engine)
    finally:
        engine.dispose()


def _backups(settings: Settings) -> list[Path]:
    folder = settings.data_dir / "backups"
    return sorted(folder.glob("*.db")) if folder.is_dir() else []


def test_status_says_where_an_old_database_is(tmp_path, capsys):
    settings = _old_database_in(tmp_path / "data")
    assert status(settings) == 0
    out = capsys.readouterr().out
    assert "没有版本记号" in out
    assert migrations.head_revision() in out
    assert "结构和模型有 31 处不同" in out


def test_upgrade_on_its_own_moves_a_copy_and_leaves_the_database(tmp_path, capsys):
    settings = _old_database_in(tmp_path / "data")
    before = rows(settings.db_path)
    assert upgrade(settings, apply=False) == 0
    out = capsys.readouterr().out
    assert "预演通过" in out and "0002_align_patched" in out and "库本身没有动" in out and "--apply" in out
    assert _revision(settings.db_path) is None
    assert rows(settings.db_path) == before
    assert _backups(settings) == []


def test_upgrade_apply_moves_the_database_after_a_backup_that_holds_the_old_rows(tmp_path, capsys):
    settings = _old_database_in(tmp_path / "data")
    before = rows(settings.db_path)
    assert upgrade(settings, apply=True) == 0
    out = capsys.readouterr().out
    assert "备份：" in out and "库本身" in out and "行一行不少" in out
    assert _revision(settings.db_path) == migrations.head_revision()
    engine = create_engine(f"sqlite:///{settings.db_path}")
    try:
        assert migrations.differences(engine) == []
    finally:
        engine.dispose()
    assert rows(settings.db_path) == before
    (backup,) = _backups(settings)
    assert backup.name.startswith("hub-before-migrate-")
    assert rows(backup) == before and _revision(backup) is None  # the database as it was, the way back


def test_an_up_to_date_database_is_left_alone_and_gets_no_second_backup(tmp_path, capsys):
    settings = _old_database_in(tmp_path / "data")
    assert upgrade(settings, apply=True) == 0
    capsys.readouterr()
    assert upgrade(settings, apply=True) == 0
    assert "已经是最新" in capsys.readouterr().out
    assert len(_backups(settings)) == 1


@contextmanager
def _a_server_answering_on_some_port() -> Iterator[int]:
    """Something that answers on a port, like the Hub on 8000: the port number is yielded."""

    class Answer(http.server.BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"{}")

        def log_message(self, *_args) -> None:
            pass

    server = http.server.HTTPServer(("127.0.0.1", 0), Answer)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        yield server.server_address[1]
    finally:
        server.shutdown()
        server.server_close()


def test_the_command_refuses_while_the_server_holds_the_database(tmp_path, capsys):
    with _a_server_answering_on_some_port() as port:
        settings = _old_database_in(tmp_path / "data", port=port)
        before = rows(settings.db_path)
        assert upgrade(settings, apply=True) == 1
        out = capsys.readouterr().out
        assert "先停掉它" in out and str(port) in out
        assert _revision(settings.db_path) is None and rows(settings.db_path) == before
        assert _backups(settings) == []


def test_a_rehearsal_that_fails_stops_before_the_database(tmp_path, capsys):
    settings = _old_database_in(tmp_path / "data")
    with sqlite3.connect(settings.db_path) as db:  # the old table has no foreign key to stop this
        db.execute("UPDATE kb_cases SET doc_id = 'no-such-document' WHERE rowid = (SELECT min(rowid) FROM kb_cases)")
    before = rows(settings.db_path)
    assert upgrade(settings, apply=True) == 1
    out = capsys.readouterr().out
    assert "预演没有通过" in out and "外键" in out
    assert _revision(settings.db_path) is None and rows(settings.db_path) == before
    assert _backups(settings) == []


def test_main_takes_the_command_and_another_data_folder_from_the_command_line(tmp_path, capsys, monkeypatch):
    # The server may keep running: with --data-dir the database is another one, not the one the server holds.
    copy = tmp_path / "copy"
    old_database.build(copy / "hub.db")
    with _a_server_answering_on_some_port() as port:
        monkeypatch.setenv("PORT", str(port))
        assert main(["upgrade", "--apply", "--data-dir", str(copy)]) == 0
        assert main(["status", "--data-dir", str(copy)]) == 0
    out = capsys.readouterr().out
    assert _revision(copy / "hub.db") == migrations.head_revision()
    assert "结构和模型一致" in out and "先停掉" not in out

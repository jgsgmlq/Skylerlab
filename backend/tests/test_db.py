"""What a start does about the tables of a database (ADR 0017): an empty one is made, any other must already be
at the head revision. The patch that once added a missing column on a start is gone; its work is a command now.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest
from sqlalchemy import create_engine

from app.base import migrations
from app.base.db import Database, SchemaBehind
from app.container import Services
from app.main import create_app
from tests import old_database

BACKEND = Path(__file__).resolve().parents[1]


def _engine(path: Path):
    return create_engine(f"sqlite:///{path}")


def test_a_new_database_gets_every_table_on_its_first_start_and_the_next_start_finds_it_ready(tmp_path):
    database = Database(tmp_path / "new.db")
    try:
        database.ensure_schema()
        assert migrations.current_revision(database.engine) == migrations.head_revision()
        assert migrations.differences(database.engine) == []
        database.ensure_schema()
        assert migrations.differences(database.engine) == []
    finally:
        database.dispose()


def test_a_start_refuses_a_database_that_is_not_at_head_changes_nothing_and_names_the_command(tmp_path):
    path = tmp_path / "old.db"
    old_database.build(path)
    before = migrations.picture(_engine(path)), migrations.row_counts(_engine(path))
    database = Database(path)
    try:
        with pytest.raises(SchemaBehind, match="python -m app.migrate upgrade") as refused:
            database.ensure_schema()
        assert refused.value.found is None
        assert (migrations.picture(database.engine), migrations.row_counts(database.engine)) == before

        migrations.upgrade(path)  # the command does what the start would not
        database.ensure_schema()

        migrations.downgrade(path, to=migrations.baseline_revision())
        with pytest.raises(SchemaBehind) as behind:
            database.ensure_schema()
        assert behind.value.found == migrations.baseline_revision()
    finally:
        database.dispose()


def test_the_server_is_not_built_on_a_database_behind_the_code(settings, web):
    from sqlalchemy import text

    old_database.build(settings.db_path)
    with pytest.raises(SchemaBehind):
        create_app(
            settings,
            services=Services.build(settings, http=web.client(), url_resolver=web.resolver),
            start_scheduler=False,
        )
    with create_engine(f"sqlite:///{settings.db_path}").connect() as connection:
        assert (
            connection.execute(text("SELECT count(*) FROM sqlite_master WHERE name = 'alembic_version'")).scalar() == 0
        )


def test_python_m_app_says_why_it_did_not_start_and_how_to_move_the_tables(tmp_path):
    old_database.build(tmp_path / "data" / "hub.db")
    run = subprocess.run(
        [sys.executable, "-m", "app"],
        cwd=BACKEND,
        env={**os.environ, "DATA_DIR": str(tmp_path / "data"), "PORT": "0"},
        capture_output=True,
        text=True,
        timeout=90,
    )
    assert run.returncode == 2, run.stderr[-2000:]
    assert "没有版本记号" in run.stderr and "python -m app.migrate upgrade" in run.stderr

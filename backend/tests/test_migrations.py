"""Three pictures of one database, which must be the same picture: what ``create_all`` makes of the models, what
the scripts make of an empty file, and what they make of the file the app had before Alembic. The rows must come
through untouched.

``0001`` was generated from the models. ``0002`` brings a database from the old column-adding patch up to the
same picture; ``tests/old_database.py`` has such a database, with the CREATE statements of the day.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine

from app.base import migrations
from app.base.db import Base, Database
from app.base.migrations import (
    MigrationFailed,
    baseline_revision,
    current_revision,
    differences,
    downgrade,
    head_revision,
    picture,
    upgrade,
)
from tests.old_database import ROWS, rows
from tests.old_database import build as build_old_database


def _engine(path: Path) -> Engine:
    return create_engine(f"sqlite:///{path}")


def _ddl(path: Path) -> list[tuple]:
    """The CREATE statements as SQLite kept them. A table's lines are sorted: the baseline writes the trailing
    constraints in another order than ``create_all`` does, and the order of those lines means nothing. Quotes
    around a table name are dropped too: SQLite adds them when a table is renamed, and the alignment renames."""
    engine = _engine(path)
    try:
        with engine.connect() as connection:
            return sorted(
                (kind, name, _lines_sorted(kind, sql))
                for kind, name, sql in connection.execute(
                    text(
                        "SELECT type, name, sql FROM sqlite_master "
                        "WHERE name NOT LIKE 'sqlite_%' AND name != :version ORDER BY type, name"
                    ),
                    {"version": migrations.VERSION_TABLE},
                )
            )
    finally:
        engine.dispose()


def _lines_sorted(kind: str, sql: str) -> str:
    if kind != "table":
        return sql
    head, rest = sql.replace('"', "").split("(", 1)  # a renamed table is written with its name in quotes
    return (
        head + "(\n\t" + ", \n\t".join(sorted(part.strip() for part in rest.rsplit(")", 1)[0].split(", \n\t"))) + "\n)"
    )


def _made_by_create_all(path: Path) -> None:
    engine = _engine(path)
    try:
        Base.metadata.create_all(engine)
    finally:
        engine.dispose()


def _version_table(path: Path) -> tuple[str | None, list[str]]:
    engine = _engine(path)
    try:
        with engine.connect() as connection:
            sql = connection.execute(
                text("SELECT sql FROM sqlite_master WHERE name = :version"), {"version": migrations.VERSION_TABLE}
            ).scalar()
            versions = (
                []
                if sql is None
                else connection.execute(text(f"SELECT version_num FROM {migrations.VERSION_TABLE}")).scalars().all()
            )
            return sql, versions
    finally:
        engine.dispose()


def test_an_empty_database_brought_up_by_the_scripts_is_what_create_all_makes(tmp_path):
    by_scripts, by_models = tmp_path / "scripts.db", tmp_path / "models.db"
    assert upgrade(by_scripts) == ["0001_baseline", "0002_align_patched"]
    _made_by_create_all(by_models)
    assert _ddl(by_scripts) == _ddl(by_models)
    assert picture(_engine(by_scripts)) == picture(_engine(by_models))
    assert differences(_engine(by_scripts)) == []
    assert current_revision(_engine(by_scripts)) == head_revision()


def test_bringing_an_up_to_date_database_up_again_runs_nothing(tmp_path):
    path = tmp_path / "db.db"
    upgrade(path)
    before = rows(path), _ddl(path)
    assert upgrade(path) == []
    assert (rows(path), _ddl(path)) == before


def test_the_version_row_a_start_writes_is_the_one_alembic_writes(tmp_path):
    theirs, ours = tmp_path / "theirs.db", tmp_path / "ours.db"
    upgrade(theirs)
    Database(ours).ensure_schema()
    assert _version_table(ours) == _version_table(theirs)
    head, versions = _version_table(theirs)
    assert versions == [head_revision()]


def test_taking_a_database_back_to_the_start_drops_every_table_and_the_scripts_build_it_again(tmp_path):
    path = tmp_path / "db.db"
    upgrade(path)
    assert set(downgrade(path)) == {"0001_baseline", "0002_align_patched"}
    assert not migrations.app_tables(_engine(path))
    assert current_revision(_engine(path)) is None
    assert upgrade(path) == ["0001_baseline", "0002_align_patched"]
    assert differences(_engine(path)) == []


def test_an_old_database_gets_the_indexes_and_foreign_keys_it_never_had_and_keeps_its_rows(tmp_path):
    path = tmp_path / "old.db"
    build_old_database(path)
    missing = differences(_engine(path))
    assert any("ix_items_publisher" in line for line in missing), missing
    assert any("kb_docs" in line and "外键" in line for line in missing), missing
    kept = rows(path)
    assert len(kept["items"]) == ROWS
    # taken as holding the baseline already, so the alignment is the only revision that runs
    assert upgrade(path) == ["0002_align_patched"]
    assert differences(_engine(path)) == []
    assert rows(path) == kept
    assert current_revision(_engine(path)) == head_revision()
    assert _ddl(path) == _ddl(_a_database_made_by_create_all(tmp_path))


def _a_database_made_by_create_all(folder: Path) -> Path:
    path = folder / "models.db"
    _made_by_create_all(path)
    return path


def test_the_alignment_can_be_taken_back(tmp_path):
    path = tmp_path / "old.db"
    build_old_database(path)
    before = picture(_engine(path)), rows(path)
    upgrade(path)
    assert downgrade(path, to=baseline_revision()) == ["0002_align_patched"]
    assert (picture(_engine(path)), rows(path)) == before


def test_a_move_that_leaves_a_foreign_key_pointing_at_nothing_is_rolled_back_whole(tmp_path):
    path = tmp_path / "old.db"
    build_old_database(path)
    with sqlite3.connect(path) as db:  # the old table has no foreign key to stop this, which is the point
        db.execute("UPDATE kb_cases SET doc_id = 'no-such-document' WHERE rowid = (SELECT min(rowid) FROM kb_cases)")
    before = picture(_engine(path)), rows(path)
    with pytest.raises(MigrationFailed, match="外键"):
        upgrade(path)
    assert (picture(_engine(path)), rows(path)) == before
    assert current_revision(_engine(path)) is None  # the stamp of the baseline went with it

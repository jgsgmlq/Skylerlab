"""A database as the real one was on 2027-01-01, before Alembic: made by ``create_all`` and then patched
column by column.

The patch could only add a column, so seven tables came out uneven (the late columns at the end, each with a
DEFAULT), and four indexes and two foreign keys that the models declared never made it in. ``old_layout/`` holds
those seven tables' CREATE statements as the real database's ``sqlite_master`` gave them that day.

``build`` makes such a database at a path, with a few rows in every uneven table, so a move can be checked
against what it must keep.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

from sqlalchemy import create_engine, text

import app.models  # noqa: F401  every table in the metadata
from app.base import migrations
from app.base.db import Base

LAYOUT = Path(__file__).parent / "old_layout"
UNEVEN = ("items", "item_contents", "runs", "trails", "kb_nodes", "kb_points", "kb_cases")
NEVER_CREATED = ("ix_items_publisher", "ix_kb_cases_branch_id", "ix_kb_nodes_key", "ix_kb_points_stale_by")
ROWS = 3


def old_layout(table: str) -> str:
    return (LAYOUT / f"{table}.sql").read_text(encoding="utf-8").strip()


def build(path: Path) -> None:
    """Make a database with the old layout and no version at ``path``."""
    path.parent.mkdir(parents=True, exist_ok=True)
    engine = create_engine(f"sqlite:///{path}")
    try:
        Base.metadata.create_all(engine)  # as the app's first start made it
    finally:
        engine.dispose()
    db = sqlite3.connect(path)  # foreign keys off, which is how the patch itself worked
    try:
        for table in UNEVEN:
            _fill(db, table)
        for table in UNEVEN:
            _put_back(db, table, old_layout(table))
        for index in NEVER_CREATED:  # the patch had no way to make an index
            db.execute(f"DROP INDEX {index}")
        db.commit()
    finally:
        db.close()


def _put_back(db: sqlite3.Connection, table: str, layout: str) -> None:
    """Rebuild ``table`` from the CREATE statement the old database had, keeping its rows and its other indexes."""
    indexes = [
        sql
        for (sql,) in db.execute("SELECT sql FROM sqlite_master WHERE type = 'index' AND tbl_name = ?", (table,))
        if sql
    ]
    head, rest = layout.split("(", 1)
    assert head.strip() == f"CREATE TABLE {table}", head
    columns = ", ".join(f'"{row[1]}"' for row in db.execute(f"PRAGMA table_info({table})"))
    kept = f"{table}__old"
    db.execute(f"CREATE TABLE {kept} ({rest}")
    db.execute(f"INSERT INTO {kept} (rowid, {columns}) SELECT rowid, {columns} FROM {table}")
    db.execute(f"DROP TABLE {table}")
    db.execute(f"ALTER TABLE {kept} RENAME TO {table}")
    for sql in indexes:
        db.execute(sql)


def _fill(db: sqlite3.Connection, table: str) -> None:
    """Put ROWS rows into a table that is still empty. A column gets something of its type; a column that must
    name a row in another table gets a row of that table, made first when there is none yet."""
    if db.execute(f"SELECT count(*) FROM {table}").fetchone()[0]:
        return
    distinct = set()
    for index in db.execute(f"PRAGMA index_list({table})"):
        columns = [row[2] for row in db.execute(f"PRAGMA index_info({index[1]})")]
        if index[2] and len(columns) == 1:
            distinct.add(columns[0])
    parents = {row[3]: (row[2], row[4]) for row in db.execute(f"PRAGMA foreign_key_list({table})")}
    info = db.execute(f"PRAGMA table_info({table})").fetchall()
    for n in range(ROWS):
        names, values = [], []
        for _cid, name, kind, not_null, default, primary in info:
            if not not_null or default is not None:
                continue
            names.append(name)
            if name in parents:
                parent_table, parent_column = parents[name]
                if not db.execute(f"SELECT count(*) FROM {parent_table}").fetchone()[0]:
                    _fill(db, parent_table)
                nth = n if primary or name in distinct else 0  # such a column names a different row each time
                value = db.execute(
                    f'SELECT "{parent_column}" FROM {parent_table} ORDER BY rowid LIMIT 1 OFFSET ?', (nth,)
                ).fetchone()[0]
            else:
                value = _value(kind, table, n, primary or name in distinct)
            values.append(value)
        db.execute(f"INSERT INTO {table} ({', '.join(names)}) VALUES ({', '.join('?' * len(names))})", values)


def _value(kind: str, table: str, n: int, distinct: bool) -> object:
    if distinct:
        return f"{table[:14]}-{n}".ljust(10, "0")
    upper = kind.upper()
    if upper.startswith(("VARCHAR", "TEXT", "CHAR")):
        return "x" * 4
    if upper.startswith("BOOL"):
        return 0
    if upper.startswith(("INT", "FLOAT", "NUM", "REAL")):
        return 1
    if upper.startswith("DATE"):
        return "2027-01-01 00:00:00"
    if upper.startswith("JSON"):
        return "{}"
    return "x"


def rows(path: Path) -> dict[str, list[dict]]:
    """Every row of every table, read by column name, oldest rowid first. The alignment moves columns, so the
    order of a row's values is allowed to change and its content is not."""
    engine = create_engine(f"sqlite:///{path}")
    try:
        with engine.connect() as connection:
            return {
                name: [
                    dict(row)
                    for row in connection.execute(text(f'SELECT rowid, * FROM "{name}" ORDER BY rowid')).mappings()
                ]
                for name in migrations.app_tables(connection)
            }
    finally:
        engine.dispose()

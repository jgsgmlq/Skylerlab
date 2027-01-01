"""Alembic wired to this app: where the scripts are, how a database's version is read and moved, and what a
database at the head revision looks like.

The scripts under ``backend/migrations`` are ordinary Alembic revisions. This module is how the app uses them.
A start only reads the version and refuses a database that is behind (ADR 0017); ``python -m app.migrate``
moves it, in one transaction and on a copy first.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from functools import cache
from pathlib import Path
from typing import Any

from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory
from alembic.script.revision import RangeNotAncestorError
from sqlalchemy import create_engine, event, inspect, text
from sqlalchemy.engine import Connection, Engine
from sqlalchemy.pool import StaticPool

import app.models  # noqa: F401  the metadata is complete only once every model module is imported
from app.base.db import Base

SCRIPTS = Path(__file__).resolve().parents[2] / "migrations"  # backend/migrations
VERSION_TABLE = "alembic_version"
# The table Alembic makes for its version row, written out so a start can mark a new database without loading Alembic.
VERSION_DDL = (
    f"CREATE TABLE IF NOT EXISTS {VERSION_TABLE} (\n"
    "\tversion_num VARCHAR(32) NOT NULL, \n"
    "\tCONSTRAINT alembic_version_pkc PRIMARY KEY (version_num)\n"
    ")"
)


class MigrationFailed(RuntimeError):
    """The move was rolled back: something in what it made is wrong. ``problems`` says what."""

    def __init__(self, problems: list[str]):
        super().__init__("迁移已回滚：" + "；".join(problems))
        self.problems = problems


def _config() -> Config:
    config = Config()  # no ini file: alembic.ini is for the command line only
    config.set_main_option("script_location", str(SCRIPTS))
    return config


@cache
def head_revision() -> str:
    heads = ScriptDirectory.from_config(_config()).get_heads()
    if len(heads) != 1:
        raise RuntimeError(f"迁移脚本有两个头：{heads}；一次只能有一个最新版本")
    return heads[0]


@cache
def baseline_revision() -> str:
    """The first revision: what a database from before Alembic already holds."""
    bases = ScriptDirectory.from_config(_config()).get_bases()
    if len(bases) != 1:
        raise RuntimeError(f"迁移脚本有两个起点：{bases}")
    return bases[0]


def to_move(frm: str | None, to: str) -> list[str]:
    """The revisions a move from ``frm`` to ``to`` runs, in the order the move runs them."""
    scripts = ScriptDirectory.from_config(_config())
    if frm is None:  # a database with no version: everything from the start, whatever there is to take back
        if to == "base":
            return []
        return [script.revision for script in reversed(list(scripts.iterate_revisions(to, "base")))]
    if frm == to:
        return []
    try:
        return [script.revision for script in reversed(list(scripts.iterate_revisions(to, frm)))]  # up: oldest first
    except RangeNotAncestorError:
        return [script.revision for script in scripts.iterate_revisions(frm, to)]  # down: newest first


def migration_engine(path: Path | str) -> Engine:
    """An engine for moving tables: foreign keys are not checked, and a transaction takes the DDL in.

    A table that others point at can be dropped and rebuilt only with the check off. pysqlite on its own
    commits every CREATE and DROP outside the transaction, so a move that failed halfway would stay halfway;
    here the BEGIN is issued by hand and a failure rolls the whole move back.
    """
    engine = create_engine(f"sqlite:///{path}", connect_args={"check_same_thread": False, "timeout": 30})

    @event.listens_for(engine, "connect")
    def _plain_sqlite(dbapi_connection, _record) -> None:
        dbapi_connection.isolation_level = None
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=OFF")
        cursor.execute("PRAGMA busy_timeout=15000")
        cursor.close()

    @event.listens_for(engine, "begin")
    def _begin(connection) -> None:
        connection.exec_driver_sql("BEGIN")

    return engine


def _run(move: Callable[..., Any], connection: Connection, target: str) -> None:
    config = _config()
    config.attributes["connection"] = connection  # env.py uses this connection and leaves the transaction to us
    move(config, target)


def current_revision(bind: Engine | Connection) -> str | None:
    """The revision in ``alembic_version``; ``None`` when there is no table or no row."""
    with _open(bind) as connection:
        if not inspect(connection).has_table(VERSION_TABLE):
            return None
        return connection.execute(text(f"SELECT version_num FROM {VERSION_TABLE}")).scalar()


@contextmanager
def _open(bind: Engine | Connection) -> Iterator[Connection]:
    if isinstance(bind, Connection):
        yield bind
    else:
        with bind.connect() as connection:
            yield connection


def app_tables(bind: Engine | Connection) -> list[str]:
    """The tables that are not Alembic's, by name."""
    with _open(bind) as connection:
        rows = connection.execute(text("SELECT name FROM sqlite_master WHERE type = 'table' ORDER BY name"))
        return [name for (name,) in rows if name != VERSION_TABLE and not name.startswith("sqlite_")]


def mark_as_head(engine: Engine) -> None:
    """Record that a database ``create_all`` has just made is at the head revision. It is, by definition:
    ``create_all`` and the scripts are kept equal by ``tests/test_migrations.py``."""
    with engine.begin() as connection:
        connection.execute(text(VERSION_DDL))
        connection.execute(text(f"DELETE FROM {VERSION_TABLE}"))
        connection.execute(
            text(f"INSERT INTO {VERSION_TABLE} (version_num) VALUES (:revision)"), {"revision": head_revision()}
        )


def picture(bind: Engine | Connection) -> dict[str, Any]:
    """What a database holds, structurally: its columns in order with type, nullability and default, the
    primary key, the foreign keys, the indexes and the other constraints. Two databases described the same
    answer the same SQL the same way."""
    with _open(bind) as connection:
        inspector = inspect(connection)
        out: dict[str, Any] = {}
        for name in inspector.get_table_names():
            if name == VERSION_TABLE or name.startswith("sqlite_"):
                continue
            columns = [
                (
                    column["name"],
                    str(column["type"]),
                    column["nullable"],
                    column.get("default"),
                    column.get("autoincrement"),
                )
                for column in inspector.get_columns(name)
            ]
            foreign = sorted(
                (
                    key["referred_table"],
                    key["referred_columns"][0] if key["referred_columns"] else None,
                    tuple(key["constrained_columns"]),
                    key.get("options", {}).get("ondelete"),
                )
                for key in inspector.get_foreign_keys(name)
            )
            indexes: set[str] = {
                repr(("index", index["name"], tuple(index["column_names"]), bool(index["unique"])))
                for index in inspector.get_indexes(name)
            }
            indexes.update(
                repr(("unique", unique["name"], tuple(unique["column_names"]), True))
                for unique in inspector.get_unique_constraints(name)
            )
            indexes.update(
                repr(("check", check["name"], check["sqltext"], None))
                for check in inspector.get_check_constraints(name)
            )
            out[name] = {
                "columns": columns,
                "primary_key": tuple(inspector.get_pk_constraint(name)["constrained_columns"]),
                "foreign_keys": foreign,
                "indexes": sorted(indexes),
            }
        return out


@cache
def model_picture() -> dict[str, Any]:
    """What ``create_all`` makes of the models today, on a database in memory."""
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    try:
        Base.metadata.create_all(engine)
        return picture(engine)
    finally:
        engine.dispose()


def differences(bind: Engine | Connection) -> list[str]:
    """How a database differs from the models, one line per difference. Empty means it is exactly what the
    code expects."""
    have = picture(bind)
    want = model_picture()
    found: list[str] = []
    for name in sorted(want.keys() - have.keys()):
        found.append(f"{name}：库里没有这张表")
    for name in sorted(have.keys() - want.keys()):
        found.append(f"{name}：模型里没有这张表")
    for name in sorted(want.keys() & have.keys()):
        here, there = have[name], want[name]
        if here == there:
            continue
        have_columns = {column[0]: column[1:] for column in here["columns"]}
        want_columns = {column[0]: column[1:] for column in there["columns"]}
        for column in sorted(want_columns.keys() - have_columns.keys()):
            found.append(f"{name}.{column}：库里没有这一列")
        for column in sorted(have_columns.keys() - want_columns.keys()):
            found.append(f"{name}.{column}：模型里没有这一列")
        for column in sorted(have_columns.keys() & want_columns.keys()):
            if have_columns[column] != want_columns[column]:
                found.append(f"{name}.{column}：库里是 {have_columns[column]}，模型是 {want_columns[column]}")
        have_order = [column[0] for column in here["columns"]]
        want_order = [column[0] for column in there["columns"]]
        if have_order != want_order and len(have_order) == len(want_order):
            found.append(f"{name}：列的顺序和模型不同，库里是 {have_order}")
        for key, label in (("primary_key", "主键"), ("foreign_keys", "外键"), ("indexes", "索引和约束")):
            if here[key] != there[key]:
                missing = sorted(set(map(repr, there[key])) - set(map(repr, here[key])))
                extra = sorted(set(map(repr, here[key])) - set(map(repr, there[key])))
                found.append(f"{name}：{label}不同，库里缺 {missing or '无'}，库里多 {extra or '无'}")
    return found


def row_counts(bind: Engine | Connection, tables: list[str] | None = None) -> dict[str, int]:
    with _open(bind) as connection:
        names = app_tables(connection) if tables is None else tables
        counts = {name: connection.execute(text(f'SELECT count(*) FROM "{name}"')).scalar() for name in names}
        return {name: int(count or 0) for name, count in counts.items()}


def dangling(bind: Engine | Connection) -> set[tuple[Any, ...]]:
    """Rows that point at a row that is not there. Old ones are the data's own problem; a move may not add any."""
    with _open(bind) as connection:
        return set(connection.execute(text("PRAGMA foreign_key_check")).all())


def _move(move: Callable[..., Any], path: Path | str, to: str, allow_row_loss: bool) -> list[str]:
    """One transaction: adopt an old database, run the revisions between here and ``to``, check what they made,
    and roll back on anything wrong (the DDL included, see ``migration_engine``)."""
    engine = migration_engine(path)
    try:
        with engine.begin() as connection:
            found = current_revision(connection)
            if found is None and app_tables(connection) and move is command.upgrade:
                _run(command.stamp, connection, baseline_revision())
                found = baseline_revision()
            ran = to_move(found, to)
            if not ran:
                return []
            tables = app_tables(connection)
            counts = row_counts(connection, tables)
            dangling_before = dangling(connection)
            _run(move, connection, to)
            problems = []
            after = row_counts(connection)
            gone = [name for name in counts if name not in after]
            lost = {
                name: (counts[name], after[name]) for name in after if name in counts and after[name] < counts[name]
            }
            if (lost or (gone and move is command.upgrade)) and not allow_row_loss:
                problems.append(f"这些表的行变少了 {lost or ''} 或没了 {gone or ''}；一场只改表的迁移不该丢行")
            new_dangling = sorted(dangling(connection) - dangling_before)
            if new_dangling:
                problems.append(f"有外键指到了不存在的行上 {new_dangling[:3]}")
            if move is command.upgrade and to_move(current_revision(connection), head_revision()) == []:
                for line in differences(connection):
                    problems.append(line)
            if problems:
                raise MigrationFailed(problems)
    finally:
        engine.dispose()
    if ran:
        _compact(path)
    return ran


def _compact(path: Path | str) -> None:
    """VACUUM once the transaction is over (it cannot run inside one): a rebuilt table leaves its old pages
    empty in the file."""
    engine = create_engine(f"sqlite:///{path}")
    try:
        raw = engine.raw_connection()
        try:
            raw.execute("VACUUM")
        finally:
            raw.close()
    finally:
        engine.dispose()


def upgrade(path: Path | str, to: str = "head", *, allow_row_loss: bool = False) -> list[str]:
    """Bring the database at ``path`` to ``to`` and name the revisions that ran.

    A database from before Alembic, with tables and no version, is taken to hold the baseline: it is stamped
    there first. At the head revision the database must look exactly as the models say, no table may hold
    fewer rows than before and no foreign key may point at a row that is not there; otherwise the move is rolled
    back (``MigrationFailed``). ``allow_row_loss`` is for a revision that deletes rows on purpose.
    """
    return _move(command.upgrade, path, to, allow_row_loss)


def downgrade(path: Path | str, to: str = "base", *, allow_row_loss: bool = False) -> list[str]:
    """Take the database at ``path`` back to ``to``; usually to restore an old backup is the better way."""
    return _move(command.downgrade, path, to, allow_row_loss)

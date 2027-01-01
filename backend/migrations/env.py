"""Alembic's environment for this app: the models are the target and the database is the one the settings name.

From the command line (``cd backend && .venv/bin/alembic …``, configured by ``alembic.ini``) it connects by
itself, to wherever ``DATA_DIR`` points. The server never comes here that way: ``app.base.migrations`` hands over a
connection through ``config.attributes`` and owns its transaction.
"""

from alembic import context

import app.models  # noqa: F401  brings the 课题 tables in, so autogenerate compares all of them
from app.base.config import load_settings
from app.base.db import Base

config = context.config
target_metadata = Base.metadata


def _ignore_empty_revision(_context, _revision, directives) -> None:
    """``--autogenerate`` against a database that already agrees with the models writes no empty file."""
    if directives and directives[0].upgrade_ops.is_empty():
        directives[:] = []


def _configure(connection) -> None:
    context.configure(
        connection=connection,
        target_metadata=target_metadata,
        render_as_batch=True,  # SQLite has no ALTER; a later change rebuilds the table
        process_revision_directives=_ignore_empty_revision,
    )


def _by_hand() -> None:
    """The command line: one transaction on the engine from ``app.base.migrations``, which makes the DDL safe."""
    from app.base.migrations import migration_engine

    if context.is_offline_mode():
        raise SystemExit("不支持 --sql：迁移在一个事务里跑，还要先关掉外键检查，脚本里写不下")
    engine = migration_engine(load_settings().db_path)
    try:
        with engine.begin() as connection:
            _configure(connection)
            with context.begin_transaction():
                context.run_migrations()
    finally:
        engine.dispose()


_connection = config.attributes.get("connection")
if _connection is not None:
    _configure(_connection)
    with context.begin_transaction():  # already inside the caller's transaction, so this one only runs
        context.run_migrations()
else:
    _by_hand()

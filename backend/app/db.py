"""Database engine and session factory (SQLite, WAL mode)."""

from __future__ import annotations

import logging
from pathlib import Path

from sqlalchemy import create_engine, event, inspect, text
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

logger = logging.getLogger(__name__)


class Base(DeclarativeBase):
    pass


class Database:
    """Owns the engine. A personal workspace needs one SQLite file; the ``Database`` object
    keeps that explicit instead of hiding a global engine behind module imports."""

    def __init__(self, path: Path):
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        self.path = path
        self.engine = create_engine(
            f"sqlite:///{path}",
            connect_args={"check_same_thread": False, "timeout": 30},
        )

        @event.listens_for(self.engine, "connect")
        def _configure(dbapi_connection, _record) -> None:
            cursor = dbapi_connection.cursor()
            cursor.execute("PRAGMA journal_mode=WAL")
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.execute("PRAGMA busy_timeout=15000")
            cursor.execute("PRAGMA synchronous=NORMAL")
            cursor.close()

        self.SessionLocal = sessionmaker(bind=self.engine, expire_on_commit=False)

    def create_all(self) -> None:
        Base.metadata.create_all(self.engine)
        self._add_missing_columns()

    def _add_missing_columns(self) -> None:
        """SQLite can add a column to an existing table. A column introduced after the database was
        created turns up here with its default, so an older ``data/`` directory keeps working."""
        inspector = inspect(self.engine)
        with self.engine.begin() as connection:
            for table in Base.metadata.sorted_tables:
                existing = {column["name"] for column in inspector.get_columns(table.name)}
                for column in table.columns:
                    if column.name in existing:
                        continue
                    default = column.default.arg if column.default is not None else None
                    if not isinstance(default, (str, int, float, bool)):
                        default = None  # a callable, or something SQLite cannot take as a literal
                    if not column.nullable and default is None:
                        logger.warning("%s.%s needs a backfill; add it by hand", table.name, column.name)
                        continue
                    clause = (
                        f"ALTER TABLE {table.name} ADD COLUMN {column.name} {column.type.compile(self.engine.dialect)}"
                    )
                    clause += " NOT NULL" if not column.nullable else ""
                    clause += f" DEFAULT {default!r}" if default is not None else ""
                    logger.info("schema: %s", clause)
                    connection.execute(text(clause))

    def session(self) -> Session:
        return self.SessionLocal()

    def dispose(self) -> None:
        self.engine.dispose()

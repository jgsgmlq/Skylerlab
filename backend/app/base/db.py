"""Database engine and session factory (SQLite, WAL mode). The tables come from ``Base.metadata``; how a
database gets them and what a start demands of them is ``ensure_schema`` and ADR 0017."""

from __future__ import annotations

from pathlib import Path

from sqlalchemy import create_engine, event, inspect
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker


class Base(DeclarativeBase):
    pass


HOW_TO_MIGRATE = (
    "在 backend 下先停掉 8000，运行 python -m app.migrate upgrade（在副本上预演），无误后加 --apply 运行，然后重新启动"
)


class SchemaBehind(RuntimeError):
    """The database is not at the head revision. A start that finds this must not go on."""

    def __init__(self, found: str | None, head: str):
        super().__init__(f"数据库的表结构是 {found or '没有版本记号'}，代码要的是 {head}。{HOW_TO_MIGRATE}")
        self.found = found
        self.head = head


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

    def ensure_schema(self) -> None:
        """An empty database gets every table now and counts as being at the head revision. Any other must
        already be at head: tables move only by command, on a copy first (ADR 0017), never as a start's effect.
        ``SchemaBehind`` says which revision the database is at and how to move it."""
        from app.base import migrations  # Alembic is loaded only where it is needed

        if inspect(self.engine).get_table_names():
            found, head = migrations.current_revision(self.engine), migrations.head_revision()
            if found != head:
                raise SchemaBehind(found, head)
            return
        Base.metadata.create_all(self.engine)
        migrations.mark_as_head(self.engine)

    def session(self) -> Session:
        return self.SessionLocal()

    def dispose(self) -> None:
        self.engine.dispose()

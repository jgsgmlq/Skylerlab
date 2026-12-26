from __future__ import annotations

from pathlib import Path

from sqlalchemy import text

from app.db import Database

# item_contents as the first release created it, before a format column existed
OLD_SCHEMA = """CREATE TABLE item_contents (
    item_id VARCHAR(26) PRIMARY KEY, text TEXT, char_count INTEGER, status VARCHAR(16),
    method VARCHAR(32), error TEXT, fetched_at DATETIME NOT NULL)"""


def test_a_column_added_after_the_database_was_created_is_added_on_startup(tmp_path: Path):
    database = Database(tmp_path / "old.db")
    with database.engine.begin() as connection:
        connection.execute(text(OLD_SCHEMA))
        connection.execute(
            text("INSERT INTO item_contents (item_id, text, fetched_at) VALUES ('a', 'plain', '2026-12-15')")
        )
    database.create_all()
    database.create_all()  # the second start finds the column and leaves it alone
    try:
        with database.engine.connect() as connection:
            columns = [row[1] for row in connection.execute(text("PRAGMA table_info(item_contents)"))]
            rows = connection.execute(text("SELECT item_id, format FROM item_contents")).all()
    finally:
        database.dispose()
    assert "format" in columns
    assert rows == [("a", "text")]  # what an older version stored was plain text

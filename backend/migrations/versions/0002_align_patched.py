"""The seven tables the old patch left uneven, rebuilt as the models have them.

Before Alembic, ``db.py`` added a late column with ``ALTER TABLE ADD COLUMN``. That put the column at the end of
the table, gave it a DEFAULT, and could do nothing about an index or a foreign key. In a database that lived
through it, seven tables differ from the models: the columns out of order, the late ones with a DEFAULT, and four
indexes and two foreign keys missing (``kb_cases.doc_id`` and ``kb_cases.branch_id``).

SQLite has no other way to move a column or add a foreign key: each table is made again beside the old one, the
rows go over by name under their rowids, and the names swap. Both layouts are written out here as lists of
lines, so the file stays what it is whatever the models become later: ``NEW`` is the baseline's table,
``OLD`` is the real database's own of 2027-01-01.

``PRAGMA user_version`` is 1 in a database this revision rebuilt, and 0 in every other database. Nothing else
reads that number; it lets the way back know whether there is anything to take back.

Revision ID: 0002_align_patched
Revises: 0001_baseline
"""

from collections.abc import Sequence

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0002_align_patched"
down_revision: str | Sequence[str] | None = "0001_baseline"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# A database that has this index was made by ``create_all`` and never patched: its tables are as the models
# have them already.
MARK_OF_THE_PATCH = "ix_items_publisher"

NEW = {
    "items": [
        "id VARCHAR(26) NOT NULL",
        "url TEXT NOT NULL",
        "url_key VARCHAR(1024) NOT NULL",
        "title TEXT NOT NULL",
        "title_key VARCHAR(512) NOT NULL",
        "source_name VARCHAR(255) NOT NULL",
        "publisher VARCHAR(32) NOT NULL",
        "source_type VARCHAR(32) NOT NULL",
        "kind VARCHAR(32) NOT NULL",
        "author TEXT",
        "lang VARCHAR(8)",
        "published_at DATETIME",
        "event_at DATETIME",
        "fetched_at DATETIME NOT NULL",
        "snippet TEXT NOT NULL",
        "provider VARCHAR(64) NOT NULL",
        "extra JSON NOT NULL",
        "mention_count INTEGER NOT NULL",
        "is_demo BOOLEAN NOT NULL",
        "status VARCHAR(16) NOT NULL",
        "starred BOOLEAN NOT NULL",
        "rating INTEGER",
        "user_note TEXT NOT NULL",
        "opened_at DATETIME",
        "analysis_status VARCHAR(16) NOT NULL",
        "analyzer VARCHAR(128) NOT NULL",
        "analyzed_at DATETIME",
        "content_status VARCHAR(16) NOT NULL",
        "tech_level INTEGER",
        "pop_level INTEGER",
        "relevance_level INTEGER",
        "attention_score FLOAT NOT NULL",
        "first_run_id VARCHAR(26)",
        "first_query TEXT NOT NULL",
        "focus VARCHAR(16) NOT NULL",
        "first_hand BOOLEAN NOT NULL",
        "judged_at DATETIME",
        "created_at DATETIME NOT NULL",
        "updated_at DATETIME NOT NULL",
        "PRIMARY KEY (id)",
        "UNIQUE (url_key)",
    ],
    "item_contents": [
        "item_id VARCHAR(26) NOT NULL",
        "text TEXT NOT NULL",
        "char_count INTEGER NOT NULL",
        "status VARCHAR(16) NOT NULL",
        "method VARCHAR(32) NOT NULL",
        "format VARCHAR(16) NOT NULL",
        "error TEXT NOT NULL",
        "fetched_at DATETIME NOT NULL",
        "PRIMARY KEY (item_id)",
        "FOREIGN KEY(item_id) REFERENCES items (id) ON DELETE CASCADE",
    ],
    "runs": [
        "id VARCHAR(26) NOT NULL",
        "type VARCHAR(16) NOT NULL",
        "scope VARCHAR(16) NOT NULL",
        "question TEXT NOT NULL",
        "preset_id VARCHAR(26)",
        "question_id VARCHAR(26)",
        "topic_id VARCHAR(26)",
        "status VARCHAR(16) NOT NULL",
        "depth VARCHAR(16) NOT NULL",
        "time_range VARCHAR(16) NOT NULL",
        "params JSON NOT NULL",
        "stats JSON NOT NULL",
        "result JSON NOT NULL",
        "report_md TEXT NOT NULL",
        "report_path TEXT NOT NULL",
        "error TEXT NOT NULL",
        "started_at DATETIME",
        "finished_at DATETIME",
        "prompt_tokens INTEGER NOT NULL",
        "completion_tokens INTEGER NOT NULL",
        "total_tokens INTEGER NOT NULL",
        "created_at DATETIME NOT NULL",
        "updated_at DATETIME NOT NULL",
        "PRIMARY KEY (id)",
        "FOREIGN KEY(question_id) REFERENCES agent_questions (id) ON DELETE SET NULL",
    ],
    "trails": [
        "id VARCHAR(26) NOT NULL",
        "name VARCHAR(200) NOT NULL",
        "saved BOOLEAN NOT NULL",
        "page VARCHAR(8) NOT NULL",
        "created_at DATETIME NOT NULL",
        "updated_at DATETIME NOT NULL",
        "PRIMARY KEY (id)",
    ],
    "kb_nodes": [
        "id VARCHAR(26) NOT NULL",
        "parent_id VARCHAR(26)",
        "focus VARCHAR(16) NOT NULL",
        "kind VARCHAR(16) NOT NULL",
        "card_kind VARCHAR(16) NOT NULL",
        "\"key\" VARCHAR(48) NOT NULL",
        "definition TEXT NOT NULL",
        "name VARCHAR(128) NOT NULL",
        "name_en VARCHAR(128) NOT NULL",
        "aliases JSON NOT NULL",
        "status VARCHAR(16) NOT NULL",
        "retired_by VARCHAR(16) NOT NULL",
        "origin VARCHAR(16) NOT NULL",
        "lead TEXT NOT NULL",
        "lead_signature TEXT NOT NULL",
        "check_signature TEXT NOT NULL",
        "starred BOOLEAN NOT NULL",
        "opened_at DATETIME",
        "sort_order INTEGER NOT NULL",
        "placed_by VARCHAR(16) NOT NULL",
        "created_at DATETIME NOT NULL",
        "updated_at DATETIME NOT NULL",
        "PRIMARY KEY (id)",
        "FOREIGN KEY(parent_id) REFERENCES kb_nodes (id) ON DELETE SET NULL",
    ],
    "kb_points": [
        "id VARCHAR(26) NOT NULL",
        "node_id VARCHAR(26)",
        "case_id VARCHAR(26)",
        "facet VARCHAR(24) NOT NULL",
        "text TEXT NOT NULL",
        "item_id VARCHAR(26)",
        "quote TEXT NOT NULL",
        "state VARCHAR(16) NOT NULL",
        "origin VARCHAR(16) NOT NULL",
        "starred BOOLEAN NOT NULL",
        "sort_order INTEGER NOT NULL",
        "created_at DATETIME NOT NULL",
        "stale_by VARCHAR(26)",
        "stale_quote TEXT NOT NULL",
        "stale_why TEXT NOT NULL",
        "stale_at DATETIME",
        "stale_kept BOOLEAN NOT NULL",
        "PRIMARY KEY (id)",
        "FOREIGN KEY(node_id) REFERENCES kb_nodes (id) ON DELETE CASCADE",
        "FOREIGN KEY(case_id) REFERENCES kb_cases (id) ON DELETE CASCADE",
        "FOREIGN KEY(item_id) REFERENCES items (id) ON DELETE CASCADE",
    ],
    "kb_cases": [
        "id VARCHAR(26) NOT NULL",
        "team VARCHAR(128) NOT NULL",
        "title VARCHAR(300) NOT NULL",
        "item_id VARCHAR(26)",
        "published_at DATETIME",
        "focus VARCHAR(16) NOT NULL",
        "branch_id VARCHAR(26)",
        "status VARCHAR(16) NOT NULL",
        "starred BOOLEAN NOT NULL",
        "reviewed_at DATETIME",
        "review TEXT NOT NULL",
        "created_at DATETIME NOT NULL",
        "doc_id VARCHAR(26)",
        "PRIMARY KEY (id)",
        "FOREIGN KEY(item_id) REFERENCES items (id) ON DELETE CASCADE",
        "FOREIGN KEY(branch_id) REFERENCES kb_nodes (id) ON DELETE SET NULL",
        "FOREIGN KEY(doc_id) REFERENCES kb_docs (id) ON DELETE CASCADE",
    ],
}

OLD = {
    "items": [
        "id VARCHAR(26) NOT NULL",
        "url TEXT NOT NULL",
        "url_key VARCHAR(1024) NOT NULL",
        "title TEXT NOT NULL",
        "title_key VARCHAR(512) NOT NULL",
        "source_name VARCHAR(255) NOT NULL",
        "source_type VARCHAR(32) NOT NULL",
        "kind VARCHAR(32) NOT NULL",
        "author TEXT",
        "lang VARCHAR(8)",
        "published_at DATETIME",
        "event_at DATETIME",
        "fetched_at DATETIME NOT NULL",
        "snippet TEXT NOT NULL",
        "provider VARCHAR(64) NOT NULL",
        "extra JSON NOT NULL",
        "mention_count INTEGER NOT NULL",
        "is_demo BOOLEAN NOT NULL",
        "status VARCHAR(16) NOT NULL",
        "starred BOOLEAN NOT NULL",
        "rating INTEGER",
        "user_note TEXT NOT NULL",
        "analysis_status VARCHAR(16) NOT NULL",
        "analyzer VARCHAR(128) NOT NULL",
        "analyzed_at DATETIME",
        "content_status VARCHAR(16) NOT NULL",
        "tech_level INTEGER",
        "pop_level INTEGER",
        "relevance_level INTEGER",
        "attention_score FLOAT NOT NULL",
        "first_run_id VARCHAR(26)",
        "first_query TEXT NOT NULL",
        "created_at DATETIME NOT NULL",
        "updated_at DATETIME NOT NULL",
        "opened_at DATETIME",
        "publisher VARCHAR(32) NOT NULL DEFAULT ''",
        "focus VARCHAR(16) NOT NULL DEFAULT ''",
        "first_hand BOOLEAN NOT NULL DEFAULT False",
        "judged_at DATETIME",
        "PRIMARY KEY (id)",
        "UNIQUE (url_key)",
    ],
    "item_contents": [
        "item_id VARCHAR(26) NOT NULL",
        "text TEXT NOT NULL",
        "char_count INTEGER NOT NULL",
        "status VARCHAR(16) NOT NULL",
        "method VARCHAR(32) NOT NULL",
        "error TEXT NOT NULL",
        "fetched_at DATETIME NOT NULL",
        "format VARCHAR(16) NOT NULL DEFAULT 'text'",
        "PRIMARY KEY (item_id)",
        "FOREIGN KEY(item_id) REFERENCES items (id) ON DELETE CASCADE",
    ],
    "runs": [
        "id VARCHAR(26) NOT NULL",
        "type VARCHAR(16) NOT NULL",
        "scope VARCHAR(16) NOT NULL",
        "question TEXT NOT NULL",
        "preset_id VARCHAR(26)",
        "question_id VARCHAR(26)",
        "status VARCHAR(16) NOT NULL",
        "depth VARCHAR(16) NOT NULL",
        "time_range VARCHAR(16) NOT NULL",
        "params JSON NOT NULL",
        "stats JSON NOT NULL",
        "result JSON NOT NULL",
        "report_md TEXT NOT NULL",
        "report_path TEXT NOT NULL",
        "error TEXT NOT NULL",
        "started_at DATETIME",
        "finished_at DATETIME",
        "created_at DATETIME NOT NULL",
        "updated_at DATETIME NOT NULL",
        "prompt_tokens INTEGER NOT NULL DEFAULT 0",
        "completion_tokens INTEGER NOT NULL DEFAULT 0",
        "total_tokens INTEGER NOT NULL DEFAULT 0",
        "topic_id VARCHAR(26)",
        "PRIMARY KEY (id)",
        "FOREIGN KEY(question_id) REFERENCES agent_questions (id) ON DELETE SET NULL",
    ],
    "trails": [
        "id VARCHAR(26) NOT NULL",
        "name VARCHAR(200) NOT NULL",
        "saved BOOLEAN NOT NULL",
        "created_at DATETIME NOT NULL",
        "updated_at DATETIME NOT NULL",
        "page VARCHAR(8) NOT NULL DEFAULT ''",
        "PRIMARY KEY (id)",
    ],
    "kb_nodes": [
        "id VARCHAR(26) NOT NULL",
        "parent_id VARCHAR(26)",
        "focus VARCHAR(16) NOT NULL",
        "kind VARCHAR(16) NOT NULL",
        "card_kind VARCHAR(16) NOT NULL",
        "name VARCHAR(128) NOT NULL",
        "name_en VARCHAR(128) NOT NULL",
        "aliases JSON NOT NULL",
        "status VARCHAR(16) NOT NULL",
        "origin VARCHAR(16) NOT NULL",
        "lead TEXT NOT NULL",
        "starred BOOLEAN NOT NULL",
        "opened_at DATETIME",
        "sort_order INTEGER NOT NULL",
        "created_at DATETIME NOT NULL",
        "updated_at DATETIME NOT NULL",
        "key VARCHAR(48) NOT NULL DEFAULT ''",
        "definition TEXT NOT NULL DEFAULT ''",
        "placed_by VARCHAR(16) NOT NULL DEFAULT ''",
        "retired_by VARCHAR(16) NOT NULL DEFAULT ''",
        "lead_signature TEXT NOT NULL DEFAULT ''",
        "check_signature TEXT NOT NULL DEFAULT ''",
        "PRIMARY KEY (id)",
        "FOREIGN KEY(parent_id) REFERENCES kb_nodes (id) ON DELETE SET NULL",
    ],
    "kb_points": [
        "id VARCHAR(26) NOT NULL",
        "node_id VARCHAR(26)",
        "case_id VARCHAR(26)",
        "facet VARCHAR(24) NOT NULL",
        "text TEXT NOT NULL",
        "item_id VARCHAR(26)",
        "quote TEXT NOT NULL",
        "state VARCHAR(16) NOT NULL",
        "starred BOOLEAN NOT NULL",
        "sort_order INTEGER NOT NULL",
        "created_at DATETIME NOT NULL",
        "stale_by VARCHAR(26)",
        "stale_quote TEXT NOT NULL DEFAULT ''",
        "stale_why TEXT NOT NULL DEFAULT ''",
        "stale_at DATETIME",
        "stale_kept BOOLEAN NOT NULL DEFAULT False",
        "origin VARCHAR(16) NOT NULL DEFAULT ''",
        "PRIMARY KEY (id)",
        "FOREIGN KEY(node_id) REFERENCES kb_nodes (id) ON DELETE CASCADE",
        "FOREIGN KEY(case_id) REFERENCES kb_cases (id) ON DELETE CASCADE",
        "FOREIGN KEY(item_id) REFERENCES items (id) ON DELETE CASCADE",
    ],
    "kb_cases": [
        "id VARCHAR(26) NOT NULL",
        "team VARCHAR(128) NOT NULL",
        "title VARCHAR(300) NOT NULL",
        "item_id VARCHAR(26)",
        "published_at DATETIME",
        "focus VARCHAR(16) NOT NULL",
        "status VARCHAR(16) NOT NULL",
        "starred BOOLEAN NOT NULL",
        "created_at DATETIME NOT NULL",
        "reviewed_at DATETIME",
        "review TEXT NOT NULL DEFAULT ''",
        "branch_id VARCHAR(26)",
        "doc_id VARCHAR(26)",
        "PRIMARY KEY (id)",
        "FOREIGN KEY(item_id) REFERENCES items (id) ON DELETE CASCADE",
    ],
}

NEW_INDEXES = {
    "items": [
        "CREATE INDEX ix_items_analysis_status ON items (analysis_status)",
        "CREATE INDEX ix_items_attention_score ON items (attention_score)",
        "CREATE INDEX ix_items_is_demo ON items (is_demo)",
        "CREATE INDEX ix_items_kind ON items (kind)",
        "CREATE INDEX ix_items_published_at ON items (published_at)",
        "CREATE INDEX ix_items_publisher ON items (publisher)",
        "CREATE INDEX ix_items_source_type ON items (source_type)",
        "CREATE INDEX ix_items_starred ON items (starred)",
        "CREATE INDEX ix_items_status ON items (status)",
        "CREATE INDEX ix_items_title_key ON items (title_key)",
    ],
    "item_contents": [],
    "runs": ["CREATE INDEX ix_runs_status ON runs (status)", "CREATE INDEX ix_runs_type ON runs (type)"],
    "trails": ["CREATE INDEX ix_trails_updated_at ON trails (updated_at)"],
    "kb_nodes": [
        "CREATE INDEX ix_kb_nodes_key ON kb_nodes (\"key\")",
        "CREATE INDEX ix_kb_nodes_parent_id ON kb_nodes (parent_id)",
        "CREATE INDEX ix_kb_nodes_status ON kb_nodes (status)",
    ],
    "kb_points": [
        "CREATE INDEX ix_kb_points_case_id ON kb_points (case_id)",
        "CREATE INDEX ix_kb_points_item_id ON kb_points (item_id)",
        "CREATE INDEX ix_kb_points_node_id ON kb_points (node_id)",
        "CREATE INDEX ix_kb_points_stale_by ON kb_points (stale_by)",
    ],
    "kb_cases": [
        "CREATE INDEX ix_kb_cases_branch_id ON kb_cases (branch_id)",
        "CREATE INDEX ix_kb_cases_status ON kb_cases (status)",
        "CREATE INDEX ix_kb_cases_team ON kb_cases (team)",
    ],
}

OLD_INDEXES = {
    "items": [
        "CREATE INDEX ix_items_analysis_status ON items (analysis_status)",
        "CREATE INDEX ix_items_attention_score ON items (attention_score)",
        "CREATE INDEX ix_items_is_demo ON items (is_demo)",
        "CREATE INDEX ix_items_kind ON items (kind)",
        "CREATE INDEX ix_items_published_at ON items (published_at)",
        "CREATE INDEX ix_items_source_type ON items (source_type)",
        "CREATE INDEX ix_items_starred ON items (starred)",
        "CREATE INDEX ix_items_status ON items (status)",
        "CREATE INDEX ix_items_title_key ON items (title_key)",
    ],
    "item_contents": [],
    "runs": ["CREATE INDEX ix_runs_status ON runs (status)", "CREATE INDEX ix_runs_type ON runs (type)"],
    "trails": ["CREATE INDEX ix_trails_updated_at ON trails (updated_at)"],
    "kb_nodes": [
        "CREATE INDEX ix_kb_nodes_parent_id ON kb_nodes (parent_id)",
        "CREATE INDEX ix_kb_nodes_status ON kb_nodes (status)",
    ],
    "kb_points": [
        "CREATE INDEX ix_kb_points_case_id ON kb_points (case_id)",
        "CREATE INDEX ix_kb_points_item_id ON kb_points (item_id)",
        "CREATE INDEX ix_kb_points_node_id ON kb_points (node_id)",
    ],
    "kb_cases": [
        "CREATE INDEX ix_kb_cases_status ON kb_cases (status)",
        "CREATE INDEX ix_kb_cases_team ON kb_cases (team)",
    ],
}


def _create(table: str, lines: list[str]) -> str:
    # laid out as SQLAlchemy writes a table, which is how these lines were read
    return f"CREATE TABLE {table} (\n\t" + ", \n\t".join(lines) + "\n)"


def _patched() -> bool:
    from sqlalchemy import inspect

    bind = op.get_bind()
    if "items" not in inspect(bind).get_table_names():
        return False
    return all(index["name"] != MARK_OF_THE_PATCH for index in inspect(bind).get_indexes("items"))


def _rebuild(table: str, lines: list[str], indexes: list[str]) -> None:
    """Put the rows of ``table`` into a table made from ``lines``, under the same rowids, then swap the names."""
    from sqlalchemy import inspect

    columns = [column["name"] for column in inspect(op.get_bind()).get_columns(table)]
    names = ", ".join(f'"{column}"' for column in columns)
    kept = f"{table}__kept"
    op.execute(_create(kept, lines))
    op.execute(f"INSERT INTO {kept} (rowid, {names}) SELECT rowid, {names} FROM {table}")
    op.execute(f"DROP TABLE {table}")
    op.execute(f"ALTER TABLE {kept} RENAME TO {table}")
    for statement in indexes:
        op.execute(statement)


def upgrade() -> None:
    if not _patched():
        return
    for table in NEW:
        _rebuild(table, NEW[table], NEW_INDEXES[table])
    op.execute("PRAGMA user_version = 1")


def downgrade() -> None:
    """Back to the patched layout: the same rows, the indexes and the foreign keys gone again."""
    from sqlalchemy import text

    rebuilt = op.get_bind().execute(text("PRAGMA user_version")).scalar()
    if rebuilt != 1:
        return
    for table in OLD:
        _rebuild(table, OLD[table], OLD_INDEXES[table])
    op.execute("PRAGMA user_version = 0")

"""Every table as the models have it on 2027-01-01, the baseline.

Generated from the models with ``alembic revision --autogenerate`` against an empty database. By hand afterwards
only the look: the indexes as plain ``create_index`` calls, ruff's layout.
A new database comes from the server start (``create_all`` plus the version row), and one made here comes out the
same: ``tests/test_migrations.py`` holds the two to each other.

Revision ID: 0001_baseline
Revises:
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0001_baseline"
down_revision: str | Sequence[str] | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "activity_log",
        sa.Column("id", sa.String(length=26), nullable=False),
        sa.Column("kind", sa.String(length=32), nullable=False),
        sa.Column("message", sa.Text(), nullable=False),
        sa.Column("data", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_activity_log_created_at"), "activity_log", ["created_at"], unique=False)
    op.create_index(op.f("ix_activity_log_kind"), "activity_log", ["kind"], unique=False)

    op.create_table(
        "conversations",
        sa.Column("id", sa.String(length=26), nullable=False),
        sa.Column("context_type", sa.String(length=16), nullable=True),
        sa.Column("context_id", sa.String(length=26), nullable=True),
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_conversations_context_type"), "conversations", ["context_type"], unique=False)

    op.create_table(
        "decks",
        sa.Column("id", sa.String(length=26), nullable=False),
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("template_name", sa.Text(), nullable=False),
        sa.Column("meta", sa.JSON(), nullable=False),
        sa.Column("keep_template_slides", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_table(
        "home_visits",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("started_at", sa.DateTime(), nullable=False),
        sa.Column("previous_at", sa.DateTime(), nullable=True),
        sa.Column("seen_at", sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_table(
        "items",
        sa.Column("id", sa.String(length=26), nullable=False),
        sa.Column("url", sa.Text(), nullable=False),
        sa.Column("url_key", sa.String(length=1024), nullable=False),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("title_key", sa.String(length=512), nullable=False),
        sa.Column("source_name", sa.String(length=255), nullable=False),
        sa.Column("publisher", sa.String(length=32), nullable=False),
        sa.Column("source_type", sa.String(length=32), nullable=False),
        sa.Column("kind", sa.String(length=32), nullable=False),
        sa.Column("author", sa.Text(), nullable=True),
        sa.Column("lang", sa.String(length=8), nullable=True),
        sa.Column("published_at", sa.DateTime(), nullable=True),
        sa.Column("event_at", sa.DateTime(), nullable=True),
        sa.Column("fetched_at", sa.DateTime(), nullable=False),
        sa.Column("snippet", sa.Text(), nullable=False),
        sa.Column("provider", sa.String(length=64), nullable=False),
        sa.Column("extra", sa.JSON(), nullable=False),
        sa.Column("mention_count", sa.Integer(), nullable=False),
        sa.Column("is_demo", sa.Boolean(), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("starred", sa.Boolean(), nullable=False),
        sa.Column("rating", sa.Integer(), nullable=True),
        sa.Column("user_note", sa.Text(), nullable=False),
        sa.Column("opened_at", sa.DateTime(), nullable=True),
        sa.Column("analysis_status", sa.String(length=16), nullable=False),
        sa.Column("analyzer", sa.String(length=128), nullable=False),
        sa.Column("analyzed_at", sa.DateTime(), nullable=True),
        sa.Column("content_status", sa.String(length=16), nullable=False),
        sa.Column("tech_level", sa.Integer(), nullable=True),
        sa.Column("pop_level", sa.Integer(), nullable=True),
        sa.Column("relevance_level", sa.Integer(), nullable=True),
        sa.Column("attention_score", sa.Float(), nullable=False),
        sa.Column("first_run_id", sa.String(length=26), nullable=True),
        sa.Column("first_query", sa.Text(), nullable=False),
        sa.Column("focus", sa.String(length=16), nullable=False),
        sa.Column("first_hand", sa.Boolean(), nullable=False),
        sa.Column("judged_at", sa.DateTime(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("url_key"),
    )
    op.create_index(op.f("ix_items_analysis_status"), "items", ["analysis_status"], unique=False)
    op.create_index(op.f("ix_items_attention_score"), "items", ["attention_score"], unique=False)
    op.create_index(op.f("ix_items_is_demo"), "items", ["is_demo"], unique=False)
    op.create_index(op.f("ix_items_kind"), "items", ["kind"], unique=False)
    op.create_index(op.f("ix_items_published_at"), "items", ["published_at"], unique=False)
    op.create_index(op.f("ix_items_publisher"), "items", ["publisher"], unique=False)
    op.create_index(op.f("ix_items_source_type"), "items", ["source_type"], unique=False)
    op.create_index(op.f("ix_items_starred"), "items", ["starred"], unique=False)
    op.create_index(op.f("ix_items_status"), "items", ["status"], unique=False)
    op.create_index(op.f("ix_items_title_key"), "items", ["title_key"], unique=False)

    op.create_table(
        "kb_docs",
        sa.Column("id", sa.String(length=26), nullable=False),
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("url", sa.String(length=500), nullable=False),
        sa.Column("edition", sa.String(length=60), nullable=False),
        sa.Column("dated_at", sa.DateTime(), nullable=True),
        sa.Column("chars", sa.Integer(), nullable=False),
        sa.Column("stats", sa.JSON(), nullable=False),
        sa.Column("imported_at", sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_table(
        "kb_nodes",
        sa.Column("id", sa.String(length=26), nullable=False),
        sa.Column("parent_id", sa.String(length=26), nullable=True),
        sa.Column("focus", sa.String(length=16), nullable=False),
        sa.Column("kind", sa.String(length=16), nullable=False),
        sa.Column("card_kind", sa.String(length=16), nullable=False),
        sa.Column("key", sa.String(length=48), nullable=False),
        sa.Column("definition", sa.Text(), nullable=False),
        sa.Column("name", sa.String(length=128), nullable=False),
        sa.Column("name_en", sa.String(length=128), nullable=False),
        sa.Column("aliases", sa.JSON(), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("retired_by", sa.String(length=16), nullable=False),
        sa.Column("origin", sa.String(length=16), nullable=False),
        sa.Column("lead", sa.Text(), nullable=False),
        sa.Column("lead_signature", sa.Text(), nullable=False),
        sa.Column("check_signature", sa.Text(), nullable=False),
        sa.Column("starred", sa.Boolean(), nullable=False),
        sa.Column("opened_at", sa.DateTime(), nullable=True),
        sa.Column("sort_order", sa.Integer(), nullable=False),
        sa.Column("placed_by", sa.String(length=16), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["parent_id"], ["kb_nodes.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_kb_nodes_key"), "kb_nodes", ["key"], unique=False)
    op.create_index(op.f("ix_kb_nodes_parent_id"), "kb_nodes", ["parent_id"], unique=False)
    op.create_index(op.f("ix_kb_nodes_status"), "kb_nodes", ["status"], unique=False)

    op.create_table(
        "leads",
        sa.Column("id", sa.String(length=26), nullable=False),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("origin", sa.String(length=16), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("source_run_id", sa.String(length=26), nullable=True),
        sa.Column("evidence", sa.JSON(), nullable=False),
        sa.Column("target_type", sa.String(length=16), nullable=False),
        sa.Column("target_id", sa.String(length=26), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("resolved_at", sa.DateTime(), nullable=True),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_leads_status"), "leads", ["status"], unique=False)

    op.create_table(
        "model_calls",
        sa.Column("id", sa.String(length=26), nullable=False),
        sa.Column("kind", sa.String(length=16), nullable=False),
        sa.Column("run_id", sa.String(length=26), nullable=True),
        sa.Column("model", sa.String(length=128), nullable=False),
        sa.Column("prompt_tokens", sa.Integer(), nullable=False),
        sa.Column("completion_tokens", sa.Integer(), nullable=False),
        sa.Column("total_tokens", sa.Integer(), nullable=False),
        sa.Column("latency_ms", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_model_calls_created_at"), "model_calls", ["created_at"], unique=False)
    op.create_index(op.f("ix_model_calls_kind"), "model_calls", ["kind"], unique=False)
    op.create_index(op.f("ix_model_calls_run_id"), "model_calls", ["run_id"], unique=False)

    op.create_table(
        "preferences",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("data", sa.JSON(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_table(
        "radar_presets",
        sa.Column("id", sa.String(length=26), nullable=False),
        sa.Column("scope", sa.String(length=16), nullable=False),
        sa.Column("label", sa.String(length=128), nullable=False),
        sa.Column("question", sa.Text(), nullable=False),
        sa.Column("queries_hint", sa.JSON(), nullable=False),
        sa.Column("origin", sa.String(length=16), nullable=False),
        sa.Column("sort_order", sa.Integer(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_radar_presets_scope"), "radar_presets", ["scope"], unique=False)

    op.create_table(
        "research_topics",
        sa.Column("id", sa.String(length=26), nullable=False),
        sa.Column("question", sa.Text(), nullable=False),
        sa.Column("why", sa.Text(), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("origin", sa.String(length=16), nullable=False),
        sa.Column("lead_id", sa.String(length=26), nullable=True),
        sa.Column("legacy_question_id", sa.String(length=26), nullable=True),
        sa.Column("archived_at", sa.DateTime(), nullable=True),
        sa.Column("last_run_at", sa.DateTime(), nullable=True),
        sa.Column("synthesized_at", sa.DateTime(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_research_topics_status"), "research_topics", ["status"], unique=False)

    op.create_table(
        "topics",
        sa.Column("id", sa.String(length=26), nullable=False),
        sa.Column("name", sa.String(length=128), nullable=False),
        sa.Column("name_en", sa.String(length=128), nullable=False),
        sa.Column("slug", sa.String(length=128), nullable=False),
        sa.Column("parent_id", sa.String(length=26), nullable=True),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("aliases", sa.JSON(), nullable=False),
        sa.Column("origin", sa.String(length=16), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("sort_order", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["parent_id"], ["topics.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("name"),
    )
    op.create_index(op.f("ix_topics_slug"), "topics", ["slug"], unique=False)
    op.create_index(op.f("ix_topics_status"), "topics", ["status"], unique=False)

    op.create_table(
        "trails",
        sa.Column("id", sa.String(length=26), nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("saved", sa.Boolean(), nullable=False),
        sa.Column("page", sa.String(length=8), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_trails_updated_at"), "trails", ["updated_at"], unique=False)

    op.create_table(
        "agent_questions",
        sa.Column("id", sa.String(length=26), nullable=False),
        sa.Column("question", sa.Text(), nullable=False),
        sa.Column("rationale", sa.Text(), nullable=False),
        sa.Column("topic_id", sa.String(length=26), nullable=True),
        sa.Column("origin", sa.String(length=16), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("last_run_id", sa.String(length=26), nullable=True),
        sa.Column("last_checked_at", sa.DateTime(), nullable=True),
        sa.Column("queries_hint", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["topic_id"], ["topics.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_agent_questions_status"), "agent_questions", ["status"], unique=False)

    op.create_table(
        "conversation_messages",
        sa.Column("id", sa.String(length=26), nullable=False),
        sa.Column("session_id", sa.String(length=26), nullable=False),
        sa.Column("role", sa.String(length=16), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("citations", sa.JSON(), nullable=False),
        sa.Column("meta", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["session_id"], ["conversations.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_conversation_messages_created_at"), "conversation_messages", ["created_at"], unique=False)
    op.create_index(op.f("ix_conversation_messages_session_id"), "conversation_messages", ["session_id"], unique=False)

    op.create_table(
        "explainers",
        sa.Column("id", sa.String(length=26), nullable=False),
        sa.Column("item_id", sa.String(length=26), nullable=False),
        sa.Column("markdown", sa.Text(), nullable=False),
        sa.Column("basis", sa.String(length=16), nullable=False),
        sa.Column("generated_by", sa.String(length=16), nullable=False),
        sa.Column("model", sa.String(length=128), nullable=False),
        sa.Column("citations", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["item_id"], ["items.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_explainers_item_id"), "explainers", ["item_id"], unique=False)

    op.create_table(
        "feeds",
        sa.Column("id", sa.String(length=26), nullable=False),
        sa.Column("url", sa.Text(), nullable=False),
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False),
        sa.Column("topic_id", sa.String(length=26), nullable=True),
        sa.Column("origin", sa.String(length=16), nullable=False),
        sa.Column("last_status", sa.String(length=16), nullable=False),
        sa.Column("last_error", sa.Text(), nullable=False),
        sa.Column("last_fetched_at", sa.DateTime(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["topic_id"], ["topics.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("url"),
    )
    op.create_table(
        "item_analyses",
        sa.Column("item_id", sa.String(length=26), nullable=False),
        sa.Column("analyzer", sa.String(length=128), nullable=False),
        sa.Column("model", sa.String(length=128), nullable=False),
        sa.Column("data", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["item_id"], ["items.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("item_id"),
    )
    op.create_table(
        "item_contents",
        sa.Column("item_id", sa.String(length=26), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("char_count", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("method", sa.String(length=32), nullable=False),
        sa.Column("format", sa.String(length=16), nullable=False),
        sa.Column("error", sa.Text(), nullable=False),
        sa.Column("fetched_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["item_id"], ["items.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("item_id"),
    )
    op.create_table(
        "item_mentions",
        sa.Column("id", sa.String(length=26), nullable=False),
        sa.Column("item_id", sa.String(length=26), nullable=False),
        sa.Column("url", sa.Text(), nullable=False),
        sa.Column("provider", sa.String(length=64), nullable=False),
        sa.Column("source_name", sa.String(length=255), nullable=False),
        sa.Column("found_at", sa.DateTime(), nullable=False),
        sa.Column("run_id", sa.String(length=26), nullable=True),
        sa.Column("query", sa.Text(), nullable=False),
        sa.Column("extra", sa.JSON(), nullable=False),
        sa.ForeignKeyConstraint(["item_id"], ["items.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_item_mentions_item_id"), "item_mentions", ["item_id"], unique=False)
    op.create_index(op.f("ix_item_mentions_run_id"), "item_mentions", ["run_id"], unique=False)

    op.create_table(
        "item_relations",
        sa.Column("id", sa.String(length=26), nullable=False),
        sa.Column("from_item_id", sa.String(length=26), nullable=False),
        sa.Column("to_item_id", sa.String(length=26), nullable=False),
        sa.Column("kind", sa.String(length=16), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("score", sa.Float(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["from_item_id"], ["items.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["to_item_id"], ["items.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("from_item_id", "to_item_id", "kind", name="uq_relation"),
    )
    op.create_index(op.f("ix_item_relations_from_item_id"), "item_relations", ["from_item_id"], unique=False)
    op.create_index(op.f("ix_item_relations_to_item_id"), "item_relations", ["to_item_id"], unique=False)

    op.create_table(
        "item_topics",
        sa.Column("item_id", sa.String(length=26), nullable=False),
        sa.Column("topic_id", sa.String(length=26), nullable=False),
        sa.Column("confidence", sa.Float(), nullable=True),
        sa.Column("origin", sa.String(length=16), nullable=True),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.ForeignKeyConstraint(["item_id"], ["items.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["topic_id"], ["topics.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("item_id", "topic_id"),
    )
    op.create_table(
        "kb_cases",
        sa.Column("id", sa.String(length=26), nullable=False),
        sa.Column("team", sa.String(length=128), nullable=False),
        sa.Column("title", sa.String(length=300), nullable=False),
        sa.Column("item_id", sa.String(length=26), nullable=True),
        sa.Column("published_at", sa.DateTime(), nullable=True),
        sa.Column("focus", sa.String(length=16), nullable=False),
        sa.Column("branch_id", sa.String(length=26), nullable=True),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("starred", sa.Boolean(), nullable=False),
        sa.Column("reviewed_at", sa.DateTime(), nullable=True),
        sa.Column("review", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("doc_id", sa.String(length=26), nullable=True),
        sa.ForeignKeyConstraint(["branch_id"], ["kb_nodes.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["doc_id"], ["kb_docs.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["item_id"], ["items.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_kb_cases_branch_id"), "kb_cases", ["branch_id"], unique=False)
    op.create_index(op.f("ix_kb_cases_status"), "kb_cases", ["status"], unique=False)
    op.create_index(op.f("ix_kb_cases_team"), "kb_cases", ["team"], unique=False)

    op.create_table(
        "kb_doc_refs",
        sa.Column("doc_id", sa.String(length=26), nullable=False),
        sa.Column("n", sa.Integer(), nullable=False),
        sa.Column("title", sa.String(length=300), nullable=False),
        sa.Column("url", sa.String(length=1000), nullable=False),
        sa.Column("note", sa.String(length=300), nullable=False),
        sa.Column("item_id", sa.String(length=26), nullable=True),
        sa.ForeignKeyConstraint(["doc_id"], ["kb_docs.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["item_id"], ["items.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("doc_id", "n"),
    )
    op.create_table(
        "kb_doc_sections",
        sa.Column("id", sa.String(length=26), nullable=False),
        sa.Column("doc_id", sa.String(length=26), nullable=False),
        sa.Column("number", sa.String(length=24), nullable=False),
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("level", sa.Integer(), nullable=False),
        sa.Column("sort_order", sa.Integer(), nullable=False),
        sa.Column("skipped", sa.String(length=200), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.ForeignKeyConstraint(["doc_id"], ["kb_docs.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_kb_doc_sections_doc_id"), "kb_doc_sections", ["doc_id"], unique=False)

    op.create_table(
        "kb_extractions",
        sa.Column("item_id", sa.String(length=26), nullable=False),
        sa.Column("stats", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["item_id"], ["items.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("item_id"),
    )
    op.create_table(
        "kb_node_items",
        sa.Column("node_id", sa.String(length=26), nullable=False),
        sa.Column("item_id", sa.String(length=26), nullable=False),
        sa.ForeignKeyConstraint(["item_id"], ["items.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["node_id"], ["kb_nodes.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("node_id", "item_id"),
    )
    op.create_table(
        "kb_node_tags",
        sa.Column("node_id", sa.String(length=26), nullable=False),
        sa.Column("tag", sa.String(length=32), nullable=False),
        sa.ForeignKeyConstraint(["node_id"], ["kb_nodes.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("node_id", "tag"),
    )
    op.create_table(
        "kb_proposals",
        sa.Column("id", sa.String(length=26), nullable=False),
        sa.Column("kind", sa.String(length=16), nullable=False),
        sa.Column("node_id", sa.String(length=26), nullable=True),
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("why", sa.Text(), nullable=False),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("decided_at", sa.DateTime(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["node_id"], ["kb_nodes.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_kb_proposals_node_id"), "kb_proposals", ["node_id"], unique=False)
    op.create_index(op.f("ix_kb_proposals_status"), "kb_proposals", ["status"], unique=False)

    op.create_table(
        "kb_sightings",
        sa.Column("id", sa.String(length=26), nullable=False),
        sa.Column("name_key", sa.String(length=160), nullable=False),
        sa.Column("item_id", sa.String(length=26), nullable=True),
        sa.Column("team", sa.String(length=128), nullable=False),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.Column("point_ids", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["item_id"], ["items.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("name_key", "item_id", name="uq_kb_sighting"),
    )
    op.create_index(op.f("ix_kb_sightings_name_key"), "kb_sightings", ["name_key"], unique=False)

    op.create_table(
        "slides",
        sa.Column("id", sa.String(length=26), nullable=False),
        sa.Column("deck_id", sa.String(length=26), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("question", sa.Text(), nullable=False),
        sa.Column("instruction", sa.Text(), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("error", sa.Text(), nullable=False),
        sa.Column("spec", sa.JSON(), nullable=False),
        sa.Column("sources", sa.JSON(), nullable=False),
        sa.Column("run_id", sa.String(length=26), nullable=True),
        sa.Column("mode", sa.String(length=8), nullable=False),
        sa.Column("flags", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["deck_id"], ["decks.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_slides_deck_id"), "slides", ["deck_id"], unique=False)
    op.create_index(op.f("ix_slides_status"), "slides", ["status"], unique=False)

    op.create_table(
        "tag_affinity",
        sa.Column("topic_id", sa.String(length=26), nullable=False),
        sa.Column("score", sa.Float(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["topic_id"], ["topics.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("topic_id"),
    )
    op.create_table(
        "topic_cards",
        sa.Column("topic_id", sa.String(length=26), nullable=False),
        sa.Column("node_id", sa.String(length=26), nullable=False),
        sa.Column("added_by", sa.String(length=16), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["node_id"], ["kb_nodes.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["topic_id"], ["research_topics.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("topic_id", "node_id"),
    )
    op.create_table(
        "topic_notes",
        sa.Column("id", sa.String(length=26), nullable=False),
        sa.Column("topic_id", sa.String(length=26), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["topic_id"], ["research_topics.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_topic_notes_created_at"), "topic_notes", ["created_at"], unique=False)
    op.create_index(op.f("ix_topic_notes_topic_id"), "topic_notes", ["topic_id"], unique=False)

    op.create_table(
        "topic_versions",
        sa.Column("id", sa.String(length=26), nullable=False),
        sa.Column("topic_id", sa.String(length=26), nullable=False),
        sa.Column("number", sa.Integer(), nullable=False),
        sa.Column("trigger", sa.String(length=16), nullable=False),
        sa.Column("run_id", sa.String(length=26), nullable=True),
        sa.Column("summary", sa.Text(), nullable=False),
        sa.Column("disputes", sa.JSON(), nullable=False),
        sa.Column("open", sa.JSON(), nullable=False),
        sa.Column("prompt_tokens", sa.Integer(), nullable=False),
        sa.Column("completion_tokens", sa.Integer(), nullable=False),
        sa.Column("total_tokens", sa.Integer(), nullable=False),
        sa.Column("model", sa.String(length=128), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["topic_id"], ["research_topics.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_topic_versions_topic_id"), "topic_versions", ["topic_id"], unique=False)

    op.create_table(
        "trail_stops",
        sa.Column("id", sa.String(length=26), nullable=False),
        sa.Column("trail_id", sa.String(length=26), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("kind", sa.String(length=16), nullable=False),
        sa.Column("label", sa.String(length=160), nullable=False),
        sa.Column("ref", sa.JSON(), nullable=False),
        sa.Column("via", sa.String(length=160), nullable=False),
        sa.ForeignKeyConstraint(["trail_id"], ["trails.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_trail_stops_trail_id"), "trail_stops", ["trail_id"], unique=False)

    op.create_table(
        "tutor_sessions",
        sa.Column("id", sa.String(length=26), nullable=False),
        sa.Column("item_id", sa.String(length=26), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["item_id"], ["items.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_tutor_sessions_item_id"), "tutor_sessions", ["item_id"], unique=False)

    op.create_table(
        "kb_case_cards",
        sa.Column("case_id", sa.String(length=26), nullable=False),
        sa.Column("node_id", sa.String(length=26), nullable=False),
        sa.ForeignKeyConstraint(["case_id"], ["kb_cases.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["node_id"], ["kb_nodes.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("case_id", "node_id"),
    )
    op.create_table(
        "kb_points",
        sa.Column("id", sa.String(length=26), nullable=False),
        sa.Column("node_id", sa.String(length=26), nullable=True),
        sa.Column("case_id", sa.String(length=26), nullable=True),
        sa.Column("facet", sa.String(length=24), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("item_id", sa.String(length=26), nullable=True),
        sa.Column("quote", sa.Text(), nullable=False),
        sa.Column("state", sa.String(length=16), nullable=False),
        sa.Column("origin", sa.String(length=16), nullable=False),
        sa.Column("starred", sa.Boolean(), nullable=False),
        sa.Column("sort_order", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("stale_by", sa.String(length=26), nullable=True),
        sa.Column("stale_quote", sa.Text(), nullable=False),
        sa.Column("stale_why", sa.Text(), nullable=False),
        sa.Column("stale_at", sa.DateTime(), nullable=True),
        sa.Column("stale_kept", sa.Boolean(), nullable=False),
        sa.ForeignKeyConstraint(["case_id"], ["kb_cases.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["item_id"], ["items.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["node_id"], ["kb_nodes.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_kb_points_case_id"), "kb_points", ["case_id"], unique=False)
    op.create_index(op.f("ix_kb_points_item_id"), "kb_points", ["item_id"], unique=False)
    op.create_index(op.f("ix_kb_points_node_id"), "kb_points", ["node_id"], unique=False)
    op.create_index(op.f("ix_kb_points_stale_by"), "kb_points", ["stale_by"], unique=False)

    op.create_table(
        "runs",
        sa.Column("id", sa.String(length=26), nullable=False),
        sa.Column("type", sa.String(length=16), nullable=False),
        sa.Column("scope", sa.String(length=16), nullable=False),
        sa.Column("question", sa.Text(), nullable=False),
        sa.Column("preset_id", sa.String(length=26), nullable=True),
        sa.Column("question_id", sa.String(length=26), nullable=True),
        sa.Column("topic_id", sa.String(length=26), nullable=True),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("depth", sa.String(length=16), nullable=False),
        sa.Column("time_range", sa.String(length=16), nullable=False),
        sa.Column("params", sa.JSON(), nullable=False),
        sa.Column("stats", sa.JSON(), nullable=False),
        sa.Column("result", sa.JSON(), nullable=False),
        sa.Column("report_md", sa.Text(), nullable=False),
        sa.Column("report_path", sa.Text(), nullable=False),
        sa.Column("error", sa.Text(), nullable=False),
        sa.Column("started_at", sa.DateTime(), nullable=True),
        sa.Column("finished_at", sa.DateTime(), nullable=True),
        sa.Column("prompt_tokens", sa.Integer(), nullable=False),
        sa.Column("completion_tokens", sa.Integer(), nullable=False),
        sa.Column("total_tokens", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["question_id"], ["agent_questions.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_runs_status"), "runs", ["status"], unique=False)
    op.create_index(op.f("ix_runs_type"), "runs", ["type"], unique=False)

    op.create_table(
        "topic_claims",
        sa.Column("id", sa.String(length=26), nullable=False),
        sa.Column("topic_id", sa.String(length=26), nullable=False),
        sa.Column("version_id", sa.String(length=26), nullable=False),
        sa.Column("nature", sa.String(length=16), nullable=False),
        sa.Column("evidence_state", sa.String(length=16), nullable=False),
        sa.Column("stale", sa.Boolean(), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("why", sa.Text(), nullable=False),
        sa.Column("disposition", sa.String(length=16), nullable=False),
        sa.Column("replaces_id", sa.String(length=26), nullable=True),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("change", sa.JSON(), nullable=False),
        sa.Column("reader_state", sa.String(length=16), nullable=False),
        sa.Column("reader_at", sa.DateTime(), nullable=True),
        sa.Column("reader_text", sa.Text(), nullable=False),
        sa.Column("sort_order", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["topic_id"], ["research_topics.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["version_id"], ["topic_versions.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_topic_claims_topic_id"), "topic_claims", ["topic_id"], unique=False)
    op.create_index(op.f("ix_topic_claims_version_id"), "topic_claims", ["version_id"], unique=False)

    op.create_table(
        "tutor_messages",
        sa.Column("id", sa.String(length=26), nullable=False),
        sa.Column("session_id", sa.String(length=26), nullable=False),
        sa.Column("role", sa.String(length=16), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("citations", sa.JSON(), nullable=False),
        sa.Column("meta", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["session_id"], ["tutor_sessions.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_tutor_messages_created_at"), "tutor_messages", ["created_at"], unique=False)
    op.create_index(op.f("ix_tutor_messages_session_id"), "tutor_messages", ["session_id"], unique=False)

    op.create_table(
        "kb_doc_places",
        sa.Column("id", sa.String(length=26), nullable=False),
        sa.Column("point_id", sa.String(length=26), nullable=False),
        sa.Column("doc_id", sa.String(length=26), nullable=False),
        sa.Column("section_id", sa.String(length=26), nullable=False),
        sa.Column("ref", sa.Integer(), nullable=True),
        sa.Column("quote", sa.Text(), nullable=False),
        sa.ForeignKeyConstraint(["doc_id"], ["kb_docs.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["point_id"], ["kb_points.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["section_id"], ["kb_doc_sections.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_kb_doc_places_doc_id"), "kb_doc_places", ["doc_id"], unique=False)
    op.create_index(op.f("ix_kb_doc_places_point_id"), "kb_doc_places", ["point_id"], unique=False)

    op.create_table(
        "run_events",
        sa.Column("id", sa.String(length=26), nullable=False),
        sa.Column("run_id", sa.String(length=26), nullable=False),
        sa.Column("seq", sa.Integer(), nullable=False),
        sa.Column("kind", sa.String(length=16), nullable=False),
        sa.Column("message", sa.Text(), nullable=False),
        sa.Column("data", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["run_id"], ["runs.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_run_events_created_at"), "run_events", ["created_at"], unique=False)
    op.create_index(op.f("ix_run_events_run_id"), "run_events", ["run_id"], unique=False)

    op.create_table(
        "topic_claim_evidence",
        sa.Column("id", sa.String(length=26), nullable=False),
        sa.Column("claim_id", sa.String(length=26), nullable=False),
        sa.Column("n", sa.Integer(), nullable=False),
        sa.Column("kind", sa.String(length=16), nullable=False),
        sa.Column("item_id", sa.String(length=26), nullable=True),
        sa.Column("point_id", sa.String(length=26), nullable=True),
        sa.Column("case_id", sa.String(length=26), nullable=True),
        sa.Column("doc_id", sa.String(length=26), nullable=True),
        sa.Column("read_depth", sa.String(length=16), nullable=False),
        sa.Column("original", sa.Boolean(), nullable=False),
        sa.Column("quote", sa.Text(), nullable=False),
        sa.Column("supported", sa.Boolean(), nullable=True),
        sa.ForeignKeyConstraint(["claim_id"], ["topic_claims.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("claim_id", "n"),
    )
    op.create_index(op.f("ix_topic_claim_evidence_claim_id"), "topic_claim_evidence", ["claim_id"], unique=False)


def downgrade() -> None:
    """Drop everything, the tables that point last. Restoring the backup is usually the better way back."""
    op.drop_index("ix_topic_claim_evidence_claim_id")
    op.drop_table("topic_claim_evidence")
    op.drop_index("ix_run_events_run_id")
    op.drop_index("ix_run_events_created_at")

    op.drop_table("run_events")
    op.drop_index("ix_kb_doc_places_point_id")
    op.drop_index("ix_kb_doc_places_doc_id")

    op.drop_table("kb_doc_places")
    op.drop_index("ix_tutor_messages_session_id")
    op.drop_index("ix_tutor_messages_created_at")

    op.drop_table("tutor_messages")
    op.drop_index("ix_topic_claims_version_id")
    op.drop_index("ix_topic_claims_topic_id")

    op.drop_table("topic_claims")
    op.drop_index("ix_runs_type")
    op.drop_index("ix_runs_status")

    op.drop_table("runs")
    op.drop_index("ix_kb_points_stale_by")
    op.drop_index("ix_kb_points_node_id")
    op.drop_index("ix_kb_points_item_id")
    op.drop_index("ix_kb_points_case_id")

    op.drop_table("kb_points")
    op.drop_table("kb_case_cards")
    op.drop_index("ix_tutor_sessions_item_id")

    op.drop_table("tutor_sessions")
    op.drop_index("ix_trail_stops_trail_id")

    op.drop_table("trail_stops")
    op.drop_index("ix_topic_versions_topic_id")

    op.drop_table("topic_versions")
    op.drop_index("ix_topic_notes_topic_id")
    op.drop_index("ix_topic_notes_created_at")

    op.drop_table("topic_notes")
    op.drop_table("topic_cards")
    op.drop_table("tag_affinity")
    op.drop_index("ix_slides_status")
    op.drop_index("ix_slides_deck_id")

    op.drop_table("slides")
    op.drop_index("ix_kb_sightings_name_key")

    op.drop_table("kb_sightings")
    op.drop_index("ix_kb_proposals_status")
    op.drop_index("ix_kb_proposals_node_id")

    op.drop_table("kb_proposals")
    op.drop_table("kb_node_tags")
    op.drop_table("kb_node_items")
    op.drop_table("kb_extractions")
    op.drop_index("ix_kb_doc_sections_doc_id")

    op.drop_table("kb_doc_sections")
    op.drop_table("kb_doc_refs")
    op.drop_index("ix_kb_cases_team")
    op.drop_index("ix_kb_cases_status")
    op.drop_index("ix_kb_cases_branch_id")

    op.drop_table("kb_cases")
    op.drop_table("item_topics")
    op.drop_index("ix_item_relations_to_item_id")
    op.drop_index("ix_item_relations_from_item_id")

    op.drop_table("item_relations")
    op.drop_index("ix_item_mentions_run_id")
    op.drop_index("ix_item_mentions_item_id")

    op.drop_table("item_mentions")
    op.drop_table("item_contents")
    op.drop_table("item_analyses")
    op.drop_table("feeds")
    op.drop_index("ix_explainers_item_id")

    op.drop_table("explainers")
    op.drop_index("ix_conversation_messages_session_id")
    op.drop_index("ix_conversation_messages_created_at")

    op.drop_table("conversation_messages")
    op.drop_index("ix_agent_questions_status")

    op.drop_table("agent_questions")
    op.drop_index("ix_trails_updated_at")

    op.drop_table("trails")
    op.drop_index("ix_topics_status")
    op.drop_index("ix_topics_slug")

    op.drop_table("topics")
    op.drop_index("ix_research_topics_status")

    op.drop_table("research_topics")
    op.drop_index("ix_radar_presets_scope")

    op.drop_table("radar_presets")
    op.drop_table("preferences")
    op.drop_index("ix_model_calls_run_id")
    op.drop_index("ix_model_calls_kind")
    op.drop_index("ix_model_calls_created_at")

    op.drop_table("model_calls")
    op.drop_index("ix_leads_status")

    op.drop_table("leads")
    op.drop_index("ix_kb_nodes_status")
    op.drop_index("ix_kb_nodes_parent_id")
    op.drop_index("ix_kb_nodes_key")

    op.drop_table("kb_nodes")
    op.drop_table("kb_docs")
    op.drop_index("ix_items_title_key")
    op.drop_index("ix_items_status")
    op.drop_index("ix_items_starred")
    op.drop_index("ix_items_source_type")
    op.drop_index("ix_items_publisher")
    op.drop_index("ix_items_published_at")
    op.drop_index("ix_items_kind")
    op.drop_index("ix_items_is_demo")
    op.drop_index("ix_items_attention_score")
    op.drop_index("ix_items_analysis_status")

    op.drop_table("items")
    op.drop_table("home_visits")
    op.drop_table("decks")
    op.drop_index("ix_conversations_context_type")

    op.drop_table("conversations")
    op.drop_index("ix_activity_log_kind")
    op.drop_index("ix_activity_log_created_at")

    op.drop_table("activity_log")

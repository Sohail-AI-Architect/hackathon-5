"""Model metadata, pgvector type, and schema.sql invariant tests."""

from __future__ import annotations

from pathlib import Path

import pytest
from sqlalchemy.orm import configure_mappers

import app.models as models
from app.core.database import Base
from app.models.types import Vector

ROOT = Path(__file__).resolve().parents[1]

EXPECTED_TABLES = {
    "customers",
    "customer_identifiers",
    "channel_configs",
    "conversations",
    "messages",
    "tickets",
    "knowledge_base",
    "agent_metrics",
}


def test_all_eight_tables_registered_on_shared_base():
    assert set(Base.metadata.tables) == EXPECTED_TABLES


def test_all_models_exported_and_mappers_configure():
    expected_exports = [
        "Base",
        "Vector",
        "Customer",
        "CustomerIdentifier",
        "ChannelConfig",
        "Conversation",
        "Message",
        "Ticket",
        "KnowledgeBase",
        "AgentMetric",
    ]
    for name in expected_exports:
        assert hasattr(models, name), f"app.models missing export: {name}"
    configure_mappers()


def test_vector_type_serializes_for_pgvector():
    vector = Vector(1536)
    assert vector.dimensions == 1536
    assert "VECTOR(1536)" in vector.get_col_spec()
    processor = vector.bind_processor(None)
    assert processor([0.5, 1, -2.25]) == "[0.5,1.0,-2.25]"
    assert processor("[1,2,3]") == "[1,2,3]"
    assert processor(None) is None
    result_processor = vector.result_processor(None, None)
    assert result_processor("[1,2.5,-3]") == [1.0, 2.5, -3.0]
    assert result_processor(None) is None


@pytest.fixture(scope="module")
def schema_sql() -> str:
    return (ROOT / "schema.sql").read_text(encoding="utf-8")


def test_schema_defines_all_tables(schema_sql):
    for table in EXPECTED_TABLES:
        assert f"CREATE TABLE {table} (" in schema_sql, f"schema missing table {table}"


def test_schema_dependency_order_and_extension(schema_sql):
    assert schema_sql.index("CREATE EXTENSION IF NOT EXISTS vector") < schema_sql.index(
        "CREATE TABLE knowledge_base"
    )
    assert schema_sql.index("CREATE TABLE channel_configs") < schema_sql.index(
        "CREATE TABLE conversations"
    )
    assert "channel_id UUID NOT NULL REFERENCES channel_configs (id)" in schema_sql


def test_schema_partial_unique_primary_identifier(schema_sql):
    assert "CREATE UNIQUE INDEX idx_primary_identifier_unique" in schema_sql
    assert "WHERE is_primary = TRUE" in schema_sql


def test_schema_seeds_channel_configs_idempotently(schema_sql):
    assert "INSERT INTO channel_configs" in schema_sql
    for channel in ("web", "gmail", "whatsapp"):
        assert f"('{channel}'," in schema_sql
    assert "ON CONFLICT (channel_name) DO NOTHING" in schema_sql


def test_schema_view_and_indexes(schema_sql):
    assert "CREATE OR REPLACE VIEW active_conversations AS" in schema_sql
    assert "WHERE c.status = 'active'" in schema_sql
    assert "USING ivfflat (embedding vector_cosine_ops)" in schema_sql
    assert "CREATE OR REPLACE FUNCTION update_updated_at_column()" in schema_sql


def test_models_match_key_schema_columns():
    columns = {name: set(table.columns.keys()) for name, table in Base.metadata.tables.items()}
    assert {"metadata", "created_at", "updated_at"} <= columns["customers"]
    assert {"conversation_id", "sender_type", "content", "metadata"} <= columns["messages"]
    assert {"embedding", "tags", "category"} <= columns["knowledge_base"]
    assert {"confidence_score", "tokens_used", "latency_ms"} <= columns["agent_metrics"]
    assert {"sla_deadline", "priority", "status", "escalation_reason"} <= columns["tickets"]

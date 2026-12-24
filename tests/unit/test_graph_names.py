"""Vector table names of the LightRAG adapter fit the PostgreSQL limit (phase 6, ADR-0032)."""

from __future__ import annotations

import importlib

import pytest

pytest.importorskip("lightrag")

# The adapter imports LightRAG first, without the LightRAG import-time load_dotenv(".env").
from vlade_rag.knowledge.graph.lightrag import embedding_model_name

BaseVectorStorage = importlib.import_module("lightrag.base").BaseVectorStorage


def _table(model_name: str, dimension: int) -> str:
    """The table name LightRAG builds for the longest vector namespace."""
    suffix = BaseVectorStorage._collection_suffix_for(model_name, dimension)
    return f"lightrag_vdb_relation_{suffix}"


def test_short_name_keeps_the_existing_tables() -> None:
    assert embedding_model_name("openrouter", "baai/bge-m3", 1024) == "openrouter_baai_bge_m3_1024"


@pytest.mark.parametrize(
    ("provider", "model", "dimension"),
    [
        ("openrouter", "openai/text-embedding-3-small", 1536),
        ("openrouter", "openai/text-embedding-3-large", 3072),
        ("openai-compatible", "nomic-ai/nomic-embed-text-v1.5-very-long-name", 768),
    ],
)
def test_long_name_fits_the_postgres_limit(provider: str, model: str, dimension: int) -> None:
    table = _table(embedding_model_name(provider, model, dimension), dimension)
    # 62, not 63: PostgreSQL cuts the primary key "<table>_PK" to 63 bytes, the table name itself.
    assert len(table.encode("utf-8")) <= 62


def test_long_names_with_the_same_start_stay_different() -> None:
    small = embedding_model_name("openrouter", "openai/text-embedding-3-small", 1536)
    other = embedding_model_name("openrouter", "openai/text-embedding-3-smaller", 1536)
    assert small != other
    assert small == embedding_model_name("openrouter", "openai/text-embedding-3-small", 1536)

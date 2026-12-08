"""The LightRAG graph writes in the language of the base (phase 6, ADR-0032)."""

from __future__ import annotations

import pytest

pytest.importorskip("lightrag")

from vlade_rag.core.domain import KnowledgeBase, KnowledgeBaseConfig, uuid7
from vlade_rag.knowledge.graph.lightrag import LightRAGGraphIndex, addon_params_of


def _kb(language: str) -> KnowledgeBase:
    config = KnowledgeBaseConfig.model_validate(
        {"graph": {"enabled": True, "model": "openai/gpt-4o-mini"}, "language": language}
    )
    return KnowledgeBase(uuid7(), uuid7(), "contos", "Contos", config, uuid7())


def test_portuguese_base_extracts_in_brazilian_portuguese() -> None:
    params = addon_params_of(_kb("pt"))
    assert params["language"] == "Brazilian Portuguese"
    assert "- Pessoa:" in params["entity_types_guidance"]
    assert "`Outro`" in params["entity_types_guidance"]


def test_english_base_keeps_the_lightrag_defaults() -> None:
    assert addon_params_of(_kb("en")) == {"language": "English"}


def test_language_is_part_of_the_instance_fingerprint() -> None:
    # A new language needs a new LightRAG instance: the old one has the old prompts.
    assert LightRAGGraphIndex._fingerprint(_kb("pt")) != LightRAGGraphIndex._fingerprint(_kb("en"))

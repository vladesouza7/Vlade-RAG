"""OKF v0.2 helpers of the chat: frontmatter of wiki pages and OKF metadata filters.

The API writes the OKF frontmatter of a Markdown document into the chunk metadata with the
``okf_`` prefix (ADR-0033). The chat filters on the scalar fields ``okf_type`` and ``okf_status``.
A list field such as ``okf_tags`` cannot be filtered: the filter ``in`` compares one value.
"""

from __future__ import annotations

from typing import Any

# Example the chat shows next to the upload, so a user can write an OKF document.
OKF_EXAMPLE = """---
type: concept
title: Política de devolução
description: Prazo e condições para devolver um produto.
tags: [pos-venda, devolucao]
status: stable
---

# Política de devolução

O cliente pode devolver o produto em até sete dias corridos.
"""


def split_frontmatter(content: str) -> tuple[str, str]:
    """Split an OKF page into (YAML frontmatter, Markdown body). No frontmatter: ("", content)."""
    if not content.startswith("---\n"):
        return "", content
    end = content.find("\n---", 4)
    if end == -1:
        return "", content
    after = content.find("\n", end + 4)
    body = "" if after == -1 else content[after + 1 :]
    return content[4:end], body.lstrip("\n")


def okf_filter(okf_type: str, okf_status: str) -> dict[str, Any] | None:
    """Equality filter on the OKF fields the user typed. Empty fields add nothing."""
    out = {}
    if okf_type.strip():
        out["okf_type"] = okf_type.strip()
    if okf_status.strip():
        out["okf_status"] = okf_status.strip()
    return out or None


def merge_filters(*filters: dict[str, Any] | None) -> dict[str, Any] | None:
    """Combine filters with AND. The API reads several top-level keys as AND."""
    out: dict[str, Any] = {}
    for item in filters:
        out.update(item or {})
    return out or None

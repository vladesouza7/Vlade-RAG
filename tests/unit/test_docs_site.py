"""Structure of the documentation site (task 5.7)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parents[2]
CONFIG = ROOT / "mkdocs.yml"


class _MkDocsLoader(yaml.SafeLoader):
    """Safe loader that reads MkDocs ``!!python/name:`` tags as plain strings, without imports."""


_MkDocsLoader.add_multi_constructor(
    "tag:yaml.org,2002:python/name:", lambda _loader, suffix, _node: suffix
)


def config() -> dict[str, Any]:
    data = yaml.load(CONFIG.read_text(encoding="utf-8"), Loader=_MkDocsLoader)  # noqa: S506
    assert isinstance(data, dict)
    return data


def test_site_uses_the_repository_docs() -> None:
    data = config()
    assert data["docs_dir"] == "docs"
    assert data["site_dir"] == "site"
    assert data["theme"]["name"] == "material"
    assert data["theme"]["language"] == "pt-BR"
    assert (ROOT / data["docs_dir"] / "index.md").is_file()


def test_landing_page_links_to_the_main_documents() -> None:
    text = (ROOT / "docs" / "index.md").read_text(encoding="utf-8")
    for name in ("PROJECT_SPEC.md", "ARCHITECTURE.md", "MCP_SPEC.md", "ROADMAP.md"):
        assert name in text


def test_search_plugin_is_enabled() -> None:
    plugins = config()["plugins"]
    assert any((plugin == "search" or plugin.get("search") is not None) for plugin in plugins)

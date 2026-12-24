"""Every icon class on the screens has a rule in the Lucide subset (make icons)."""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from conftest import HTMX, FakeApi
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parent.parent / "src" / "docmind"
CSS = ROOT / "static" / "vendor" / "lucide" / "lucide.css"
RULES = set(re.findall(r"\.li-([a-z0-9-]+)::before", CSS.read_text(encoding="utf-8")))
ICON = re.compile(r"(?<![\w-])li-([a-z0-9]+(?:-[a-z0-9]+)*)")
GRAPH_ON = {"retrievers": ["vector", "graph"], "graph": {"enabled": True}}
MODALS = ("/folders/new", "/f/contos/delete")


@pytest.mark.parametrize(
    "path",
    [
        "/f/contos/chat",
        "/f/contos/docs",
        "/f/contos/search",
        "/f/contos/wiki",
        "/f/contos/graph",
        "/settings",
        *MODALS,
    ],
)
def test_page_icons_are_in_the_font(signed_in: TestClient, fake: FakeApi, path: str) -> None:
    fake.add_kb("contos", "Contos", config=GRAPH_ON)
    res = signed_in.get(path, headers=HTMX if path in MODALS else {})
    assert res.status_code == 200, res.text[:300]
    used = set(ICON.findall(res.text))
    assert used, "the page shows no icon"
    assert used <= RULES, f"no Lucide rule for {sorted(used - RULES)}"
    assert 'class="ri-' not in res.text


def test_welcome_icons_are_in_the_font(client: TestClient) -> None:
    used = set(ICON.findall(client.get("/").text))
    assert used, "the page shows no icon"
    assert used <= RULES, sorted(used - RULES)


def test_script_icons_are_in_the_font() -> None:
    used = {
        name
        for path in (ROOT / "static" / "js").glob("*.js")
        for name in ICON.findall(path.read_text(encoding="utf-8"))
    }
    assert used <= RULES, sorted(used - RULES)


@pytest.mark.parametrize(
    ("path", "label"),
    [
        ("/f/contos/chat", "Perguntar"),
        ("/f/contos/docs", "Documentos"),
        ("/f/contos/search", "Buscar trechos"),
        ("/f/contos/wiki", "Wiki"),
        ("/f/contos/graph", "Grafo"),
        ("/settings", "Configurações"),
    ],
)
def test_page_names_its_screen(signed_in: TestClient, fake: FakeApi, path: str, label: str) -> None:
    fake.add_kb("contos", "Contos", config=GRAPH_ON)
    assert f'<b aria-current="page">{label}</b>' in signed_in.get(path).text

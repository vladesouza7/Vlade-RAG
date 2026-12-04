"""OKF helpers, wiki and graph routes of the client, and their error messages."""

from __future__ import annotations

import json

import httpx
import pytest

from vlade_chat.client import FILE_KEY, VladeApiError, VladeClient
from vlade_chat.messages import feature_error_message
from vlade_chat.okf import merge_filters, okf_filter, split_frontmatter


def _client(handler: object) -> VladeClient:
    return VladeClient("http://api", "vrag_x", transport=httpx.MockTransport(handler))  # type: ignore[arg-type]


def test_split_frontmatter() -> None:
    page = "---\ntype: Topic\ntitle: Barba Azul\n---\n\n# Barba Azul\n\nTexto [^1].\n"
    assert split_frontmatter(page) == (
        "type: Topic\ntitle: Barba Azul",
        "# Barba Azul\n\nTexto [^1].\n",
    )
    assert split_frontmatter("# Sem frontmatter") == ("", "# Sem frontmatter")
    assert split_frontmatter("---\ntype: x\n") == ("", "---\ntype: x\n")  # not closed


def test_okf_filter_and_merge() -> None:
    assert okf_filter("", "  ") is None
    assert okf_filter(" concept ", "") == {"okf_type": "concept"}
    files = {FILE_KEY: {"in": ["f-1"]}}
    okf = okf_filter("concept", "stable")
    assert merge_filters(files, okf) == {
        FILE_KEY: {"in": ["f-1"]},
        "okf_type": "concept",
        "okf_status": "stable",
    }
    assert merge_filters(None, None) is None


def test_wiki_routes() -> None:
    seen: list[tuple[str, str, object]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content) if request.content else None
        seen.append((request.method, request.url.path, body))
        if request.url.path.endswith("/wiki/pages"):
            return httpx.Response(200, json=[{"path": "a.md", "content": "---\ntype: T\n---\n"}])
        if request.url.path.endswith("/wiki/lint"):
            return httpx.Response(200, json={"pages": 1, "links": 0, "problems": []})
        return httpx.Response(200, json={"path": "prazo.md", "content": "x"})

    client = _client(handler)
    assert client.wiki_pages("docs")[0]["path"] == "a.md"
    assert client.wiki_synthesize("docs", "Prazo")["path"] == "prazo.md"
    client.wiki_synthesize("docs", "Prazo", "conceitos/prazo.md")
    assert client.wiki_lint("docs")["problems"] == []
    assert seen == [
        ("GET", "/v1/knowledge-bases/docs/wiki/pages", None),
        ("POST", "/v1/knowledge-bases/docs/wiki/synthesize", {"subject": "Prazo"}),
        (
            "POST",
            "/v1/knowledge-bases/docs/wiki/synthesize",
            {"subject": "Prazo", "path": "conceitos/prazo.md"},
        ),
        ("POST", "/v1/knowledge-bases/docs/wiki/lint", None),
    ]


def test_graph_search_sends_only_the_given_options() -> None:
    bodies: list[object] = []

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/v1/knowledge-bases/docs/graph/search"
        bodies.append(json.loads(request.content))
        return httpx.Response(200, json={"entities": [], "relations": [], "chunks": []})

    client = _client(handler)
    client.graph_search("docs", "autores")
    client.graph_search("docs", "autores", mode="local", top_k=10)
    assert bodies == [{"query": "autores"}, {"query": "autores", "mode": "local", "top_k": 10}]


def test_create_base_with_the_graph_on() -> None:
    from vlade_chat.client import graph_kb_config

    bodies: list[object] = []

    def handler(request: httpx.Request) -> httpx.Response:
        bodies.append(json.loads(request.content))
        return httpx.Response(201, json={"slug": "g"})

    client = _client(handler)
    client.create_knowledge_base("g", "G")
    client.create_knowledge_base("g", "G", graph_kb_config(" coarena ", "ergo-1-0 "))
    assert graph_kb_config("c", "m", 16384)["graph"]["max_output_tokens"] == 16384
    assert bodies == [
        {"slug": "g", "name": "G"},
        {
            "slug": "g",
            "name": "G",
            "config": {
                "graph": {"enabled": True, "provider": "coarena", "model": "ergo-1-0"},
                "retrieval": {"retrievers": ["dense", "lexical", "graph"]},
            },
        },
    ]


@pytest.mark.parametrize(
    ("status", "detail", "expected"),
    [
        (404, "This server has no wiki store configured.", "VLADE_WIKI__ENABLED=true"),
        (422, "The knowledge graph is not configured on this server.", "VLADE_GRAPH__DATABASE_URL"),
        (422, "The knowledge graph is not enabled for the base 'x'.", "graph.enabled"),
        (422, "No source chunks were found for this subject.", "não tem trechos"),
        (503, "The model 'm' returned an empty wiki page. Try again.", "página vazia"),
    ],
)
def test_feature_errors_have_a_message(status: int, detail: str, expected: str) -> None:
    message = feature_error_message(VladeApiError(status, "code", detail))
    assert message is not None and expected in message


def test_other_errors_have_no_feature_message() -> None:
    assert feature_error_message(VladeApiError(404, "not_found", "Knowledge base x")) is None

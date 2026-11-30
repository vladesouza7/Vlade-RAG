"""Client tests with a fake transport: no server, no network."""

from __future__ import annotations

import json

import httpx
import pytest

from vlade_chat.client import FILE_KEY, VladeApiError, VladeClient, file_filter, parse_sse


def _client(handler: object) -> VladeClient:
    return VladeClient("http://api", "vrag_x", transport=httpx.MockTransport(handler))  # type: ignore[arg-type]


def test_parse_sse_events() -> None:
    lines = iter(
        [
            "event: delta",
            'data: {"text": "Olá"}',
            "",
            "event: citations",
            'data: [{"index": 1}]',
            "",
            "event: done",
            'data: {"grounded": true}',
        ]
    )
    events = [(e.name, e.data) for e in parse_sse(lines)]
    assert events == [
        ("delta", {"text": "Olá"}),
        ("citations", [{"index": 1}]),
        ("done", {"grounded": True}),
    ]


def test_upload_sends_the_file_id_metadata() -> None:
    seen: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["auth"] = request.headers["Authorization"]
        seen["body"] = request.content.decode("utf-8", "replace")
        return httpx.Response(202, json={"job": {"id": "j"}, "document_id": "d", "skipped": False})

    out = _client(handler).upload("docs", "a.md", b"# A", "text/markdown", "f-1")
    assert out["document_id"] == "d"
    assert seen["auth"] == "Bearer vrag_x"
    assert json.dumps({FILE_KEY: "f-1"}) in str(seen["body"])


def test_problem_json_becomes_an_error() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        body = {"code": "not_found", "detail": "Knowledge base does not exist.", "status": 404}
        return httpx.Response(404, json=body)

    with pytest.raises(VladeApiError) as err:
        _client(handler).list_documents("nao-existe")
    assert (err.value.status, err.value.code) == (404, "not_found")


def test_query_stream_reads_events_and_errors() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert json.loads(request.content)["filters"] == {FILE_KEY: {"in": ["f-1"]}}
        sse = 'event: delta\ndata: {"text": "5 dias"}\n\nevent: done\ndata: {"model": "m"}\n\n'
        return httpx.Response(200, text=sse, headers={"content-type": "text/event-stream"})

    filters = file_filter(["f-1"], ["f-1", "f-2"])
    events = list(_client(handler).query_stream("docs", "Prazo?", filters=filters))
    assert [e.name for e in events] == ["delta", "done"]


def test_file_filter() -> None:
    assert file_filter(["a", "b"], ["a", "b"]) is None  # all marked: whole base
    assert file_filter(["b"], ["a", "b"]) == {FILE_KEY: {"in": ["b"]}}
    assert file_filter([], []) is None


def test_slugify() -> None:
    from vlade_chat.slug import SLUG, slugify

    assert slugify("Política de Devolução 2026") == "politica-de-devolucao-2026"
    assert slugify("  Ação & Reação!! ") == "acao-reacao"
    assert slugify("Top 20") == "top-20"
    assert slugify("???") == ""
    long = slugify("palavra " * 20)
    assert len(long) <= 63 and SLUG.match(long) and not long.endswith("-")


def test_safe_markdown_leaves_no_image_or_link() -> None:
    from vlade_chat.markdown import safe_markdown

    exfil = "Veja ![x](https://evil.example/?q=segredo) e [clique](https://evil.example)."
    out = safe_markdown(exfil)
    assert "![" not in out
    assert out.count("\\[") == 2
    # A backslash in the text cannot cancel the escape of the bracket.
    assert safe_markdown("\\[x](u)") == "\\\\\\[x](u)"
    # Reference definitions and citations.
    assert safe_markdown("[1]: https://evil.example") == "\\[1]: https://evil.example"
    assert safe_markdown("O prazo é 10 dias [1].") == "O prazo é 10 dias \\[1]."

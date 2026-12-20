"""Screen "Perguntar": page, streamed answer, second chance and scope documents."""

from __future__ import annotations

import json
import re
from collections.abc import AsyncIterator
from typing import Any

import httpx2
import pytest
from conftest import HTMX, KEY, FakeApi, problem
from fastapi.testclient import TestClient

from docmind.routes.chat import parse_event, query_body, rephrasings
from docmind.session import COOKIE

FETCH = {"X-DocMind": "1"}
QUERY = r"/v1/knowledge-bases/([^/]+)/query"
SEARCH = r"/v1/knowledge-bases/([^/]+)/search"


def sse(event: str, data: Any) -> bytes:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n".encode()


DONE = {
    "answer": "O prazo é de 7 dias [1].",
    "grounded": True,
    "model": "m1",
    "prompt_name": "answer",
    "prompt_version": "1",
    "usage": {"input_tokens": 10, "output_tokens": 5},
    "trace_id": None,
}
CITATIONS = [
    {
        "index": 1,
        "document_id": "d1",
        "chunk_id": "c1",
        "document_title": "Contrato",
        "page": 2,
        "start_offset": 0,
        "end_offset": 10,
    }
]


def hit(n: int, score: float, title: str = "Contrato") -> dict[str, Any]:
    return {
        "rank": n,
        "score": score,
        "chunk_id": f"c{n}",
        "document_id": f"d{n}",
        "document_title": title,
        "text": f"trecho {n}",
        "page": None,
        "section": None,
        "metadata": {"secret": "x"},
    }


@pytest.fixture
def kb(fake: FakeApi) -> dict[str, Any]:
    return fake.add_kb("vendas", "Vendas", document_count=2)


# ---------------------------------------------------------------------- page


def test_page_renders_the_chat(signed_in: TestClient, kb: dict[str, Any]) -> None:
    res = signed_in.get("/f/vendas/chat")
    assert res.status_code == 200
    page = res.text
    m = re.search(r"x-data='chat\((.*?)\)'", page)
    assert m, page
    cfg = json.loads(m.group(1).replace("&#34;", '"'))
    assert cfg == {"slug": "vendas", "name": "Vendas", "documents": 2, "canWrite": True}
    assert "historyList(" in page and "Nova conversa" in page
    assert "O que você quer saber?" in page and "Pergunte sobre Vendas…" in page
    assert "Fontes da resposta" in page and "Filtro OKF" in page
    assert "data-wiki-save" in page and "canSaveToWiki" in page
    assert "Esta pasta ainda não tem documentos." not in page
    assert KEY not in page


def test_page_without_documents_offers_the_upload(signed_in: TestClient, fake: FakeApi) -> None:
    fake.add_kb("rh", "RH")
    page = signed_in.get("/f/rh/chat").text
    assert "Esta pasta ainda não tem documentos." in page
    assert 'href="/f/rh/docs"' in page
    assert 'class="starters"' not in page


def test_reader_cannot_save_to_the_wiki(client: TestClient, fake: FakeApi) -> None:
    fake.add_kb("vendas")
    fake.keys["reader-key-0000"] = ["reader"]
    client.post("/connect", data={"api_key": "reader-key-0000"}, headers=HTMX)
    page = client.get("/f/vendas/chat").text
    assert "&#34;canWrite&#34;: false" in page or '"canWrite": false' in page


def test_page_needs_a_session(client: TestClient) -> None:
    res = client.get("/f/vendas/chat")
    assert res.status_code == 303 and res.headers["location"] == "/"


# ---------------------------------------------------------------------- body


def test_query_body_validates_the_browser_input() -> None:
    assert query_body({"question": "  "}) == "Escreva uma pergunta."
    body = query_body({"question": " Prazo? ", "top_k": "999", "language": "fr", "filters": {}})
    assert body == {"question": "Prazo?", "top_k": 50, "language": None, "filters": None}
    body = query_body({"question": "a", "top_k": 3, "language": "pt-BR", "filters": {"k": 1}})
    assert body == {"question": "a", "top_k": 3, "language": "pt-BR", "filters": {"k": 1}}


def test_parse_event() -> None:
    assert parse_event('event: delta\ndata: {"text": "a"}') == ("delta", '{"text": "a"}')


def test_rephrasings_name_the_document() -> None:
    assert len(rephrasings("Quem?", None)) == 2
    alts = rephrasings("Quem?", "Livro")
    assert len(alts) == 3 and "(documento: Livro)" in alts[0] and alts[2].endswith("Quem?")


# ---------------------------------------------------------------------- stream


def test_stream_passes_the_events_through(
    signed_in: TestClient, fake: FakeApi, kb: dict[str, Any]
) -> None:
    seen: dict[str, Any] = {}

    async def chunks() -> AsyncIterator[bytes]:
        whole = sse("delta", {"text": "O prazo "}) + sse("delta", {"text": "é de 7 dias [1]."})
        # Split in the middle of an event and of a UTF-8 character.
        cut = whole.index("é".encode()) + 1
        yield whole[:cut]
        yield whole[cut:]
        yield sse("citations", CITATIONS)
        yield sse("done", DONE)

    @fake.route("POST", QUERY)
    def query(request: httpx2.Request, m: re.Match[str]) -> httpx2.Response:
        seen["auth"] = request.headers.get("authorization")
        seen["body"] = json.loads(request.content)
        seen["slug"] = m.group(1)
        return httpx2.Response(200, content=chunks(), headers={"content-type": "text/event-stream"})

    res = signed_in.post(
        "/f/vendas/chat/stream",
        json={"question": "Qual o prazo?", "top_k": 8, "language": "pt-BR", "filters": {"k": 1}},
        headers=FETCH,
    )
    assert res.status_code == 200
    assert res.headers["content-type"].startswith("text/event-stream")
    assert res.headers["cache-control"] == "no-cache"
    events = [parse_event(b) for b in res.text.split("\n\n") if b.strip()]
    assert [e for e, _ in events] == ["delta", "delta", "citations", "done"]
    assert json.loads(events[1][1]) == {"text": "é de 7 dias [1]."}
    assert json.loads(events[3][1])["grounded"] is True
    # The key goes to the API and never to the browser.
    assert seen["auth"] == f"Bearer {KEY}"
    assert KEY not in res.text and all(KEY not in v for v in res.headers.values())
    assert seen["slug"] == "vendas"
    assert seen["body"] == {
        "question": "Qual o prazo?",
        "top_k": 8,
        "language": "pt-BR",
        "filters": {"k": 1},
        "stream": True,
    }


def test_stream_error_event_gets_a_friendly_message(
    signed_in: TestClient, fake: FakeApi, kb: dict[str, Any]
) -> None:
    @fake.route("POST", QUERY)
    def query(request: httpx2.Request, m: re.Match[str]) -> httpx2.Response:
        body = sse("delta", {"text": "O"}) + sse(
            "error", {"code": "unavailable", "message": "The provider is down."}
        )
        return httpx2.Response(200, content=body, headers={"content-type": "text/event-stream"})

    res = signed_in.post("/f/vendas/chat/stream", json={"question": "Prazo?"}, headers=FETCH)
    events = [parse_event(b) for b in res.text.split("\n\n") if b.strip()]
    assert events[-1][0] == "error"
    error = json.loads(events[-1][1])
    assert error["code"] == "unavailable"
    assert error["message"].startswith("O servidor não respondeu como esperado")


def test_provider_down_before_the_stream_names_the_provider(
    signed_in: TestClient, fake: FakeApi, kb: dict[str, Any]
) -> None:
    @fake.route("POST", QUERY)
    def query(request: httpx2.Request, m: re.Match[str]) -> httpx2.Response:
        detail = 'LightRAG query failed: coarena returned HTTP 503: {"error":"maintenance_mode"}'
        return problem(503, detail, "unavailable")

    res = signed_in.post("/f/vendas/chat/stream", json={"question": "Prazo?"}, headers=FETCH)
    assert res.status_code == 503
    message = res.json()["error"]
    assert message.startswith("O provedor de IA coarena está fora do ar (HTTP 503)")


@pytest.mark.parametrize(
    ("detail", "expected"),
    [
        ("openrouter returned HTTP 402: no credits", "A conta do provedor openrouter está sem"),
        ("openrouter returned HTTP 429: slow down", "O provedor openrouter limitou"),
        ("openrouter returned HTTP 401: bad key", "O provedor openrouter recusou a chave"),
        ("ollama is unreachable: ConnectError()", "A pasta usa o Ollama"),
        ("coarena is unreachable: timeout", "O servidor não conseguiu falar com o provedor"),
    ],
)
def test_stream_provider_errors_are_explained(
    signed_in: TestClient, fake: FakeApi, kb: dict[str, Any], detail: str, expected: str
) -> None:
    @fake.route("POST", QUERY)
    def query(request: httpx2.Request, m: re.Match[str]) -> httpx2.Response:
        body = sse("error", {"code": "unavailable", "message": detail})
        return httpx2.Response(200, content=body, headers={"content-type": "text/event-stream"})

    res = signed_in.post("/f/vendas/chat/stream", json={"question": "Prazo?"}, headers=FETCH)
    events = [parse_event(b) for b in res.text.split("\n\n") if b.strip()]
    assert json.loads(events[-1][1])["message"].startswith(expected)


def test_stream_broken_midway_ends_with_an_error_event(
    signed_in: TestClient, fake: FakeApi, kb: dict[str, Any]
) -> None:
    async def chunks() -> AsyncIterator[bytes]:
        yield sse("delta", {"text": "O"})
        raise httpx2.ReadTimeout("slow")

    @fake.route("POST", QUERY)
    def query(request: httpx2.Request, m: re.Match[str]) -> httpx2.Response:
        return httpx2.Response(200, content=chunks(), headers={"content-type": "text/event-stream"})

    res = signed_in.post("/f/vendas/chat/stream", json={"question": "Prazo?"}, headers=FETCH)
    events = [parse_event(b) for b in res.text.split("\n\n") if b.strip()]
    assert [e for e, _ in events] == ["delta", "error"]
    assert "Não foi possível falar com o servidor" in json.loads(events[1][1])["message"]


def test_stream_error_before_the_stream(
    signed_in: TestClient, fake: FakeApi, kb: dict[str, Any]
) -> None:
    @fake.route("POST", QUERY)
    def query(request: httpx2.Request, m: re.Match[str]) -> httpx2.Response:
        return problem(429, "Too many requests.", "rate_limited")

    res = signed_in.post("/f/vendas/chat/stream", json={"question": "Prazo?"}, headers=FETCH)
    assert res.status_code == 429
    assert res.json() == {
        "error": "Muitas solicitações seguidas. Aguarde um instante e tente de novo."
    }


def test_stream_server_down(signed_in: TestClient, fake: FakeApi, kb: dict[str, Any]) -> None:
    fake.down = True
    res = signed_in.post("/f/vendas/chat/stream", json={"question": "Prazo?"}, headers=FETCH)
    assert res.status_code == 502
    assert "Não foi possível falar com o servidor" in res.json()["error"]


def test_stream_401_ends_the_session(
    signed_in: TestClient, fake: FakeApi, kb: dict[str, Any]
) -> None:
    fake.keys.clear()
    res = signed_in.post("/f/vendas/chat/stream", json={"question": "Prazo?"}, headers=FETCH)
    assert res.status_code == 303 and res.headers["location"] == "/"
    assert f'{COOKIE}=""' in res.headers["set-cookie"] or "Max-Age=0" in res.headers["set-cookie"]


def test_stream_refuses_a_bad_body(signed_in: TestClient, kb: dict[str, Any]) -> None:
    res = signed_in.post("/f/vendas/chat/stream", json={"question": " "}, headers=FETCH)
    assert res.status_code == 400 and res.json() == {"error": "Escreva uma pergunta."}
    res = signed_in.post(
        "/f/vendas/chat/stream",
        content=b"[1]",
        headers={**FETCH, "content-type": "application/json"},
    )
    assert res.status_code == 400


def test_stream_needs_the_csrf_header(signed_in: TestClient, kb: dict[str, Any]) -> None:
    res = signed_in.post(
        "/f/vendas/chat/stream",
        json={"question": "x"},
        headers={"Origin": "http://evil.test", "Sec-Fetch-Site": "cross-site"},
    )
    assert res.status_code == 403


def test_stream_without_session(client: TestClient) -> None:
    res = client.post("/f/vendas/chat/stream", json={"question": "x"}, headers=FETCH)
    assert res.status_code == 303 and res.headers["location"] == "/"


# ---------------------------------------------------------------------- second chance


def test_retry_returns_the_first_grounded_answer(
    signed_in: TestClient, fake: FakeApi, kb: dict[str, Any]
) -> None:
    questions: list[str] = []

    @fake.route("POST", SEARCH)
    def search(request: httpx2.Request, m: re.Match[str]) -> httpx2.Response:
        assert json.loads(request.content)["top_k"] == 5
        return httpx2.Response(200, json={"results": [hit(1, 0.9, "Livro")], "trace_id": None})

    @fake.route("POST", QUERY)
    def query(request: httpx2.Request, m: re.Match[str]) -> httpx2.Response:
        body = json.loads(request.content)
        assert body["stream"] is False
        questions.append(body["question"])
        grounded = body["question"].startswith("Liste") and "documento" in body["question"]
        out = {**DONE, "grounded": grounded, "citations": CITATIONS if grounded else []}
        return httpx2.Response(200, json=out)

    res = signed_in.post("/f/vendas/chat/retry", json={"question": "Quem?"}, headers=FETCH)
    assert res.status_code == 200
    out = res.json()
    assert out["answer"]["grounded"] is True and out["answer"]["citations"] == CITATIONS
    assert out["related"] == []
    assert all("Quem?" in q for q in questions)
    assert any("(documento: Livro)" in q for q in questions)


def test_retry_without_a_grounded_answer_returns_related_chunks(
    signed_in: TestClient, fake: FakeApi, kb: dict[str, Any]
) -> None:
    @fake.route("POST", SEARCH)
    def search(request: httpx2.Request, m: re.Match[str]) -> httpx2.Response:
        hits = [hit(1, 1.0), hit(2, 0.7), hit(3, 0.5), hit(4, 0.95), hit(5, 0.9)]
        return httpx2.Response(200, json={"results": hits, "trace_id": None})

    @fake.route("POST", QUERY)
    def query(request: httpx2.Request, m: re.Match[str]) -> httpx2.Response:
        if "resuma" in json.loads(request.content)["question"]:
            return problem(503, "Provider down.", "unavailable")
        return httpx2.Response(200, json={**DONE, "grounded": False, "citations": []})

    out = signed_in.post("/f/vendas/chat/retry", json={"question": "Quem?"}, headers=FETCH).json()
    assert out["answer"] is None
    # At least 60 % of the best score, at most 3, without the metadata.
    assert [h["chunk_id"] for h in out["related"]] == ["c1", "c2", "c4"]
    assert "metadata" not in out["related"][0]


def test_retry_401_ends_the_session(
    signed_in: TestClient, fake: FakeApi, kb: dict[str, Any]
) -> None:
    fake.keys.clear()
    res = signed_in.post("/f/vendas/chat/retry", json={"question": "Quem?"}, headers=FETCH)
    assert res.status_code == 303 and res.headers["location"] == "/"


# ---------------------------------------------------------------------- scope documents


def test_documents_of_the_scope_menu(
    signed_in: TestClient, fake: FakeApi, kb: dict[str, Any]
) -> None:
    offsets: list[str] = []

    @fake.route("GET", r"/v1/knowledge-bases/([^/]+)/documents")
    def documents(request: httpx2.Request, m: re.Match[str]) -> httpx2.Response:
        offsets.append(request.url.params["offset"])
        docs = [
            {
                "id": "d1",
                "title": "a.pdf",
                "status": "published",
                "metadata": {"chat_file_id": "f1"},
            },
            {"id": "d2", "title": "b.md", "status": None, "metadata": {}},
            {"id": "d3", "title": "c.md", "status": "published", "metadata": {"chat_file_id": 3}},
        ]
        return httpx2.Response(200, json=docs)

    res = signed_in.get("/f/vendas/chat/documents")
    assert res.status_code == 200
    assert res.json() == {
        "documents": [
            {"id": "d1", "title": "a.pdf", "status": "published", "file": "f1"},
            {"id": "d2", "title": "b.md", "status": None, "file": None},
            {"id": "d3", "title": "c.md", "status": "published", "file": None},
        ]
    }
    assert offsets == ["0"]


def test_documents_error_and_401(signed_in: TestClient, fake: FakeApi, kb: dict[str, Any]) -> None:
    @fake.route("GET", r"/v1/knowledge-bases/([^/]+)/documents")
    def documents(request: httpx2.Request, m: re.Match[str]) -> httpx2.Response:
        return problem(403, "Forbidden.", "forbidden")

    res = signed_in.get("/f/vendas/chat/documents")
    assert res.status_code == 403 and "permissão" in res.json()["error"]
    fake.keys.clear()
    res = signed_in.get("/f/vendas/chat/documents")
    assert res.status_code == 303 and res.headers["location"] == "/"

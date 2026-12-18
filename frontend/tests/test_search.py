"""Screen "Buscar trechos": page and search."""

from __future__ import annotations

import json
import re
from typing import Any

import httpx2
import pytest
from conftest import KEY, FakeApi, problem
from fastapi.testclient import TestClient

FETCH = {"X-DocMind": "1"}
SEARCH = r"/v1/knowledge-bases/([^/]+)/search"


@pytest.fixture
def kb(fake: FakeApi) -> dict[str, Any]:
    return fake.add_kb("vendas", "Vendas", document_count=1)


def test_page_renders_the_search(signed_in: TestClient, kb: dict[str, Any]) -> None:
    res = signed_in.get("/f/vendas/search")
    assert res.status_code == 200
    page = res.text
    assert "x-data='searchPage(" in page
    assert "O que você procura?" in page and "Busque um assunto em Vendas…" in page
    assert "Quantidade de trechos" in page and "Ordenação" in page
    assert "historyList(" in page and "Nova busca" in page
    assert 'class="page fill"' in page or "page fill" in page
    assert KEY not in page


def test_search_returns_the_results(
    signed_in: TestClient, fake: FakeApi, kb: dict[str, Any]
) -> None:
    seen: dict[str, Any] = {}

    @fake.route("POST", SEARCH)
    def search(request: httpx2.Request, m: re.Match[str]) -> httpx2.Response:
        seen["auth"] = request.headers["authorization"]
        seen["body"] = json.loads(request.content)
        hits = [
            {
                "rank": 1,
                "score": 0.81,
                "chunk_id": "c1",
                "document_id": "d1",
                "document_title": "Contrato",
                "text": "O prazo de entrega é de 7 dias.",
                "page": 3,
                "section": "Prazos",
                "metadata": {"chat_file_id": "f1"},
            }
        ]
        return httpx2.Response(200, json={"results": hits, "trace_id": "t"})

    res = signed_in.post(
        "/f/vendas/search/run",
        json={"query": " prazo de entrega ", "top_k": 15, "rerank": "on"},
        headers=FETCH,
    )
    assert res.status_code == 200
    assert res.json() == {
        "results": [
            {
                "rank": 1,
                "score": 0.81,
                "chunk_id": "c1",
                "document_id": "d1",
                "document_title": "Contrato",
                "text": "O prazo de entrega é de 7 dias.",
                "page": 3,
                "section": "Prazos",
            }
        ]
    }
    assert seen["body"] == {
        "query": "prazo de entrega",
        "top_k": 15,
        "rerank": True,
        "filters": None,
    }
    assert seen["auth"] == f"Bearer {KEY}" and KEY not in res.text


@pytest.mark.parametrize(("rerank", "expected"), [("auto", None), ("off", False), ("x", None)])
def test_search_order_options(
    signed_in: TestClient, fake: FakeApi, kb: dict[str, Any], rerank: str, expected: Any
) -> None:
    seen: dict[str, Any] = {}

    @fake.route("POST", SEARCH)
    def search(request: httpx2.Request, m: re.Match[str]) -> httpx2.Response:
        seen.update(json.loads(request.content))
        return httpx2.Response(200, json={"results": [], "trace_id": None})

    res = signed_in.post(
        "/f/vendas/search/run", json={"query": "x", "top_k": "abc", "rerank": rerank}, headers=FETCH
    )
    assert res.json() == {"results": []}
    assert seen["rerank"] is expected and seen["top_k"] == 8


def test_search_errors(signed_in: TestClient, fake: FakeApi, kb: dict[str, Any]) -> None:
    @fake.route("POST", SEARCH)
    def search(request: httpx2.Request, m: re.Match[str]) -> httpx2.Response:
        return problem(422, "Unsupported filter.", "invalid_argument")

    res = signed_in.post("/f/vendas/search/run", json={"query": "x"}, headers=FETCH)
    assert res.status_code == 422
    assert res.json() == {"error": "Algum dado não foi aceito: Unsupported filter."}

    res = signed_in.post("/f/vendas/search/run", json={"query": "  "}, headers=FETCH)
    assert res.status_code == 400 and res.json() == {"error": "Escreva o que você procura."}

    fake.down = True
    res = signed_in.post("/f/vendas/search/run", json={"query": "x"}, headers=FETCH)
    assert res.status_code == 502 and "Não foi possível falar" in res.json()["error"]


def test_search_401_ends_the_session(
    signed_in: TestClient, fake: FakeApi, kb: dict[str, Any]
) -> None:
    fake.keys.clear()
    res = signed_in.post("/f/vendas/search/run", json={"query": "x"}, headers=FETCH)
    assert res.status_code == 303 and res.headers["location"] == "/"


def test_search_needs_a_session(client: TestClient) -> None:
    assert client.get("/f/vendas/search").headers["location"] == "/"
    res = client.post("/f/vendas/search/run", json={"query": "x"}, headers=FETCH)
    assert res.status_code == 303 and res.headers["location"] == "/"

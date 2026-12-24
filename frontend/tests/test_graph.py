"""Screen "graph": search and drawing, legend, states, rebuild and job progress."""

from __future__ import annotations

import json
import re
from typing import Any

import httpx2
from conftest import HTMX, KEY, FakeApi, problem
from fastapi.testclient import TestClient

from docmind.routes.graph import (
    color_of,
    description_parts,
    job_failure,
    slot_of,
    weight_text,
)

GRAPH = r"/v1/knowledge-bases/([^/]+)/graph"
GRAPH_ON = {
    "graph": {"enabled": True, "provider": "openrouter", "model": "gpt-x", "mode": "hybrid"},
    "retrieval": {"retrievers": ["dense", "lexical", "graph"]},
}

RESULT = {
    "entities": [
        {"name": "Barba Azul", "type": "pessoa", "description": "Um nobre.<SEP>Um nobre.<SEP>Rico"},
        {"name": "Castelo", "type": "Local", "description": "Onde ele mora."},
        {"name": "Chave", "type": "artefato", "description": ""},
        {"name": "Perrault", "type": "autor", "description": "Escritor."},
    ],
    "relations": [
        {
            "source": "Barba Azul",
            "target": "Castelo",
            "keywords": "mora",
            "description": "Vive no castelo.",
            "weight": 2.5,
        },
        {
            "source": "Barba Azul",
            "target": "Chave",
            "keywords": "",
            "description": "",
            "weight": 1,
        },
        {
            "source": "Perrault",
            "target": "Esposa",
            "keywords": "escreve",
            "description": "",
            "weight": 1,
        },
    ],
    "chunks": [
        {
            "rank": 1,
            "score": 0.9,
            "chunk_id": "c1",
            "document_id": "d1",
            "document_title": "Contos.pdf",
            "text": " Era uma vez " + "x" * 1300,
            "page": 3,
            "section": None,
            "metadata": {},
        }
    ],
    "trace_id": None,
}


def search_route(fake: FakeApi, result: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    seen: list[dict[str, Any]] = []

    @fake.route("POST", GRAPH + "/search")
    def _search(request: httpx2.Request, m: re.Match[str]) -> httpx2.Response:
        seen.append(json.loads(request.content))
        return httpx2.Response(200, json=RESULT if result is None else result)

    return seen


def test_screen_before_a_search(signed_in: TestClient, fake: FakeApi) -> None:
    fake.add_kb("contos", "Contos", config=GRAPH_ON)
    html = signed_in.get("/f/contos/graph").text
    assert "Grafo de conhecimento" in html
    assert "Grafo ligado nesta pasta" in html
    assert "Extração: gpt-x" in html and "Modo hybrid" in html
    assert "O chat usa o grafo nas respostas" in html
    assert "Busque um termo para ver o grafo" in html
    assert "Buscar “Contos”" in html and 'href="/f/contos/graph?q=Contos"' in html
    assert "Remontar o grafo" in html  # the key is an admin
    assert 'hx-select="#graph-results"' in html
    assert "<svg" not in html


def test_search_draws_the_graph(signed_in: TestClient, fake: FakeApi) -> None:
    fake.add_kb("contos", "Contos", config=GRAPH_ON)
    seen = search_route(fake)
    res = signed_in.get("/f/contos/graph", params={"q": " Barba Azul ", "mode": "local"})
    assert res.status_code == 200
    html = res.text
    assert seen == [{"query": "Barba Azul", "mode": "local", "top_k": None}]
    assert "4 entidades, 3 relações e 1 trecho para “Barba Azul”." in html
    # The SVG: 5 nodes (Esposa comes only from a relation) and 3 edges.
    assert 'aria-label="Grafo com 5 entidades e 3 relações"' in html
    assert html.count('class="graph-node"') == 5
    assert html.count("<line ") == 3
    assert 'data-source="Barba Azul" data-target="Castelo"' in html
    assert "<title>Barba Azul → Castelo: mora</title>" in html
    assert 'style="fill: var(--graph-1)"' in html
    assert 'x-data="graphView"' in html
    assert re.search(r'viewBox="0 0 860 [\d.]+"', html)
    # Legend in the order of the palette; the gray types share one item.
    legend = re.search(r'<div class="graph-legend".*?</div>', html, re.S)
    assert legend is not None
    items = re.findall(r"</i>([^<]+)</span>", legend.group(0))
    assert items == ["pessoa", "Local", "artefato", "autor"]
    assert "var(--graph-other)" in legend.group(0)
    # Detail of each node: descriptions without repeats, relations with arrows.
    assert html.count('class="graph-detail"') == 5
    assert '<ul class="graph-desc graph-desc-text"><li>Um nobre.</li><li>Rico</li></ul>' in html
    assert "<b>→ Castelo</b>" in html and "<b>← Barba Azul</b>" in html
    # Tables and chunks.
    assert "Entidades (4)" in html and "Relações (3)" in html
    assert '<td class="num">2,5</td>' in html
    assert "Contos.pdf" in html and "· p. 3" in html
    assert "• Era uma vez" in html and "x" * 1186 + "…</p>" in html
    # The mode chip shows the mode of the search.
    assert 'data-mode="local"' in html and 'data-label="Local"' in html


def test_unknown_mode_uses_the_folder_mode(signed_in: TestClient, fake: FakeApi) -> None:
    fake.add_kb("contos", "Contos", config=GRAPH_ON)
    seen = search_route(fake)
    signed_in.get("/f/contos/graph", params={"q": "x", "mode": "drop table"})
    assert seen == [{"query": "x", "mode": None, "top_k": None}]


def test_empty_result(signed_in: TestClient, fake: FakeApi) -> None:
    fake.add_kb("contos", "Contos", config=GRAPH_ON)
    search_route(fake, {"entities": [], "relations": [], "chunks": [], "trace_id": None})
    html = signed_in.get("/f/contos/graph", params={"q": "Nada"}).text
    assert "0 entidades, 0 relações e 0 trechos para “Nada”." in html
    assert "O grafo não tem entidades sobre “Nada”." in html
    assert "<svg" not in html and "Entidades (" not in html


def test_graph_disabled_in_the_folder(signed_in: TestClient, fake: FakeApi) -> None:
    fake.add_kb("contos", "Contos")

    @fake.route("POST", GRAPH + "/search")
    def _off(request: httpx2.Request, m: re.Match[str]) -> httpx2.Response:
        return problem(422, "The knowledge graph is not enabled for the base.")

    html = signed_in.get("/f/contos/graph").text
    assert "O grafo está desligado nesta pasta." in html
    assert "Busque um termo" not in html and "Remontar o grafo" not in html
    html = signed_in.get("/f/contos/graph", params={"q": "x"}).text
    assert "Esta pasta não usa o grafo de conhecimento." in html
    assert "data-graph-result" in html


def test_graph_not_configured_on_the_server(signed_in: TestClient, fake: FakeApi) -> None:
    fake.add_kb("contos", "Contos", config=GRAPH_ON)

    @fake.route("POST", GRAPH + "/search")
    def _off(request: httpx2.Request, m: re.Match[str]) -> httpx2.Response:
        return problem(422, "The knowledge graph is not configured on this server.")

    html = signed_in.get("/f/contos/graph", params={"q": "x"}).text
    assert "VLADE_GRAPH__DATABASE_URL" in html


def test_search_with_revoked_key_ends_the_session(signed_in: TestClient, fake: FakeApi) -> None:
    fake.add_kb("contos", "Contos", config=GRAPH_ON)

    @fake.route("POST", GRAPH + "/search")
    def _revoked(request: httpx2.Request, m: re.Match[str]) -> httpx2.Response:
        return problem(401, "Invalid API key.")

    res = signed_in.get("/f/contos/graph", params={"q": "x"})
    assert res.status_code == 303 and res.headers["location"] == "/"


def test_server_down(signed_in: TestClient, fake: FakeApi) -> None:
    fake.add_kb("contos", "Contos", config=GRAPH_ON)
    fake.down = True
    html = signed_in.get("/f/contos/graph").text
    assert "Não foi possível abrir o grafo" in html


# ---------------------------------------------------------------------- rebuild


def reindex_route(fake: FakeApi) -> list[bool]:
    calls: list[bool] = []

    @fake.route("POST", GRAPH + "/reindex")
    def _reindex(request: httpx2.Request, m: re.Match[str]) -> httpx2.Response:
        roles = fake.keys[request.headers["authorization"].removeprefix("Bearer ")]
        if "admin" not in roles:
            return problem(403, "Forbidden.")
        confirm = request.url.params.get("confirm") == "true"
        calls.append(confirm)
        return httpx2.Response(
            200,
            json={
                "executed": confirm,
                "documents": 3,
                "jobs": 3 if confirm else 0,
                "job_ids": ["11111111-aaaa", "22222222-bbbb", "33333333-cccc"] if confirm else [],
            },
        )

    return calls


def test_reindex_preview_and_confirm(signed_in: TestClient, fake: FakeApi) -> None:
    fake.add_kb("contos", "Contos", config=GRAPH_ON)
    calls = reindex_route(fake)
    html = signed_in.get("/f/contos/graph/reindex", headers=HTMX).text
    assert "Remontar o grafo?" in html
    assert "extrair de novo o grafo de 3 documentos" in html
    assert 'hx-post="/f/contos/graph/reindex"' in html
    assert calls == [False]
    res = signed_in.post("/f/contos/graph/reindex", headers=HTMX)
    assert res.status_code == 204
    assert calls == [False, True]
    events = json.loads(res.headers["hx-trigger"])
    assert "closeModal" in events
    assert events["graph-reindex"] == {
        "slug": "contos",
        "ids": ["11111111-aaaa", "22222222-bbbb", "33333333-cccc"],
    }
    assert events["toast"] == {"kind": "success", "text": "Remontagem iniciada: 3 tarefas criadas."}


def test_reindex_with_no_documents_disables_the_button(
    signed_in: TestClient, fake: FakeApi
) -> None:
    fake.add_kb("contos", "Contos", config=GRAPH_ON)

    @fake.route("POST", GRAPH + "/reindex")
    def _none(request: httpx2.Request, m: re.Match[str]) -> httpx2.Response:
        return httpx2.Response(200, json={"executed": False, "documents": 0, "jobs": 0})

    html = signed_in.get("/f/contos/graph/reindex", headers=HTMX).text
    assert "0 documentos" in html
    assert re.search(r'form="graph-reindex-form" disabled', html)


def test_reindex_is_for_admins(client: TestClient, fake: FakeApi) -> None:
    fake.keys = {KEY: ["writer"]}
    fake.add_kb("contos", "Contos", config=GRAPH_ON)
    calls = reindex_route(fake)
    assert client.post("/connect", data={"api_key": KEY}, headers=HTMX).status_code == 204
    assert "Remontar o grafo" not in client.get("/f/contos/graph").text
    res = client.get("/f/contos/graph/reindex", headers=HTMX)
    assert res.status_code == 400
    assert "não tem permissão" in res.text
    res = client.post("/f/contos/graph/reindex", headers=HTMX)
    assert res.status_code == 400 and "não tem permissão" in res.text
    assert calls == []


def test_reindex_with_revoked_key(signed_in: TestClient, fake: FakeApi) -> None:
    fake.add_kb("contos", "Contos", config=GRAPH_ON)

    @fake.route("POST", GRAPH + "/reindex")
    def _revoked(request: httpx2.Request, m: re.Match[str]) -> httpx2.Response:
        return problem(401, "Invalid API key.")

    res = signed_in.post("/f/contos/graph/reindex", headers=HTMX)
    assert res.headers["hx-redirect"] == "/"


# ---------------------------------------------------------------------- turn the graph on

GRAPH_OFF_CHAT = {
    "graph": {"enabled": True, "provider": "openrouter", "model": "gpt-x", "mode": "hybrid"},
    "retrieval": {"retrievers": ["dense", "lexical"]},
}


def enable_route(fake: FakeApi) -> list[tuple[bool, dict[str, Any]]]:
    calls: list[tuple[bool, dict[str, Any]]] = []

    @fake.route("POST", GRAPH + "/enable")
    def _enable(request: httpx2.Request, m: re.Match[str]) -> httpx2.Response:
        roles = fake.keys[request.headers["authorization"].removeprefix("Bearer ")]
        if "admin" not in roles:
            return problem(403, "Forbidden.")
        confirm = request.url.params.get("confirm") == "true"
        body = json.loads(request.content)
        calls.append((confirm, body))
        build = body.get("build") is not False
        return httpx2.Response(
            200,
            json={
                "executed": confirm,
                "changed": True,
                "knowledge_base": m.group(1),
                "graph": {"enabled": True, "model": body.get("model") or "gpt-x"},
                "retrievers": ["dense", "lexical", "graph"],
                "in_chat": True,
                "documents": 2,
                "chunks": 14,
                "build": build,
                "jobs": 2 if confirm and build else 0,
                "job_ids": ["11111111-aaaa", "22222222-bbbb"] if confirm and build else [],
            },
        )

    return calls


def test_graph_off_offers_to_turn_it_on(signed_in: TestClient, fake: FakeApi) -> None:
    fake.add_kb("contos", "Contos")
    html = signed_in.get("/f/contos/graph").text
    assert 'hx-get="/f/contos/graph/enable"' in html and "Ligar o grafo" in html
    assert "crie uma pasta com o grafo" not in html


def test_enable_form_shows_the_cost(signed_in: TestClient, fake: FakeApi) -> None:
    fake.add_kb("contos", "Contos")
    calls = enable_route(fake)
    # Without DOCMIND_GRAPH_MODEL and without a model in the folder, there is no preview.
    html = signed_in.get("/f/contos/graph/enable", headers=HTMX).text
    assert "Ligar o grafo nesta pasta?" in html and calls == []
    assert 'name="model"' in html and 'name="in_chat" value="1" checked' in html
    # With the model of the folder, the modal shows the documents and the chunks.
    fake.kbs[0]["config"] = {"graph": {"enabled": False, "provider": "openrouter", "model": "m1"}}
    html = signed_in.get("/f/contos/graph/enable", headers=HTMX).text
    assert "extrair o grafo de 2 documentos" in html and "14 trechos" in html
    assert 'value="m1"' in html
    assert calls == [(False, {"provider": "openrouter", "model": "m1", "use_in_chat": True})]


def test_enable_confirm_goes_back_with_the_jobs(signed_in: TestClient, fake: FakeApi) -> None:
    fake.add_kb("contos", "Contos")
    calls = enable_route(fake)
    res = signed_in.post(
        "/f/contos/graph/enable",
        data={"provider": "openrouter", "model": "m1", "tokens": "8192", "in_chat": "1"},
        headers=HTMX,
    )
    assert res.status_code == 204
    assert res.headers["hx-redirect"] == "/f/contos/graph?jobs=11111111-aaaa,22222222-bbbb"
    assert calls == [
        (
            True,
            {
                "provider": "openrouter",
                "model": "m1",
                "use_in_chat": True,
                "max_output_tokens": 8192,
            },
        )
    ]
    # The screen hands the jobs to graph.js, which follows them like a rebuild.
    html = signed_in.get("/f/contos/graph", params={"jobs": "11111111-aaaa,bad id,22222222-bbbb"})
    assert 'data-started="11111111-aaaa,22222222-bbbb"' in html.text


def test_enable_checks_the_fields(signed_in: TestClient, fake: FakeApi) -> None:
    fake.add_kb("contos", "Contos")
    calls = enable_route(fake)
    res = signed_in.post("/f/contos/graph/enable", data={"provider": "openrouter"}, headers=HTMX)
    assert res.status_code == 400 and "modelo de extração" in res.text
    res = signed_in.post(
        "/f/contos/graph/enable",
        data={"provider": "openrouter", "model": "m1", "tokens": "99999"},
        headers=HTMX,
    )
    assert res.status_code == 400 and "32.768" in res.text
    assert calls == []


def test_enable_is_for_admins(client: TestClient, fake: FakeApi) -> None:
    fake.keys = {KEY: ["writer"]}
    fake.add_kb("contos", "Contos")
    calls = enable_route(fake)
    assert client.post("/connect", data={"api_key": KEY}, headers=HTMX).status_code == 204
    html = client.get("/f/contos/graph").text
    assert "Ligar o grafo" not in html and "Peça a um administrador" in html
    res = client.post("/f/contos/graph/enable", data={"provider": "p", "model": "m"}, headers=HTMX)
    assert res.status_code == 400 and "não tem permissão" in res.text
    assert calls == []  # the API refused it before any change


def test_use_the_graph_in_the_chat(signed_in: TestClient, fake: FakeApi) -> None:
    fake.add_kb("contos", "Contos", config=GRAPH_OFF_CHAT)
    calls = enable_route(fake)
    html = signed_in.get("/f/contos/graph").text
    assert "falta o retriever graph" in html and 'hx-post="/f/contos/graph/chat"' in html
    res = signed_in.post("/f/contos/graph/chat", headers=HTMX)
    assert res.status_code == 204 and res.headers["hx-redirect"] == "/f/contos/graph"
    assert calls == [(True, {"use_in_chat": True, "build": False})]
    fake.kbs[0]["config"] = GRAPH_ON
    assert 'hx-post="/f/contos/graph/chat"' not in signed_in.get("/f/contos/graph").text


# ---------------------------------------------------------------------- jobs


def jobs_route(fake: FakeApi, jobs: dict[str, dict[str, Any]]) -> None:
    @fake.route("GET", r"/v1/jobs/([^/]+)")
    def _job(request: httpx2.Request, m: re.Match[str]) -> httpx2.Response:
        job = jobs.get(m.group(1))
        return httpx2.Response(200, json=job) if job else problem(404, "Job not found.")

    @fake.route("GET", r"/v1/knowledge-bases/([^/]+)/documents/([^/]+)")
    def _doc(request: httpx2.Request, m: re.Match[str]) -> httpx2.Response:
        return httpx2.Response(200, json={"id": m.group(2), "title": "Contos.pdf"})


def job(status: str, **extra: Any) -> dict[str, Any]:
    return {"status": status, "input": {"document_id": "d1"}, "steps": [], "error": None, **extra}


def test_jobs_progress_polls_while_running(signed_in: TestClient, fake: FakeApi) -> None:
    fake.add_kb("contos", "Contos", config=GRAPH_ON)
    failed = job(
        "failed",
        error={
            "step": "graph_index",
            "code": "unavailable",
            "message": "openrouter returned HTTP 402: no credits",
        },
    )
    jobs_route(
        fake,
        {"11111111-a": job("succeeded"), "22222222-b": job("running"), "33333333-c": failed},
    )
    res = signed_in.post(
        "/f/contos/graph/jobs",
        data={"ids": "11111111-a,22222222-b,33333333-c,44444444-d,../x", "kind": "reindex"},
        headers=HTMX,
    )
    html = res.text
    assert "Remontagem do grafo: 1 de 4 documentos prontos</b>" in html
    assert ", 1 em processamento, 1 com falha, 1 sem informação." in html
    assert 'hx-trigger="every 5s"' in html
    assert "<b>Contos.pdf:</b>" in html
    assert "parou na etapa de extração do grafo de conhecimento" in html
    assert "está sem saldo (HTTP 402)" in html
    assert "Detalhe técnico: unavailable: openrouter returned HTTP 402" in html
    assert "Fechar o andamento" not in html  # only when nothing runs
    assert ("GET", "/v1/jobs/../x") not in fake.calls


def test_jobs_done_can_be_dismissed(signed_in: TestClient, fake: FakeApi) -> None:
    fake.add_kb("contos", "Contos", config=GRAPH_ON)
    jobs_route(fake, {"11111111-a": job("succeeded")})
    html = signed_in.post("/f/contos/graph/jobs", data={"ids": "11111111-a"}, headers=HTMX).text
    assert "1 de 1 documento pronto</b>." in html
    assert 'hx-trigger="refresh"' in html and "Fechar o andamento" in html


def test_upload_jobs_use_the_file_titles(signed_in: TestClient, fake: FakeApi) -> None:
    fake.add_kb("contos", "Contos", config=GRAPH_ON)
    jobs_route(fake, {"11111111-a": job("cancelled")})
    html = signed_in.post(
        "/f/contos/graph/jobs",
        data={"ids": "11111111-a", "titles": json.dumps(["Meu arquivo"]), "kind": "upload"},
        headers=HTMX,
    ).text
    assert "Grafo: 0 de 1 arquivo pronto</b>, 1 com falha." in html
    assert "<b>Meu arquivo:</b> O processamento foi cancelado." in html
    assert "Fechar o andamento" in html  # nothing runs: the upload panel can close too


def test_no_jobs_gives_an_empty_answer(signed_in: TestClient, fake: FakeApi) -> None:
    fake.add_kb("contos", "Contos", config=GRAPH_ON)
    res = signed_in.post("/f/contos/graph/jobs", data={"ids": ""}, headers=HTMX)
    assert res.status_code == 200 and res.text == ""


# ---------------------------------------------------------------------- helpers


def test_colors_follow_the_type() -> None:
    assert slot_of("Organização") == 3 and slot_of("ORGANIZATION") == 3
    assert color_of("Evento") == "var(--graph-8)"
    assert color_of("autor") == color_of("") == "var(--graph-other)"


def test_description_parts() -> None:
    assert description_parts(" a <SEP>b<SEP> a<SEP><SEP>") == ["a", "b"]
    assert description_parts("") == []


def test_weight_text() -> None:
    assert weight_text(2.5) == "2,5"
    assert weight_text(2.0) == "2"
    assert weight_text(1234.567) == "1.234,57"
    assert weight_text(0.1) == "0,1"


def test_job_failure_messages() -> None:
    assert job_failure(job("succeeded")) is None
    assert job_failure(job("running")) is None
    step_error = job(
        "failed", steps=[{"error": {"code": "invalid_argument", "message": "Document has no text"}}]
    )
    out = job_failure(step_error)
    assert out is not None and "precisa de OCR" in out["message"]
    out = job_failure(
        job("failed", error={"code": "unavailable", "message": "ollama is unreachable"})
    )
    assert out is not None and "Inicie o Ollama" in out["message"]
    out = job_failure(job("failed", error={"code": "weird"}))
    assert out is not None and out["technical"] is None and "logs da API" in out["message"]

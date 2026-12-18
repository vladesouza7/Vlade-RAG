"""Screen "docs": list, statuses, upload, job polling, viewer, delete and roles."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any

import httpx2
import pytest
from conftest import HTMX, FakeApi, problem
from fastapi.testclient import TestClient

from docmind.routes import docs
from docmind.routes.docs import doc_state, file_kind, job_failure, summary

D1 = "11111111-1111-4111-8111-111111111111"
D2 = "22222222-2222-4222-8222-222222222222"
D3 = "33333333-3333-4333-8333-333333333333"
J1 = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa"
FETCH = {"X-DocMind": "1"}
KB = r"/v1/knowledge-bases/([^/]+)"


def doc(doc_id: str, title: str, status: str | None = "published", **extra: Any) -> dict:
    return {
        "id": doc_id,
        "title": title,
        "mime_type": "application/pdf",
        "source_type": "upload",
        "source_uri": None,
        "external_id": None,
        "metadata": {},
        "version": 1,
        "status": status,
        "created_at": "2026-12-03T14:05:00Z",
        "updated_at": "2026-12-03T14:06:00Z",
        **extra,
    }


def job(job_id: str, status: str, **extra: Any) -> dict:
    return {
        "id": job_id,
        "kind": "ingest",
        "status": status,
        "knowledge_base_id": "kb-vendas",
        "input": {},
        "result": None,
        "error": None,
        "attempt": 1,
        "steps": [],
        "created_at": None,
        "started_at": None,
        "finished_at": None,
        **extra,
    }


@dataclass
class DocsApi:
    """Document and job routes of the fake API, with what they received."""

    fake: FakeApi
    jobs: dict[str, dict] = field(default_factory=dict)
    uploads: list[dict[str, Any]] = field(default_factory=list)
    fail: dict[str, httpx2.Response] = field(default_factory=dict)

    def docs(self, slug: str) -> list[dict]:
        return self.fake.documents.setdefault(slug, [])

    def find(self, slug: str, doc_id: str) -> dict | None:
        return next((d for d in self.docs(slug) if d["id"] == doc_id), None)


@pytest.fixture
def api(fake: FakeApi) -> DocsApi:
    state = DocsApi(fake)
    fake.add_kb("vendas", "Vendas")

    @fake.route("GET", KB + "/documents")
    def list_docs(request: httpx2.Request, m: re.Match[str]) -> httpx2.Response:
        if "list" in state.fail:
            return state.fail["list"]
        offset = int(request.url.params.get("offset", 0))
        limit = int(request.url.params.get("limit", 50))
        return httpx2.Response(200, json=state.docs(m.group(1))[offset : offset + limit])

    @fake.route("POST", KB + "/documents")
    def upload(request: httpx2.Request, m: re.Match[str]) -> httpx2.Response:
        if "upload" in state.fail:
            return state.fail["upload"]
        body = request.content.decode("latin-1")
        filename = re.search(r'filename="([^"]+)"', body).group(1)
        meta = re.search(r'name="metadata"\r\n\r\n(.*?)\r\n', body).group(1)
        state.uploads.append({"filename": filename, "metadata": json.loads(meta), "body": body})
        new = doc(D3, filename, "indexing")
        state.docs(m.group(1)).insert(0, new)
        state.jobs[J1] = job(J1, "pending")
        return httpx2.Response(
            202, json={"job": state.jobs[J1], "document_id": D3, "skipped": False}
        )

    @fake.route("GET", KB + "/documents/([^/]+)")
    def get_doc(request: httpx2.Request, m: re.Match[str]) -> httpx2.Response:
        if "get" in state.fail:
            return state.fail["get"]
        found = state.find(m.group(1), m.group(2))
        if found is None:
            return problem(404, "Document not found.")
        out = dict(found)
        if request.url.params.get("include_text") == "true":
            out.setdefault("text", "Texto lido do arquivo.")
            out.setdefault("truncated", False)
        return httpx2.Response(200, json=out)

    @fake.route("DELETE", KB + "/documents/([^/]+)")
    def delete_doc(request: httpx2.Request, m: re.Match[str]) -> httpx2.Response:
        if "delete" in state.fail:
            return state.fail["delete"]
        found = state.find(m.group(1), m.group(2))
        if found is None:
            return problem(404, "Document not found.")
        confirm = request.url.params.get("confirm") == "true"
        if confirm:
            state.docs(m.group(1)).remove(found)
        return httpx2.Response(
            200,
            json={
                "executed": confirm,
                "document_id": found["id"],
                "will_delete": {"versions": 1, "chunks": 12, "embeddings": 12, "stored_objects": 1},
            },
        )

    @fake.route("GET", r"/v1/jobs/([^/]+)")
    def get_job(request: httpx2.Request, m: re.Match[str]) -> httpx2.Response:
        found = state.jobs.get(m.group(1))
        return httpx2.Response(200, json=found) if found else problem(404, "Job not found.")

    return state


def connect(client: TestClient, fake: FakeApi, roles: list[str]) -> TestClient:
    key = f"key-{'-'.join(roles)}-000000"
    fake.keys[key] = roles
    res = client.post("/connect", data={"api_key": key}, headers=HTMX)
    assert res.status_code == 204
    return client


# ---------------------------------------------------------------------- helpers


def test_file_kind() -> None:
    assert file_kind("relatorio.PDF") == {"icon": "file-text", "cls": "pdf", "label": "PDF"}
    assert file_kind("a.docx")["label"] == "Documento"
    assert file_kind("a.csv")["cls"] == "sheet"
    assert file_kind("a.md")["icon"] == "file-code"
    assert file_kind("pagina.html")["label"] == "Página web"
    assert file_kind("dados.parquet")["label"] == "PARQUET"
    assert file_kind("Política de devolução", "text/markdown")["label"] == "Markdown"
    assert file_kind("Sem extensão")["label"] == "Arquivo"


def test_job_failure_messages() -> None:
    assert job_failure(job(J1, "running")) is None
    assert job_failure(job(J1, "cancelled"))["message"].startswith("O processamento foi cancelado")
    out = job_failure(
        job(
            J1,
            "failed",
            error={
                "step": "embed",
                "code": "unavailable",
                "message": "openrouter returned HTTP 402: no credits",
            },
        )
    )
    assert out["message"] == (
        "O processamento parou na etapa de geração dos vetores (embeddings). A conta do provedor "
        "openrouter está sem saldo (HTTP 402). Adicione créditos e envie o arquivo de novo."
    )
    assert out["technical"] == "unavailable: openrouter returned HTTP 402: no credits"
    from_step = job_failure(
        job(
            J1,
            "failed",
            steps=[
                {"name": "extract", "error": {"code": "invalid_argument", "message": "No text"}}
            ],
        )
    )
    assert "PDF digitalizado" in from_step["message"]
    ollama = job_failure(
        job(J1, "failed", error={"code": "unavailable", "message": "ollama is unreachable: x"})
    )
    assert "Inicie o Ollama" in ollama["message"]
    plain = job_failure(job(J1, "failed"))
    assert plain["message"].endswith("Veja os logs da API.") and plain["technical"] is None


def test_doc_state() -> None:
    assert doc_state(doc(D1, "a", "published"), job(J1, "running")) == ("succeeded", None)
    assert doc_state(doc(D1, "a", "indexing"), job(J1, "pending")) == ("pending", None)
    assert doc_state(doc(D1, "a", "indexing"), job(J1, "running")) == ("running", None)
    assert doc_state(doc(D1, "a", "indexing")) == ("running", None)
    assert doc_state(doc(D1, "a", "failed")) == ("failed", None)
    state, failure = doc_state(doc(D1, "a", "indexing"), job(J1, "cancelled"))
    assert state == "cancelled" and failure is not None


def test_summary() -> None:
    assert summary([]) == "Nenhum arquivo ainda"
    rows = [{"state": "succeeded"}, {"state": "running"}, {"state": "pending"}]
    assert summary(rows) == "3 arquivos · 1 pronto · 2 em leitura"
    assert summary([{"state": "succeeded"}]) == "1 arquivo · 1 pronto"


# ---------------------------------------------------------------------- page


def test_page_lists_documents_with_status(signed_in: TestClient, api: DocsApi) -> None:
    api.docs("vendas").extend(
        [
            doc(D1, "contrato.pdf", "published"),
            doc(D2, "planilha.xlsx", "indexing", mime_type="application/vnd.ms-excel"),
            doc(D3, "notas.md", "failed", mime_type="text/markdown"),
        ]
    )
    res = signed_in.get("/f/vendas/docs")
    assert res.status_code == 200
    text = res.text
    assert "<h1>Documentos</h1>" in text
    assert "3 arquivos · 1 pronto · 1 em leitura" in text
    assert "contrato.pdf" in text and "planilha.xlsx" in text and "notas.md" in text
    assert "file-text" in text and "file-spreadsheet" in text and "file-code" in text
    assert "Pronto" in text and "Lendo…" in text and "Falhou" in text
    # Only the row in progress polls.
    assert text.count('hx-trigger="every 2s"') == 1
    assert f'hx-get="/f/vendas/docs/{D2}/row?poll=1"' in text
    # Filters with counts, the search pill (hidden: 3 files or fewer), upload and delete.
    assert "Todos" in text and "Não prontos" in text and "Prontos" in text
    assert 'placeholder="Procurar arquivo"' in text
    assert "Enviar arquivos" in text and "dropline" in text
    assert f'hx-get="/f/vendas/docs/{D1}/delete"' in text
    assert "Documento OKF" in text and "/f/vendas/docs/okf-example.md" in text
    assert "docsPage(" in text and "docRow(" in text
    # The JSON of the Alpine components is in single-quoted attributes, escaped by tojson.
    assert "x-data='docRow({" in text


def test_names_with_quotes_do_not_break_the_attributes(signed_in: TestClient, api: DocsApi) -> None:
    api.docs("vendas").append(doc(D1, 'O\'Brien <b>"x"</b>.pdf'))
    text = signed_in.get("/f/vendas/docs").text
    assert '<b>"x"</b>' not in text and "&lt;b&gt;" in text
    assert "O\\u0027Brien" in text  # inside x-data='...'


def test_empty_folder(signed_in: TestClient, api: DocsApi) -> None:
    text = signed_in.get("/f/vendas/docs").text
    assert "Nenhum arquivo ainda" in text
    assert 'class="doc-list"' not in text
    assert "Arraste arquivos para cá ou clique para escolher" in text


def test_list_error_shows_an_alert(signed_in: TestClient, api: DocsApi) -> None:
    api.fail["list"] = problem(500, "Boom.")
    res = signed_in.get("/f/vendas/docs")
    assert res.status_code == 200
    assert "Não foi possível carregar a lista de documentos." in res.text
    assert "O servidor não respondeu como esperado" in res.text


def test_page_of_a_missing_folder(signed_in: TestClient, api: DocsApi) -> None:
    res = signed_in.get("/f/nada/docs")
    assert res.status_code == 303 and res.headers["location"] == "/"


def test_revoked_key_ends_the_session(signed_in: TestClient, api: DocsApi, fake: FakeApi) -> None:
    fake.keys.clear()
    res = signed_in.get("/f/vendas/docs")
    assert res.status_code == 303 and res.headers["location"] == "/"


def test_reader_sees_no_upload_and_no_delete(
    client: TestClient, fake: FakeApi, api: DocsApi
) -> None:
    api.docs("vendas").append(doc(D1, "a.pdf"))
    text = connect(client, fake, ["reader"]).get("/f/vendas/docs").text
    assert "Esta chave só lê os documentos." in text
    assert "Enviar arquivos" not in text and 'class="dropline"' not in text
    assert "/delete" not in text.split('id="doc-list"')[1]
    assert "Renomear" in text  # names live in the browser


def test_writer_uploads_but_does_not_delete(
    client: TestClient, fake: FakeApi, api: DocsApi
) -> None:
    api.docs("vendas").append(doc(D1, "a.pdf"))
    text = connect(client, fake, ["writer"]).get("/f/vendas/docs").text
    assert "Enviar arquivos" in text
    assert f"/docs/{D1}/delete" not in text


def test_list_fragment(signed_in: TestClient, api: DocsApi) -> None:
    api.docs("vendas").append(doc(D1, "a.pdf"))
    res = signed_in.get("/f/vendas/docs/list", headers=HTMX)
    assert res.status_code == 200
    assert f'id="doc-{D1}"' in res.text and "<html" not in res.text


def test_okf_example_download(signed_in: TestClient) -> None:
    res = signed_in.get("/f/vendas/docs/okf-example.md")
    assert res.status_code == 200
    assert res.headers["content-disposition"] == 'attachment; filename="exemplo-okf.md"'
    assert res.text.startswith("---\ntype: concept\ntitle: Política de devolução")


# ---------------------------------------------------------------------- upload


def test_upload_sends_the_file_and_the_file_key(signed_in: TestClient, api: DocsApi) -> None:
    res = signed_in.post(
        "/f/vendas/docs/upload",
        files={"file": ("relatório.md", b"# Oi\n", "text/markdown")},
        headers=FETCH,
    )
    assert res.status_code == 200, res.text
    assert res.json() == {"document_id": D3, "job_id": J1, "status": "pending", "skipped": False}
    sent = api.uploads[0]
    assert sent["filename"] == "relatório.md".encode().decode("latin-1")
    assert re.fullmatch(r"[0-9a-f]{32}", sent["metadata"]["chat_file_id"])
    assert "# Oi" in sent["body"]


def test_upload_over_the_limit_is_refused(
    signed_in: TestClient, api: DocsApi, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(docs, "MAX_UPLOAD", 10)
    res = signed_in.post(
        "/f/vendas/docs/upload", files={"file": ("big.txt", b"x" * 11, "text/plain")}, headers=FETCH
    )
    assert res.status_code == 413
    assert res.json() == {"error": "O arquivo é grande demais (limite de 50 MB)."}
    assert api.uploads == []


def test_upload_errors_are_friendly(signed_in: TestClient, api: DocsApi) -> None:
    api.fail["upload"] = problem(422, "No parser is configured for application/zip.")
    res = signed_in.post(
        "/f/vendas/docs/upload", files={"file": ("a.zip", b"PK", "application/zip")}, headers=FETCH
    )
    assert res.status_code == 422
    assert "O servidor não lê este tipo de arquivo" in res.json()["error"]

    api.fail["upload"] = problem(403, "Forbidden.")
    res = signed_in.post(
        "/f/vendas/docs/upload", files={"file": ("a.md", b"x", "text/markdown")}, headers=FETCH
    )
    assert res.json()["error"] == "Sua chave de acesso não tem permissão para esta ação."


def test_upload_without_a_file(signed_in: TestClient, api: DocsApi) -> None:
    res = signed_in.post("/f/vendas/docs/upload", data={}, headers=FETCH)
    assert res.status_code == 400 and "Escolha um arquivo" in res.json()["error"]


def test_upload_needs_the_csrf_header(signed_in: TestClient, api: DocsApi) -> None:
    res = signed_in.post(
        "/f/vendas/docs/upload",
        files={"file": ("a.md", b"x", "text/markdown")},
        headers={"Origin": "http://evil.test", "Sec-Fetch-Site": "cross-site"},
    )
    assert res.status_code == 403 and api.uploads == []


def test_upload_with_a_revoked_key_ends_the_session(
    signed_in: TestClient, api: DocsApi, fake: FakeApi
) -> None:
    fake.keys.clear()
    res = signed_in.post(
        "/f/vendas/docs/upload", files={"file": ("a.md", b"x", "text/markdown")}, headers=FETCH
    )
    assert res.status_code == 303 and res.headers["location"] == "/"


# ---------------------------------------------------------------------- job polling


def test_row_in_progress_keeps_polling(signed_in: TestClient, api: DocsApi) -> None:
    api.docs("vendas").append(doc(D1, "a.pdf", "indexing"))
    api.jobs[J1] = job(J1, "pending")
    res = signed_in.get(f"/f/vendas/docs/{D1}/row?poll=1&job={J1}", headers=HTMX)
    assert res.status_code == 200
    assert "Na fila" in res.text
    assert 'hx-trigger="every 2s"' in res.text
    assert f"row?poll=1&amp;job={J1}" in res.text  # the job goes on in the next polls
    assert "hx-trigger" not in res.headers


def test_row_stops_polling_when_ready(signed_in: TestClient, api: DocsApi) -> None:
    api.docs("vendas").append(doc(D1, "a.pdf", "published"))
    api.jobs[J1] = job(J1, "succeeded")
    res = signed_in.get(f"/f/vendas/docs/{D1}/row?poll=1&job={J1}", headers=HTMX)
    assert (
        "Pronto" in res.text
        and "every 2s" not in res.text
        and 'hx-get="/f/vendas/docs/' + D1 + "/row" not in res.text
    )
    assert json.loads(res.headers["hx-trigger"]) == {
        "docs-done": {"id": D1, "title": "a.pdf", "ok": True}
    }


def test_row_gives_the_graph_job_to_the_browser(signed_in: TestClient, api: DocsApi) -> None:
    api.docs("vendas").append(doc(D1, "a.pdf", "published"))
    api.jobs[J1] = job(J1, "succeeded", result={"graph_job_id": "g-123"})
    res = signed_in.get(f"/f/vendas/docs/{D1}/row?poll=1&job={J1}", headers=HTMX)
    assert "&#34;graphJob&#34;: &#34;g-123&#34;" in res.text or '"graphJob": "g-123"' in res.text


def test_row_explains_a_failed_job(signed_in: TestClient, api: DocsApi) -> None:
    api.docs("vendas").append(doc(D1, "a.pdf", "indexing"))
    api.jobs[J1] = job(
        J1,
        "failed",
        error={"step": "embed", "code": "rate_limited", "message": "too many requests"},
    )
    res = signed_in.get(f"/f/vendas/docs/{D1}/row?poll=1&job={J1}", headers=HTMX)
    assert "Falhou" in res.text and "every 2s" not in res.text
    assert "O processamento parou na etapa de geração dos vetores (embeddings)." in res.text
    assert "Detalhe técnico: rate_limited: too many requests" in res.text
    assert json.loads(res.headers["hx-trigger"])["docs-done"]["ok"] is False


def test_row_without_a_job_uses_the_document_status(signed_in: TestClient, api: DocsApi) -> None:
    api.docs("vendas").append(doc(D1, "a.pdf", "indexing"))
    res = signed_in.get(f"/f/vendas/docs/{D1}/row?poll=1&job=not-a-uuid", headers=HTMX)
    assert "Lendo…" in res.text and 'hx-trigger="every 2s"' in res.text
    assert not any(path.startswith("/v1/jobs") for _, path in api.fake.calls)


def test_row_refresh_of_a_failure_shows_no_toast(signed_in: TestClient, api: DocsApi) -> None:
    api.docs("vendas").append(doc(D1, "a.pdf", "failed"))
    api.jobs[J1] = job(J1, "failed", error={"code": "conflict", "message": "changed"})
    res = signed_in.get(f"/f/vendas/docs/{D1}/row?job={J1}", headers=HTMX)
    assert "A pasta mudou durante o processamento." in res.text
    assert "hx-trigger" not in res.headers


def test_row_of_a_deleted_document(signed_in: TestClient, api: DocsApi) -> None:
    res = signed_in.get(f"/f/vendas/docs/{D1}/row?poll=1", headers=HTMX)
    assert res.status_code == 204
    assert json.loads(res.headers["hx-trigger"]) == {"docs-deleted": {"id": D1}}


def test_row_keeps_polling_after_a_passing_error(signed_in: TestClient, api: DocsApi) -> None:
    api.fail["get"] = problem(503, "Down.")
    res = signed_in.get(f"/f/vendas/docs/{D1}/row?poll=1", headers=HTMX)
    assert res.status_code == 204 and "hx-trigger" not in res.headers


def test_row_hides_delete_for_a_writer(client: TestClient, fake: FakeApi, api: DocsApi) -> None:
    api.docs("vendas").append(doc(D1, "a.pdf", "indexing"))
    connect(client, fake, ["writer"])
    res = client.get(f"/f/vendas/docs/{D1}/row?poll=1", headers=HTMX)
    assert "Lendo…" in res.text and "/delete" not in res.text


def test_invalid_document_id(signed_in: TestClient, api: DocsApi) -> None:
    assert signed_in.get("/f/vendas/docs/../row", headers=HTMX).status_code == 404
    assert signed_in.get("/f/vendas/docs/nope/row", headers=HTMX).status_code == 404
    assert signed_in.get("/f/vendas/docs/nope", headers=HTMX).status_code == 404


# ---------------------------------------------------------------------- viewer


def test_view_shows_the_text_and_the_data(signed_in: TestClient, api: DocsApi) -> None:
    api.docs("vendas").append(
        doc(
            D1,
            "contrato.pdf",
            external_id="C-42",
            metadata={"chat_file_id": "abc"},
            text="Cláusula 1: <prazo>.",
            truncated=True,
        )
    )
    res = signed_in.get(f"/f/vendas/docs/{D1}", headers=HTMX)
    assert res.status_code == 200
    text = res.text
    assert "Pronto para perguntas" in text and "application/pdf" in text
    assert "C-42" in text and "chat_file_id" in text and D1 in text
    assert "Cláusula 1: &lt;prazo&gt;." in text
    assert "Mostrando só o começo do texto." in text
    assert "DocMind.docNames.nameOf(slug, id, title)" in text
    assert ("GET", f"/v1/knowledge-bases/vendas/documents/{D1}") in api.fake.calls


def test_view_without_text(signed_in: TestClient, api: DocsApi) -> None:
    api.docs("vendas").append(doc(D1, "foto.png", "indexing", text=None, mime_type="image/png"))
    text = signed_in.get(f"/f/vendas/docs/{D1}", headers=HTMX).text
    assert "Este arquivo não tem texto que possa ser lido" in text and "Processando" in text


def test_view_of_a_missing_document(signed_in: TestClient, api: DocsApi) -> None:
    res = signed_in.get(f"/f/vendas/docs/{D1}", headers=HTMX)
    assert res.status_code == 404
    assert 'data-message="Não encontrado. O item pode ter sido excluído."' in res.text


# ---------------------------------------------------------------------- delete


def test_delete_preview_then_confirm(signed_in: TestClient, api: DocsApi) -> None:
    api.docs("vendas").append(doc(D1, "contrato.pdf"))
    modal = signed_in.get(f"/f/vendas/docs/{D1}/delete", headers=HTMX)
    assert modal.status_code == 200
    assert "Excluir documento?" in modal.text
    assert "Serão removidos 12 trechos indexados e 1 versão." in modal.text
    assert "Não, manter" in modal.text and "Sim, excluir" in modal.text
    assert api.find("vendas", D1)  # the preview changes nothing

    res = signed_in.post(
        f"/f/vendas/docs/{D1}/delete", data={"name": "Meu contrato.pdf"}, headers=HTMX
    )
    assert res.status_code == 204
    events = json.loads(res.headers["hx-trigger"])
    assert "closeModal" in events
    assert events["docs-deleted"] == {"id": D1}
    assert events["toast"] == {"kind": "success", "text": "“Meu contrato.pdf” foi excluído."}
    assert api.find("vendas", D1) is None


def test_delete_preview_of_a_document_that_is_gone(signed_in: TestClient, api: DocsApi) -> None:
    res = signed_in.get(f"/f/vendas/docs/{D1}/delete", headers=HTMX)
    assert res.status_code == 204
    events = json.loads(res.headers["hx-trigger"])
    assert events["docs-deleted"] == {"id": D1}
    assert events["toast"]["text"] == "Esse documento já não existia no servidor e saiu da lista."


def test_delete_error_shows_an_alert(signed_in: TestClient, api: DocsApi) -> None:
    api.docs("vendas").append(doc(D1, "a.pdf"))
    api.fail["delete"] = problem(403, "Forbidden.")
    res = signed_in.post(f"/f/vendas/docs/{D1}/delete", data={"name": "a.pdf"}, headers=HTMX)
    assert res.status_code == 200
    assert "Sua chave de acesso não tem permissão para esta ação." in res.text
    preview = signed_in.get(f"/f/vendas/docs/{D1}/delete", headers=HTMX)
    assert preview.status_code == 403 and "data-message" in preview.text


def test_delete_with_a_revoked_key(signed_in: TestClient, api: DocsApi, fake: FakeApi) -> None:
    api.docs("vendas").append(doc(D1, "a.pdf"))
    fake.keys.clear()
    res = signed_in.post(f"/f/vendas/docs/{D1}/delete", headers=HTMX)
    assert res.status_code == 204 and res.headers["hx-redirect"] == "/"

"""Screen "docs" of a folder: list, upload, read, rename (in the browser) and delete documents.

The server renders each row. A row of a document in progress polls its own fragment every 2 s
(``hx-trigger="every 2s"``) and stops when the document is ready, failed or was cancelled. The
browser keeps what only it knows (static/js/docs.js): the names the user gave to the documents
(``docmind.docNames.<slug>``, the API cannot rename) and, per uploaded document, the job id, the
file size and the "already existed" flag (``docmind.uploads.<slug>``). A row asks for its job with
``?job=<id>``: the job tells "queued" from "reading" and explains a failure in Portuguese.

Upload: the browser posts one file per request to ``POST /f/{slug}/docs/upload`` (JSON answer),
and this route sends it to the API. The API key never reaches the browser.
"""

from __future__ import annotations

import asyncio
import json
import re
import uuid
from typing import Annotated, Any

from fastapi import APIRouter, File, Form, Request, UploadFile
from starlette.exceptions import HTTPException
from starlette.responses import JSONResponse, Response

from docmind.errors import friendly
from docmind.formatting import plural, when
from docmind.rag import JSON, MAX_UPLOAD, Rag, RagError
from docmind.web import Access, folder_page, rag_for, render, render_folder_page

router = APIRouter()

# Metadata key written on every upload: the chat uses it to choose which files go into an answer.
# The same key as the test chat of Vlade-RAG, so both clients see the same files.
FILE_KEY = "chat_file_id"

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

TOO_BIG = "O arquivo é grande demais (limite de 50 MB)."
GONE = "Esse documento já não existia no servidor e saiu da lista."

FINAL = frozenset({"succeeded", "failed", "cancelled"})

# Row state -> label, tone (CSS class of .status) and spinner.
STATUS: dict[str, dict[str, Any]] = {
    "pending": {"label": "Na fila", "tone": "info", "spin": False},
    "running": {"label": "Lendo…", "tone": "warning", "spin": True},
    "succeeded": {"label": "Pronto", "tone": "success", "spin": False},
    "failed": {"label": "Falhou", "tone": "danger", "spin": False},
    "cancelled": {"label": "Cancelado", "tone": "danger", "spin": False},
}

# ---------------------------------------------------------------------- file types

_KINDS: list[tuple[frozenset[str], str, str, str]] = [
    (frozenset({"pdf"}), "file-text", "pdf", "PDF"),
    (frozenset({"doc", "docx", "odt", "rtf"}), "file-type", "word", "Documento"),
    (frozenset({"xls", "xlsx", "csv", "ods"}), "file-spreadsheet", "sheet", "Planilha"),
    (
        frozenset({"png", "jpg", "jpeg", "gif", "webp", "bmp", "svg"}),
        "image",
        "image",
        "Imagem",
    ),
    (frozenset({"html", "htm"}), "globe", "web", "Página web"),
    (frozenset({"md", "markdown"}), "file-code", "", "Markdown"),
    (frozenset({"txt"}), "file-text", "", "Texto"),
]

# A title without an extension (an OKF document takes its title from the frontmatter): the type
# comes from the MIME type.
_MIME_EXT = {
    "application/pdf": "pdf",
    "application/msword": "doc",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document": "docx",
    "application/vnd.oasis.opendocument.text": "odt",
    "application/rtf": "rtf",
    "application/vnd.ms-excel": "xls",
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet": "xlsx",
    "text/csv": "csv",
    "text/html": "html",
    "text/markdown": "md",
    "text/x-markdown": "md",
    "text/plain": "txt",
}

_EXT = re.compile(r"\.([a-z0-9]{1,8})$", re.IGNORECASE)


def file_kind(name: str, mime_type: str | None = None) -> dict[str, str]:
    """Icon, CSS class and label of a file, from the extension of its name or its MIME type."""
    m = _EXT.search(name or "")
    ext = m.group(1).lower() if m else ""
    known = any(ext in exts for exts, *_ in _KINDS)
    if not known:
        mime = (mime_type or "").split(";")[0].strip().lower()
        if mime in _MIME_EXT:
            ext = _MIME_EXT[mime]
        elif mime.startswith("image/"):
            ext = "png"
    for exts, icon, cls, label in _KINDS:
        if ext in exts:
            return {"icon": icon, "cls": cls, "label": label}
    return {"icon": "file", "cls": "", "label": ext.upper() if ext else "Arquivo"}


# ---------------------------------------------------------------------- job messages

# The API writes job errors in English, for developers: {step, code, message}. Here they become an
# explanation in Portuguese: what failed, in which step and what to do.

# Steps of the ingestion (vlade_rag.core.application.ingestion), in the words of the user.
STEP_LABELS = {
    "dispatch": "início do processamento",
    "extract": "leitura do arquivo",
    "normalize": "preparação do texto",
    "chunk": "divisão do texto em trechos",
    "embed": "geração dos vetores (embeddings)",
    "index_vectors": "indexação dos vetores",
    "validate_indexes": "verificação dos índices",
    "publish": "publicação do documento",
    "graph_index": "extração do grafo de conhecimento",
}

# vlade_rag.integrations.external.http: "<provider> is unreachable: ..." or
# "<provider> returned HTTP <status>: ...".
_PROVIDER = re.compile(r"^([\w.-]+) (?:is unreachable|returned HTTP (\d{3}))")


def job_failure(job: JSON) -> dict[str, str | None] | None:
    """Explain a job that did not succeed. None: the job succeeded or is still running."""
    status = job.get("status")
    if status == "cancelled":
        return {
            "message": "O processamento foi cancelado. Envie o arquivo de novo.",
            "technical": None,
        }
    if status != "failed":
        return None
    error = job.get("error") or next(
        (s["error"] for s in job.get("steps") or [] if isinstance(s, dict) and s.get("error")),
        None,
    )
    error = error if isinstance(error, dict) else {}
    code = str(error.get("code") or "internal")
    detail = str(error.get("message") or error.get("detail") or "")
    step = STEP_LABELS.get(str(error.get("step") or ""))
    where = f" na etapa de {step}" if step else ""
    return {
        "message": f"O processamento parou{where}. {_explain(code, detail)}",
        "technical": f"{code}: {detail}" if detail else None,
    }


def _explain(code: str, detail: str) -> str:
    m = _PROVIDER.match(detail)
    provider = m.group(1) if m else None
    http = int(m.group(2)) if m and m.group(2) else None
    if code == "unavailable":
        if provider == "ollama" and http is None:
            return (
                "A pasta usa o Ollama, que roda os modelos no próprio servidor, e ele não "
                "respondeu. Inicie o Ollama ou crie uma pasta com um provedor remoto, como o "
                "OpenRouter."
            )
        if http in (401, 403):
            return (
                f"O provedor {provider} recusou a chave de API (HTTP {http}). Verifique a chave "
                "no .env do servidor."
            )
        if http == 402:
            return (
                f"A conta do provedor {provider} está sem saldo (HTTP 402). Adicione créditos e "
                "envie o arquivo de novo."
            )
        if http == 429:
            return (
                f"O provedor {provider} limitou as requisições (HTTP 429). Espere alguns minutos "
                "e envie o arquivo de novo."
            )
        if http is not None:
            return (
                f"O provedor {provider} está com problemas (HTTP {http}). Espere alguns minutos e "
                "envie o arquivo de novo."
            )
        if provider:
            return (
                f"O provedor {provider} não respondeu. Verifique a conexão do servidor com a "
                "internet e envie o arquivo de novo."
            )
        return "Um serviço externo não respondeu. Espere alguns minutos e envie o arquivo de novo."
    if code == "invalid_argument":
        if "no text" in detail.lower():
            return (
                "O arquivo não tem texto que o sistema consiga ler. Um PDF digitalizado tem só "
                "imagens e precisa de OCR (extra docling na API)."
            )
        if provider:
            status = f" (HTTP {http})" if http is not None else ""
            return (
                f"O provedor {provider} recusou o pedido{status}. Verifique o nome do modelo na "
                "configuração da pasta."
            )
        return "O arquivo ou a configuração da pasta tem um problema. Veja o detalhe técnico."
    if code == "rate_limited":
        return "O limite de requisições acabou. Espere um minuto e envie o arquivo de novo."
    if code == "quota_exceeded":
        return "A cota do servidor acabou. Fale com o administrador."
    if code in ("forbidden", "unauthenticated"):
        return "Sua chave de acesso não tem permissão para esta ação."
    if code == "conflict":
        return "A pasta mudou durante o processamento. Envie o arquivo de novo."
    return "Ocorreu um erro inesperado no servidor. Veja os logs da API."


# ---------------------------------------------------------------------- rows


def doc_state(doc: JSON, job: JSON | None = None) -> tuple[str, dict[str, str | None] | None]:
    """(row state, failure) of a document. The server is the source of truth for "ready"; the
    job, when known, tells "queued" from "reading" and explains a failure."""
    status = doc.get("status")
    if status == "published":
        return "succeeded", None
    if job is not None:
        job_status = str(job.get("status") or "")
        if job_status not in FINAL:
            return ("pending" if job_status == "pending" else "running"), None
        if job_status in ("failed", "cancelled"):
            return job_status, job_failure(job)
    if status == "failed":
        return "failed", None
    return "running", None


def row_view(doc: JSON, job: JSON | None = None) -> dict[str, Any]:
    """What the row template needs."""
    state, failure = doc_state(doc, job)
    title = str(doc.get("title") or "")
    kind = file_kind(title, doc.get("mime_type"))
    result = job.get("result") if job else None
    graph_job = result.get("graph_job_id") if isinstance(result, dict) else None
    return {
        "id": str(doc["id"]),
        "title": title,
        "state": state,
        "status": STATUS[state],
        "kind": kind,
        "created_at": doc.get("created_at"),
        "error": failure["message"] if failure else None,
        "technical": failure["technical"] if failure else None,
        "poll": state not in FINAL,
        "job": str(job["id"]) if job and state not in FINAL and job.get("id") else None,
        # The data of the Alpine component of the row (docRow in static/js/docs.js).
        "alpine": {
            "id": str(doc["id"]),
            "title": title,
            "state": state,
            "label": kind["label"],
            "date": when(doc.get("created_at")),
            "detailed": failure is not None,
            # The graph job the ingestion started: the graph screen follows it.
            "graphJob": str(graph_job) if graph_job else None,
        },
    }


def summary(rows: list[dict[str, Any]]) -> str:
    """'3 arquivos · 1 pronto · 2 em leitura' (the same text as docsPage.summary in docs.js)."""
    if not rows:
        return "Nenhum arquivo ainda"
    ready = sum(1 for r in rows if r["state"] == "succeeded")
    processing = sum(1 for r in rows if r["state"] not in FINAL)
    text = f"{plural(len(rows), 'arquivo', 'arquivos')} · {plural(ready, 'pronto', 'prontos')}"
    return f"{text} · {processing} em leitura" if processing else text


def _is_uuid(value: str) -> bool:
    try:
        uuid.UUID(value)
    except ValueError:
        return False
    return True


def _check_id(document_id: str) -> None:
    if not _is_uuid(document_id):
        raise HTTPException(404)


async def _access(rag: Rag) -> Access:
    """Roles of the key. Unknown (an old server, an error): every action shows."""
    try:
        me = await rag.me()
    except RagError as e:
        if e.status == 401:
            raise
        return Access()
    return Access(tuple(me.get("roles") or ()))


async def _load_rows(rag: Rag, slug: str) -> tuple[list[dict[str, Any]], str | None]:
    """(rows, error) of every document of the folder, newest first."""
    try:
        docs = await rag.list_all_documents(slug)
    except RagError as e:
        if e.status == 401:
            raise
        return [], f"Não foi possível carregar a lista de documentos. {friendly(e)}"
    return [row_view(d) for d in docs], None


def _list_context(
    slug: str, rows: list[dict[str, Any]], error: str | None, access: Access
) -> dict[str, Any]:
    return {
        "slug": slug,
        "rows": rows,
        "list_error": error,
        "can_upload": access.can("writer"),
        "can_delete": access.can("admin"),
    }


def _error(request: Request, e: RagError) -> Response:
    """An error for an htmx request that opens a modal: not swapped, shown as a toast."""
    status = e.status if 400 <= e.status < 600 else 502
    return render(request, "partials/error.html", {"message": friendly(e)}, status_code=status)


def _events(events: dict[str, Any], status_code: int = 204) -> Response:
    """A response without a body that fires events after the htmx request (HX-Trigger).

    The JSON is ASCII (\\u escapes): a header is Latin-1, so "“" cannot go in it, and the browser
    reads the bytes of "á" as two characters. That is why this module does not use
    ``web.toast``, which writes the text as it is."""
    return Response(status_code=status_code, headers={"HX-Trigger": json.dumps(events)})


def _toast(kind: str, text: str) -> dict[str, Any]:
    return {"toast": {"kind": kind, "text": text}}


def _gone(document_id: str, close_modal: bool = False) -> Response:
    """The document no longer exists: the row leaves the list (docsPage.forget in docs.js)."""
    events: dict[str, Any] = {"closeModal": None} if close_modal else {}
    return _events({**events, "docs-deleted": {"id": document_id}, **_toast("info", GONE)})


# ---------------------------------------------------------------------- routes


@router.get("/f/{slug}/docs")
async def page(request: Request, slug: str) -> Response:
    ctx = await folder_page(request, slug, "docs")
    if isinstance(ctx, Response):
        return ctx
    if ctx.kb is None:  # the folders did not load: the layout shows the error
        rows, error = [], ctx.error
    else:
        rows, error = await _load_rows(ctx.rag, slug)
    return render_folder_page(
        ctx,
        "docs/page.html",
        **_list_context(slug, rows, error, ctx.access),
        summary=summary(rows),
        ready=sum(1 for r in rows if r["state"] == "succeeded"),
        max_upload=MAX_UPLOAD,
        okf_example=OKF_EXAMPLE,
    )


@router.get("/f/{slug}/docs/list")
async def doc_list(request: Request, slug: str) -> Response:
    """The rows of the list (after an upload)."""
    rag = rag_for(request)
    (rows, error), access = await asyncio.gather(_load_rows(rag, slug), _access(rag))
    return render(request, "docs/partials/list.html", _list_context(slug, rows, error, access))


@router.get("/f/{slug}/docs/okf-example.md")
async def okf_example(slug: str) -> Response:
    return Response(
        OKF_EXAMPLE,
        media_type="text/markdown; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="exemplo-okf.md"'},
    )


@router.post("/f/{slug}/docs/upload")
async def upload(
    request: Request, slug: str, file: Annotated[UploadFile | None, File()] = None
) -> Response:
    """Send one file to the API. JSON: {document_id, job_id, status, skipped} or {error}."""
    rag = rag_for(request)
    if file is None or not file.filename:
        return JSONResponse({"error": "Escolha um arquivo para enviar."}, status_code=400)
    data = await file.read(MAX_UPLOAD + 1)
    if len(data) > MAX_UPLOAD:
        return JSONResponse({"error": TOO_BIG}, status_code=413)
    try:
        result = await rag.upload(
            slug,
            file.filename,
            data,
            file.content_type or "",
            metadata={FILE_KEY: uuid.uuid4().hex},
        )
    except RagError as e:
        if e.status == 401:
            raise
        status = e.status if 400 <= e.status < 600 else 502
        return JSONResponse({"error": friendly(e)}, status_code=status)
    job = result.get("job") or {}
    return JSONResponse(
        {
            "document_id": str(result["document_id"]),
            "job_id": job.get("id"),
            "status": job.get("status"),
            "skipped": bool(result.get("skipped")),
        }
    )


@router.get("/f/{slug}/docs/{document_id}/row")
async def row(
    request: Request, slug: str, document_id: str, job: str = "", poll: str = ""
) -> Response:
    """One row. ``job``: the ingestion job of the document, when the browser knows it.
    ``poll``: the row was in progress; when it ends, the page shows a toast (event docs-done)."""
    _check_id(document_id)
    rag = rag_for(request)
    job_id = job if _is_uuid(job) else None

    async def no_job() -> None:
        return None

    doc_r, access, job_r = await asyncio.gather(
        rag.get_document(slug, document_id),
        _access(rag),
        rag.get_job(job_id) if job_id else no_job(),
        return_exceptions=True,
    )
    for result in (doc_r, access, job_r):
        if isinstance(result, RagError) and result.status == 401:
            raise result
    if isinstance(access, BaseException):
        raise access
    if isinstance(doc_r, RagError) and doc_r.status == 404:
        # The document was deleted elsewhere: the row leaves the list (docsPage.forget).
        return _events({"docs-deleted": {"id": document_id}})
    if isinstance(doc_r, BaseException) or not isinstance(doc_r, dict):
        return Response(status_code=204)  # a passing failure: keep the row, poll again
    job_data = job_r if isinstance(job_r, dict) else None
    view = row_view(doc_r, job_data)
    response = render(
        request,
        "docs/partials/row.html",
        {"slug": slug, "d": view, "can_delete": access.can("admin")},
    )
    if poll and not view["poll"]:
        response.headers["HX-Trigger"] = json.dumps(
            {
                "docs-done": {
                    "id": view["id"],
                    "title": view["title"],
                    "ok": view["state"] == "succeeded",
                }
            }
        )
    return response


@router.get("/f/{slug}/docs/{document_id}")
async def view(request: Request, slug: str, document_id: str) -> Response:
    """The text viewer (modal)."""
    _check_id(document_id)
    rag = rag_for(request)
    try:
        doc = await rag.get_document(slug, document_id, include_text=True)
    except RagError as e:
        if e.status == 401:
            raise
        return _error(request, e)
    metadata = doc.get("metadata") or {}
    return render(
        request,
        "docs/view_modal.html",
        {
            "slug": slug,
            "doc": doc,
            "kind": file_kind(str(doc.get("title") or ""), doc.get("mime_type")),
            "metadata_json": json.dumps(metadata, ensure_ascii=False) if metadata else "",
        },
    )


@router.get("/f/{slug}/docs/{document_id}/delete")
async def delete_modal(request: Request, slug: str, document_id: str) -> Response:
    """Ask the API what the deletion removes (nothing changes), then ask the user."""
    _check_id(document_id)
    rag = rag_for(request)
    try:
        doc = await rag.get_document(slug, document_id)
        preview = await rag.delete_document(slug, document_id, confirm=False)
    except RagError as e:
        if e.status == 401:
            raise
        if e.status == 404:
            return _gone(document_id)
        return _error(request, e)
    return render(
        request,
        "docs/delete_modal.html",
        {"slug": slug, "doc": doc, "n": preview.get("will_delete") or {}},
    )


@router.post("/f/{slug}/docs/{document_id}/delete")
async def delete(
    request: Request, slug: str, document_id: str, name: Annotated[str, Form()] = ""
) -> Response:
    """Delete the document. ``name``: the name the user sees (it can be a local name)."""
    _check_id(document_id)
    rag = rag_for(request)
    try:
        await rag.delete_document(slug, document_id, confirm=True)
    except RagError as e:
        if e.status == 401:
            raise
        if e.status == 404:
            return _gone(document_id, close_modal=True)
        return render(request, "partials/alert.html", {"message": friendly(e)})
    name = " ".join(name.split())[:200]
    text = f"“{name}” foi excluído." if name else "O documento foi excluído."
    return _events(
        {"closeModal": None, "docs-deleted": {"id": document_id}, **_toast("success", text)}
    )

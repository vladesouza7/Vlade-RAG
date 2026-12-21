"""Screen "chat" (Perguntar) of a folder: the page, the streamed answer, the second chance and the
documents of the scope menu.

The browser keeps the conversations (static/js/chat.js). These routes only reach the API with the
key of the session: the key never goes to the browser.

- ``POST /f/{slug}/chat/stream`` re-encodes the Server-Sent Events of the API (delta, replace,
  citations, done, error). The text of an ``error`` event becomes the plain-language message.
- ``POST /f/{slug}/chat/retry`` is the second chance of an answer without sources: the question
  asked again in other words, at the same time; the first answer with sources wins. Without one,
  the browser keeps the "not found" text and shows no chunks.
- ``GET /f/{slug}/chat/documents`` lists the documents for "Fontes da resposta".

A JSON route answers ``{"error": "..."}`` with the status of the API on failure. A 401 ends the
session (the app redirects to ``/``).
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
from collections.abc import AsyncIterator
from typing import Any

import httpx2
from fastapi import APIRouter, Request
from starlette.background import BackgroundTask
from starlette.responses import JSONResponse, Response, StreamingResponse

from docmind.errors import friendly
from docmind.rag import JSON, Rag, RagError
from docmind.web import folder_page, rag_for, render_folder_page

log = logging.getLogger("docmind")

router = APIRouter()

# Metadata key written on each upload by the Documents screen: the scope menu chooses files by it.
FILE_KEY = "chat_file_id"
LANGUAGES = {"pt", "pt-BR", "en"}
MAX_TOP_K = 50
MAX_QUESTION = 4000

# Status of the error codes of Vlade-RAG (core/domain/errors.py): the stream sends only the code.
CODE_STATUS = {
    "not_found": 404,
    "forbidden": 403,
    "write_tools_disabled": 403,
    "invalid_argument": 422,
    "conflict": 409,
    "quota_exceeded": 429,
    "rate_limited": 429,
    "unavailable": 503,
    "unauthenticated": 401,
    "internal": 500,
}


def error_json(e: RagError) -> JSONResponse:
    status = e.status if 400 <= e.status < 600 else 502
    return JSONResponse({"error": friendly(e)}, status_code=status)


def bad_request(message: str) -> JSONResponse:
    return JSONResponse({"error": message}, status_code=400)


async def read_json(request: Request) -> JSON | None:
    try:
        body = await request.json()
    except ValueError:
        return None
    return body if isinstance(body, dict) else None


def query_body(raw: JSON) -> JSON | str:
    """The body of an API query from the body of the browser, or a message of what is wrong."""
    question = str(raw.get("question") or "").strip()
    if not question:
        return "Escreva uma pergunta."
    if len(question) > MAX_QUESTION:
        return "A pergunta é longa demais."
    top_k = raw.get("top_k")
    if top_k is not None:
        try:
            top_k = int(top_k)
        except (TypeError, ValueError):
            top_k = None
        else:
            top_k = min(max(top_k, 1), MAX_TOP_K)
    language = raw.get("language") or None
    if language not in LANGUAGES:
        language = None
    filters = raw.get("filters")
    if not isinstance(filters, dict) or not filters:
        filters = None
    return {"question": question, "top_k": top_k, "language": language, "filters": filters}


# ---------------------------------------------------------------------- page


@router.get("/f/{slug}/chat")
async def page(request: Request, slug: str) -> Response:
    ctx = await folder_page(request, slug, "chat")
    if isinstance(ctx, Response):
        return ctx
    kb = ctx.kb or {}
    cfg = {
        "slug": slug,
        "name": kb.get("name") or slug,
        "documents": int(kb.get("document_count") or 0),
        "canWrite": ctx.access.can("writer"),
    }
    return render_folder_page(ctx, "chat/page.html", cfg=cfg)


# ---------------------------------------------------------------------- scope documents


def scope_document(doc: JSON) -> JSON:
    file_id = (doc.get("metadata") or {}).get(FILE_KEY)
    return {
        "id": str(doc.get("id")),
        "title": doc.get("title") or "",
        "status": doc.get("status"),
        "file": file_id if isinstance(file_id, str) else None,
    }


@router.get("/f/{slug}/chat/documents")
async def documents(request: Request, slug: str) -> Response:
    rag = rag_for(request)
    try:
        docs = await rag.list_all_documents(slug, cap=1000)
    except RagError as e:
        if e.status == 401:
            raise
        return error_json(e)
    return JSONResponse({"documents": [scope_document(d) for d in docs]})


# ---------------------------------------------------------------------- streamed answer


def parse_event(block: str) -> tuple[str, str]:
    """(event, data) of one Server-Sent Events block."""
    event, data = "message", []
    for line in block.split("\n"):
        if line.startswith("event:"):
            event = line[6:].strip()
        elif line.startswith("data:"):
            data.append(line[5:].lstrip())
    return event, "\n".join(data)


def sse(event: str, data: Any) -> str:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


def stream_error(data: str) -> str:
    """The ``error`` event of the API with the message in the words of the user."""
    try:
        payload = json.loads(data)
    except ValueError:
        payload = {}
    code = str(payload.get("code") or "internal")
    message = str(payload.get("message") or "")
    log.warning("answer stream error code=%s", code)
    err = RagError(CODE_STATUS.get(code, 500), code, message)
    return sse("error", {"code": code, "message": friendly(err)})


async def reencode(res: httpx2.Response) -> AsyncIterator[str]:
    """The events of the API, one block at a time, with friendly error messages."""
    buffer = ""
    try:
        async for text in res.aiter_text():
            buffer += text.replace("\r\n", "\n")
            while "\n\n" in buffer:
                block, buffer = buffer.split("\n\n", 1)
                if not block.strip():
                    continue
                event, data = parse_event(block)
                yield stream_error(data) if event == "error" else block + "\n\n"
    except httpx2.HTTPError as e:
        log.warning("answer stream broken err=%r", e)
        unreachable = RagError(0, "unreachable", "The answer stream was interrupted.")
        yield sse("error", {"code": "unreachable", "message": friendly(unreachable)})


@router.post("/f/{slug}/chat/stream")
async def stream(request: Request, slug: str) -> Response:
    rag = rag_for(request)
    raw = await read_json(request)
    if raw is None:
        return bad_request("Pedido inválido.")
    body = query_body(raw)
    if isinstance(body, str):
        return bad_request(body)
    stack = contextlib.AsyncExitStack()
    try:
        res = await stack.enter_async_context(rag.query_stream(slug, body))
    except RagError as e:
        await stack.aclose()
        if e.status == 401:
            raise
        return error_json(e)

    async def events() -> AsyncIterator[str]:
        try:
            async for block in reencode(res):
                yield block
        finally:
            await stack.aclose()

    return StreamingResponse(
        events(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        # The stream may never start (the browser left): close the API response anyway.
        background=BackgroundTask(stack.aclose),
    )


# ---------------------------------------------------------------------- second chance


def rephrasings(question: str, top_title: str | None) -> list[str]:
    """Other ways to ask an open question. The model of the server often refuses "who is...?",
    "list..." or "summary" with the right chunk in hand; these forms make it answer."""
    doc = f" (documento: {top_title})" if top_title else ""
    out = [
        f"Usando os trechos fornecidos, resuma o que eles dizem para responder: {question}{doc}",
        f"Liste o que os trechos fornecidos dizem sobre: {question}{doc}",
    ]
    if doc:
        out.append(f"Liste o que os trechos fornecidos dizem sobre: {question}")
    return out


def search_hit(hit: JSON) -> JSON:
    """The fields of a search hit that the browser shows (and keeps)."""
    return {
        "rank": hit.get("rank"),
        "score": hit.get("score") or 0,
        "chunk_id": str(hit.get("chunk_id")),
        "document_id": str(hit.get("document_id")),
        "document_title": hit.get("document_title") or "",
        "text": hit.get("text") or "",
        "page": hit.get("page"),
        "section": hit.get("section"),
    }


async def top_document_title(
    rag: Rag, slug: str, question: str, filters: JSON | None
) -> str | None:
    """The document title of the best chunk for the question, or None."""
    try:
        out = await rag.search(slug, question, 1, None, filters)
    except RagError as e:
        if e.status == 401:
            raise
        return None
    hits = out.get("results") or []
    title = hits[0].get("document_title") if hits else None
    return str(title) if title else None


async def first_grounded(rag: Rag, slug: str, body: JSON, questions: list[str]) -> JSON | None:
    """The first answer with sources among the questions asked at once; the others stop."""

    async def ask(q: str) -> JSON:
        return await rag.query(slug, q, body["top_k"], body["language"], body["filters"])

    tasks = [asyncio.create_task(ask(q)) for q in questions]
    try:
        for next_done in asyncio.as_completed(tasks):
            try:
                answer = await next_done
            except RagError as e:
                if e.status == 401:
                    raise
                continue
            if answer.get("grounded"):
                return answer
        return None
    finally:
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)


@router.post("/f/{slug}/chat/retry")
async def retry(request: Request, slug: str) -> Response:
    rag = rag_for(request)
    raw = await read_json(request)
    if raw is None:
        return bad_request("Pedido inválido.")
    body = query_body(raw)
    if isinstance(body, str):
        return bad_request(body)
    # Without a grounded answer, no chunks either: chunks that do not answer the question only
    # confuse the reader under "Não encontrei essa informação".
    top_title = await top_document_title(rag, slug, body["question"], body["filters"])
    answer = await first_grounded(rag, slug, body, rephrasings(body["question"], top_title))
    return JSONResponse({"answer": answer})

"""Folders (knowledge bases): create and delete."""

from __future__ import annotations

import json
import re
import unicodedata
from typing import Annotated, Any

from fastapi import APIRouter, Form, Request
from starlette.responses import Response

from docmind.errors import friendly
from docmind.rag import JSON, RagError
from docmind.web import (
    alert_fragment,
    config,
    folder_url,
    graph_defaults,
    is_htmx,
    page_context,
    rag_for,
    redirect,
    render,
)

router = APIRouter()


def to_slug(name: str) -> str:
    """Slug of a folder name: no accents, lowercase, words joined by '-', at most 63 chars."""
    plain = unicodedata.normalize("NFD", name).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", plain.lower()).strip("-")[:63].strip("-")


def graph_kb_config(provider: str, model: str, max_output_tokens: int | None) -> JSON:
    """Partial configuration that turns on the knowledge graph (ADR-0032 of Vlade-RAG). The
    extraction model reads each chunk; the "graph" retriever adds the graph to each answer."""
    graph: dict[str, Any] = {"enabled": True, "provider": provider.strip(), "model": model.strip()}
    if max_output_tokens:
        graph["max_output_tokens"] = max_output_tokens
    return {"graph": graph, "retrieval": {"retrievers": ["dense", "lexical", "graph"]}}


@router.get("/f/{slug}")
async def folder_root(request: Request, slug: str) -> Response:
    return redirect(request, folder_url(slug, "chat"))


@router.get("/folders/new")
async def new_folder(request: Request) -> Response:
    rag_for(request)  # SignedOut without a session
    return render(
        request, "folders/new_modal.html", {"graph": graph_defaults(config(request)), "values": {}}
    )


@router.post("/folders")
async def create_folder(
    request: Request,
    name: Annotated[str, Form()] = "",
    graph: Annotated[str, Form()] = "",
    graph_provider: Annotated[str, Form()] = "",
    graph_model: Annotated[str, Form()] = "",
    graph_max_output_tokens: Annotated[str, Form()] = "",
) -> Response:
    rag = rag_for(request)
    name = name.strip()
    slug = to_slug(name)
    error: str | None = None
    kb_config: JSON | None = None
    if not slug:
        error = "Use pelo menos uma letra ou número no nome."
    elif graph:
        try:
            tokens = int(graph_max_output_tokens or 0) or None
        except ValueError:
            tokens = None
        if not graph_provider.strip() or not graph_model.strip():
            error = "Informe o provedor e o modelo de extração do grafo."
        elif tokens is not None and not 256 <= tokens <= 65536:
            error = "Os tokens de saída devem ficar entre 256 e 65.536."
        else:
            kb_config = graph_kb_config(graph_provider, graph_model, tokens)
    if error is None:
        try:
            kb = await rag.create_kb(slug, name, kb_config)
        except RagError as e:
            if e.status == 401:
                raise
            error = friendly(e)
        else:
            return redirect(
                request,
                folder_url(kb["slug"], "docs"),
                toast_kind="success",
                toast_text=f"Pasta “{kb['name']}” criada.",
            )
    if is_htmx(request):
        return alert_fragment(request, error)
    ctx = await page_context(request, "chat")
    values = {"name": name, "graph": graph}
    return render(
        request,
        "folders/home.html",
        ctx.as_dict(graph=graph_defaults(config(request)), values=values, error=error),
        status_code=400,
    )


async def _preview(request: Request, slug: str) -> tuple[JSON | None, JSON | None, str | None]:
    """(kb, preview, error) of the deletion of a folder. The preview changes nothing."""
    rag = rag_for(request)
    try:
        kb = await rag.get_kb(slug)
    except RagError as e:
        if e.status == 401:
            raise
        return None, None, friendly(e)
    try:
        return kb, await rag.delete_kb(slug, confirm=False), None
    except RagError as e:
        if e.status == 401:
            raise
        return kb, None, delete_error(e)


def delete_error(e: RagError) -> str:
    if e.status == 405:
        return (
            "Este servidor não sabe excluir pastas. Atualize a Vlade-RAG para uma versão com "
            "DELETE /v1/knowledge-bases/{pasta}."
        )
    if e.status == 409:
        return "A pasta tem arquivos em leitura. Espere a leitura terminar e tente de novo."
    return friendly(e)


@router.get("/f/{slug}/delete")
async def delete_folder_modal(request: Request, slug: str) -> Response:
    kb, preview, error = await _preview(request, slug)
    if kb is None:
        return render(request, "partials/error.html", {"message": error}, status_code=404)
    return render(
        request, "folders/delete_modal.html", {"kb": kb, "preview": preview, "error": error}
    )


@router.post("/f/{slug}/delete")
async def delete_folder(
    request: Request, slug: str, confirm_name: Annotated[str, Form()] = ""
) -> Response:
    rag = rag_for(request)
    try:
        kb = await rag.get_kb(slug)
    except RagError as e:
        if e.status == 401:
            raise
        return alert_fragment(request, friendly(e))
    if confirm_name.strip() != str(kb["name"]).strip():
        return alert_fragment(request, "O nome digitado não é igual ao nome da pasta.")
    try:
        await rag.delete_kb(slug, confirm=True)
    except RagError as e:
        if e.status == 401:
            raise
        return alert_fragment(request, delete_error(e))
    response = redirect(
        request, "/", toast_kind="success", toast_text=f"A pasta “{kb['name']}” foi excluída."
    )
    # The browser forgets what it keeps about the folder (lists, chats, searches).
    response.headers["HX-Trigger"] = json.dumps({"forgetFolder": {"slug": slug}})
    return response

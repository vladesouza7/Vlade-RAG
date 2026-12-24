"""Screen "search" (Buscar trechos) of a folder: the page and the search itself.

The browser keeps the searches and their results (static/js/search.js), so ``POST
/f/{slug}/search/run`` answers JSON: ``{"results": [...]}`` or ``{"error": "..."}`` with the status
of the API. A 401 ends the session (the app redirects to ``/``).
"""

from __future__ import annotations

from fastapi import APIRouter, Request
from starlette.responses import JSONResponse, Response

from docmind.rag import RagError
from docmind.routes.chat import bad_request, error_json, read_json, search_hit
from docmind.web import folder_page, rag_for, render_folder_page

router = APIRouter()

MAX_TOP_K = 50
RERANK = {"auto": None, "on": True, "off": False}


@router.get("/f/{slug}/search")
async def page(request: Request, slug: str) -> Response:
    ctx = await folder_page(request, slug, "search")
    if isinstance(ctx, Response):
        return ctx
    kb = ctx.kb or {}
    cfg = {"slug": slug, "name": kb.get("name") or slug}
    return render_folder_page(ctx, "search/page.html", cfg=cfg)


@router.post("/f/{slug}/search/run")
async def run(request: Request, slug: str) -> Response:
    rag = rag_for(request)
    raw = await read_json(request)
    if raw is None:
        return bad_request("Pedido inválido.")
    query = str(raw.get("query") or "").strip()
    if not query:
        return bad_request("Escreva o que você procura.")
    try:
        top_k = min(max(int(raw.get("top_k") or 8), 1), MAX_TOP_K)
    except (TypeError, ValueError):
        top_k = 8
    rerank = RERANK.get(str(raw.get("rerank") or "auto"))
    try:
        out = await rag.search(slug, query, top_k, rerank)
    except RagError as e:
        if e.status == 401:
            raise
        return error_json(e)
    return JSONResponse({"results": [search_hit(h) for h in out.get("results") or []]})

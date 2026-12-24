"""Screen "wiki" of a folder: the LLM-Wiki of Vlade-RAG (ADR-0033). The model of the folder writes
OKF pages from the documents, with citations; the documents do not change.

Routes:

- ``GET /f/{slug}/wiki?page=<path>``: the page list and the open page (default: the first one;
  without ``page``, static/js/wiki.js opens the page this browser saw last).
- ``GET /f/{slug}/wiki/generate?subject=<text>&origin=wiki``: the "generate a page" modal, for
  ``#modal``. The chat opens it with the question as the subject and without ``origin``.
- ``POST /f/{slug}/wiki/generate``: write the page. From the wiki screen it opens the new page;
  from elsewhere it closes the modal and shows a toast.
- ``POST /f/{slug}/wiki/lint``: the check of the wiki, as an alert.
- ``GET /f/{slug}/wiki/download?page=<path>``: the page as a Markdown file.
- ``GET /f/{slug}/wiki/available``: ``{"available": bool}``, whether the server answers the
  wiki routes for the folder (the chat shows "Salvar na wiki" only then).
"""

from __future__ import annotations

import json
from typing import Annotated, Any
from urllib.parse import quote

from fastapi import APIRouter, Form, Query, Request
from starlette.responses import JSONResponse, Response

from docmind.errors import friendly
from docmind.rag import JSON, RagError
from docmind.web import (
    alert_fragment,
    folder_page,
    folder_url,
    is_htmx,
    rag_for,
    redirect,
    render,
    render_folder_page,
    toast,
)
from docmind.wiki_text import lint_message, split_frontmatter, type_label, without_title

router = APIRouter()


def file_name(path: str) -> str:
    return path.rsplit("/", 1)[-1] or path


def wiki_url(slug: str, path: str | None = None) -> str:
    url = folder_url(slug, "wiki")
    return f"{url}?page={quote(path, safe='')}" if path else url


def page_view(page: JSON) -> dict[str, Any]:
    """What the template shows of one page."""
    title = page.get("title") or None
    frontmatter, body = split_frontmatter(str(page.get("content") or ""))
    return {
        "title": title or file_name(page["path"]),
        "type_label": type_label(page.get("type")),
        "frontmatter": frontmatter,
        "body": without_title(body, title) or "(página sem conteúdo)",
    }


@router.get("/f/{slug}/wiki")
async def wiki_screen(request: Request, slug: str, page: Annotated[str, Query()] = "") -> Response:
    ctx = await folder_page(request, slug, "wiki")
    if isinstance(ctx, Response):
        return ctx
    pages: list[JSON] = []
    error = ctx.error
    if ctx.kb is not None:
        try:
            pages = sorted(await ctx.rag.wiki_pages(slug), key=lambda p: p["path"])
        except RagError as e:
            if e.status == 401:
                raise
            error = friendly(e)
    wiki_page = next((p for p in pages if p["path"] == page), pages[0] if pages else None)
    return render_folder_page(
        ctx,
        "wiki/page.html",
        error=error,
        pages=pages,
        paths=[p["path"] for p in pages],
        wiki_page=wiki_page,
        view=page_view(wiki_page) if wiki_page else None,
        requested=bool(page),
        file_name=file_name,
    )


@router.get("/f/{slug}/wiki/available")
async def available(request: Request, slug: str) -> Response:
    rag = rag_for(request)
    try:
        await rag.wiki_pages(slug)
    except RagError as e:
        if e.status == 401:
            raise
        return JSONResponse({"available": False})
    return JSONResponse({"available": True})


@router.get("/f/{slug}/wiki/generate")
async def generate_modal(
    request: Request,
    slug: str,
    subject: Annotated[str, Query()] = "",
    origin: Annotated[str, Query()] = "",
) -> Response:
    rag_for(request)  # SignedOut without a session
    if not is_htmx(request):
        return redirect(request, wiki_url(slug))
    origin = "wiki" if origin == "wiki" else "other"
    return render(
        request,
        "wiki/generate_modal.html",
        {"slug": slug, "subject": subject.strip(), "origin": origin},
    )


@router.post("/f/{slug}/wiki/generate")
async def generate(
    request: Request,
    slug: str,
    subject: Annotated[str, Form()] = "",
    path: Annotated[str, Form()] = "",
    origin: Annotated[str, Form()] = "",
) -> Response:
    rag = rag_for(request)
    subject = subject.strip()
    if not subject:
        return alert_fragment(request, "Escreva o tema da página.")
    try:
        result = await rag.wiki_synthesize(slug, subject, path.strip() or None)
    except RagError as e:
        if e.status == 401:
            raise
        return alert_fragment(request, friendly(e))
    new_path = str(result["path"])
    if origin == "wiki":
        return redirect(
            request,
            wiki_url(slug, new_path),
            toast_kind="success",
            toast_text=f"Página {new_path} gerada.",
        )
    # From the chat: stay on the screen. The wiki opens this page next time (static/js/wiki.js).
    response = Response(status_code=204)
    response.headers["HX-Trigger"] = json.dumps(
        {"closeModal": None, "wiki-page-saved": {"slug": slug, "path": new_path}}
    )
    return toast(response, "success", f"Página {new_path} salva. Abra a Wiki no menu para ler.")


@router.post("/f/{slug}/wiki/lint")
async def lint(request: Request, slug: str) -> Response:
    rag = rag_for(request)
    try:
        report = await rag.wiki_lint(slug)
    except RagError as e:
        if e.status == 401:
            raise
        # htmx does not swap a 4xx answer: static/js/app.js shows the message as a toast.
        return render(request, "partials/error.html", {"message": friendly(e)}, status_code=400)
    problems = [lint_message(str(p)) for p in report.get("problems") or []]
    return render(request, "wiki/partials/lint.html", {"report": report, "problems": problems})


@router.get("/f/{slug}/wiki/download")
async def download(request: Request, slug: str, page: Annotated[str, Query()] = "") -> Response:
    rag = rag_for(request)
    # A RagError goes to the handler of the app (a 401 ends the session).
    result = await rag.wiki_page(slug, page)
    name = file_name(str(result["path"]))
    ascii_name = name.encode("ascii", "replace").decode().replace("?", "_").replace('"', "_")
    return Response(
        str(result.get("content") or ""),
        media_type="text/markdown; charset=utf-8",
        headers={
            "Content-Disposition": (
                f"attachment; filename=\"{ascii_name}\"; filename*=UTF-8''{quote(name, safe='')}"
            )
        },
    )

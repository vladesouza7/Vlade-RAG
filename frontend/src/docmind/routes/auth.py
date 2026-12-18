"""Connection: the welcome page, connect and disconnect."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Form, Request
from starlette.responses import Response

from docmind.errors import friendly
from docmind.rag import Rag, RagError
from docmind.session import Session
from docmind.web import (
    alert_fragment,
    codec,
    config,
    folder_url,
    graph_defaults,
    http_client,
    is_htmx,
    last_folder,
    page_context,
    redirect,
    render,
    session_of,
    target_server,
)

router = APIRouter()


def connection_context(request: Request, **extra: object) -> dict[str, object]:
    cfg = config(request)
    return {
        "servers": list(cfg.allowed_servers),
        "default_server": cfg.api_url,
        "values": {},
        **extra,
    }


async def check_key(request: Request, api_key: str, server: str) -> Rag:
    """A client for the key on the server, after both answer. Raises ValueError or RagError."""
    cfg = config(request)
    base = target_server(cfg, server)
    if base is None:
        raise ValueError("Esse servidor não está na lista permitida pelo DocMind.")
    if not api_key:
        raise ValueError("Informe a chave de acesso.")
    rag = Rag(http_client(request), base, api_key)
    await rag.health()
    await rag.list_kbs()
    return rag


@router.get("/")
async def home(request: Request) -> Response:
    """Welcome page without a session; otherwise the last folder, the first one, or a page that
    says why there is no folder to open."""
    if session_of(request) is None:
        return render(request, "welcome.html", connection_context(request))
    ctx = await page_context(request, "chat")
    if ctx.error is None and ctx.kbs:
        slug, section = last_folder(request)
        kb = next((k for k in ctx.kbs if k["slug"] == slug), ctx.kbs[0])
        return redirect(request, folder_url(kb["slug"], section if kb["slug"] == slug else "chat"))
    return render(
        request, "folders/home.html", ctx.as_dict(graph=graph_defaults(config(request)), values={})
    )


@router.post("/connect")
async def connect(
    request: Request,
    api_key: Annotated[str, Form()] = "",
    server: Annotated[str, Form()] = "",
    remember: Annotated[str, Form()] = "",
) -> Response:
    api_key = api_key.strip()
    try:
        await check_key(request, api_key, server)
    except (ValueError, RagError) as e:
        message = str(e) if isinstance(e, ValueError) else friendly(e)
        if is_htmx(request):
            return alert_fragment(request, message)
        values = {"server": server, "remember": bool(remember)}
        return render(
            request,
            "welcome.html",
            connection_context(request, error=message, values=values),
            status_code=400,
        )
    response = redirect(request, "/")
    codec(request).write(response, Session(api_key, server, bool(remember)))
    return response


@router.post("/disconnect")
async def disconnect(request: Request) -> Response:
    response = redirect(request, "/", toast_kind="info", toast_text="Você foi desconectado.")
    codec(request).clear(response)
    return response

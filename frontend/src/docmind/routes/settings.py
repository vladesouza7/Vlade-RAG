"""Settings: appearance (in the browser), connection and usage."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Form, Request
from starlette.responses import Response

from docmind.errors import friendly
from docmind.rag import RagError
from docmind.routes.auth import check_key
from docmind.session import Session
from docmind.web import (
    alert_fragment,
    codec,
    config,
    last_folder,
    page_context,
    rag_for,
    redirect,
    render,
    session_of,
)

router = APIRouter()


def masked(key: str) -> str:
    """The key as dots and its last 4 characters. The page never has the whole key."""
    return "•" * 14 + key[-4:] if len(key) > 8 else "•" * 18


@router.get("/settings")
async def settings_page(request: Request) -> Response:
    slug, _ = last_folder(request)
    ctx = await page_context(request, "settings", slug)
    session = ctx.session
    cfg = config(request)
    return render(
        request,
        "settings/page.html",
        ctx.as_dict(
            masked_key=masked(session.api_key),
            remember=session.remember,
            can_change_server=bool(cfg.allowed_servers),
        ),
    )


@router.get("/settings/usage")
async def usage(request: Request) -> Response:
    try:
        data = await rag_for(request).usage()
    except RagError as e:
        if e.status == 401:
            raise
        return render(request, "settings/usage.html", {"error": friendly(e)})
    return render(request, "settings/usage.html", {"usage": data})


def _modal(request: Request, mode: str) -> Response:
    session = session_of(request)
    cfg = config(request)
    return render(
        request,
        "settings/key_modal.html",
        {
            "mode": mode,
            "servers": list(cfg.allowed_servers),
            "default_server": cfg.api_url,
            "values": {"server": session.server if session else ""},
        },
    )


@router.get("/settings/key")
async def key_modal(request: Request) -> Response:
    rag_for(request)
    return _modal(request, "key")


@router.get("/settings/server")
async def server_modal(request: Request) -> Response:
    rag_for(request)
    return _modal(request, "server")


@router.post("/settings/key")
async def change_key(request: Request, api_key: Annotated[str, Form()] = "") -> Response:
    rag_for(request)
    session = session_of(request)
    assert session is not None  # noqa: S101 - rag_for raised SignedOut otherwise
    return await _replace(
        request,
        Session(api_key.strip(), session.server, session.remember),
        "Chave de acesso atualizada.",
    )


@router.post("/settings/server")
async def change_server(request: Request, server: Annotated[str, Form()] = "") -> Response:
    rag_for(request)
    session = session_of(request)
    assert session is not None  # noqa: S101
    return await _replace(
        request, Session(session.api_key, server, session.remember), "Servidor atualizado."
    )


async def _replace(request: Request, new: Session, done: str) -> Response:
    """Test the new key or server; on success it replaces the session."""
    try:
        await check_key(request, new.api_key, new.server)
    except ValueError as e:
        return alert_fragment(request, str(e))
    except RagError as e:
        # A 401 here is about the new key: it must not end the current session.
        return alert_fragment(request, friendly(e))
    response = redirect(request, "/settings", toast_kind="success", toast_text=done)
    codec(request).write(response, new)
    return response

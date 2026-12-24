"""Shared web helpers: templates, the API of the session, page context, toasts and redirects.

Conventions of every route module (``docmind.routes.*``):

- A full page extends ``layout.html`` and gets its context from ``page_context``.
- A fragment for htmx renders a template under ``<feature>/partials/``.
- ``rag_for(request)`` gives the API client of the session. Without a session it raises
  ``SignedOut``; the app turns it into a redirect to the welcome page.
- A ``RagError`` with status 401 ends the session (the key was revoked or expired).
- ``toast(response, kind, text)`` shows a toast after an htmx swap. ``redirect(...)`` keeps the
  toast across a redirect in a short-lived cookie.
"""

from __future__ import annotations

import asyncio
import base64
import contextlib
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal
from urllib.parse import quote

import httpx2
from fastapi import Request
from fastapi.templating import Jinja2Templates
from starlette.responses import HTMLResponse, RedirectResponse, Response

from docmind import __version__, formatting
from docmind.config import Config, parse_server
from docmind.errors import friendly
from docmind.rag import JSON, Rag, RagError
from docmind.session import Session, SessionCodec

HERE = Path(__file__).parent
templates = Jinja2Templates(directory=str(HERE / "templates"))
env = templates.env
env.filters.update(
    number=formatting.number,
    plural=formatting.plural,
    file_size=formatting.file_size,
    when=formatting.when,
    friendly=friendly,
    tojson_attr=lambda v: json.dumps(v, ensure_ascii=False),
)
env.globals.update(
    quote=lambda s: quote(str(s), safe=""),
    number=formatting.number,
    file_size=formatting.file_size,
)
# A relative URL (it works behind a reverse proxy) with the version, so a new release is not
# served from the browser cache.
env.globals["static"] = lambda path: f"/static/{path}?v={__version__}"

ToastKind = Literal["success", "error", "info"]
FLASH = "docmind_flash"
LAST_FOLDER = "docmind_folder"

Section = Literal["chat", "docs", "search", "wiki", "graph", "settings"]
SECTIONS: list[dict[str, str]] = [
    {
        "id": "chat",
        "label": "Perguntar",
        "icon": "message-circle",
        "description": "Converse com seus documentos",
    },
    {
        "id": "docs",
        "label": "Documentos",
        "icon": "files",
        "description": "Envie e organize arquivos",
    },
    {
        "id": "search",
        "label": "Buscar trechos",
        "icon": "search",
        "description": "Encontre partes dos documentos",
    },
    {
        "id": "wiki",
        "label": "Wiki",
        "icon": "library-big",
        "description": "Páginas escritas a partir dos documentos",
    },
    {
        "id": "graph",
        "label": "Grafo",
        "icon": "waypoints",
        "description": "Entidades e relações dos documentos",
    },
    {
        "id": "settings",
        "label": "Configurações",
        "icon": "settings",
        "description": "Aparência, conexão e uso",
    },
]
FOLDER_SECTIONS = {s["id"] for s in SECTIONS} - {"settings"}

_RANK = {"reader": 1, "writer": 2, "admin": 3}


class SignedOut(Exception):  # a control-flow signal, not an error
    """The request has no valid session."""


@dataclass(frozen=True)
class Access:
    """Roles of the key. None: unknown (an old server without GET /v1/me): show every action
    and let the server refuse."""

    roles: tuple[str, ...] | None = None

    def can(self, role: str) -> bool:
        if self.roles is None:
            return True
        return any(_RANK.get(r, 0) >= _RANK[role] for r in self.roles)

    @property
    def label(self) -> str:
        if not self.roles:
            return ""
        top = max(self.roles, key=lambda r: _RANK.get(r, 0))
        if top == "admin":
            return "administração: lê, envia, exclui, cria pastas e remonta o grafo"
        if top == "writer":
            return "escrita: lê, envia arquivos e gera páginas da wiki"
        return "leitura: pergunta, busca e lê, sem enviar nem excluir"


@dataclass
class PageContext:
    """What every page of the layout needs: the folders, the current folder and the access."""

    request: Request
    rag: Rag
    session: Session
    kbs: list[JSON] = field(default_factory=list)
    kb: JSON | None = None
    access: Access = field(default_factory=Access)
    section: str = "chat"
    error: str | None = None

    def as_dict(self, **extra: Any) -> dict[str, Any]:
        current = next(s for s in SECTIONS if s["id"] == self.section)
        return {
            "request": self.request,
            "kbs": self.kbs,
            "kb": self.kb,
            "access": self.access,
            "section": self.section,
            "current": current,
            "sections": SECTIONS,
            "layout_error": self.error,
            "server": self.rag.base_url,
            **extra,
        }


# ---------------------------------------------------------------------- session and API


def config(request: Request) -> Config:
    return request.app.state.config


def codec(request: Request) -> SessionCodec:
    return request.app.state.codec


def http_client(request: Request) -> httpx2.AsyncClient:
    return request.app.state.http


def target_server(cfg: Config, requested: str) -> str | None:
    """The default server, or the requested one when the allow list has it. None: refused."""
    if not requested:
        return cfg.api_url
    try:
        server = parse_server(requested)
    except ValueError:
        return None
    if server == cfg.api_url or server in cfg.allowed_servers:
        return server
    return None


def session_of(request: Request) -> Session | None:
    return codec(request).read(request)


def rag_for(request: Request) -> Rag:
    session = session_of(request)
    if session is None:
        raise SignedOut
    server = target_server(config(request), session.server) or config(request).api_url
    return Rag(http_client(request), server, session.api_key)


async def page_context(request: Request, section: str, slug: str | None = None) -> PageContext:
    """Load the folders and the roles of the key at once. A 401 ends the session."""
    session = session_of(request)
    if session is None:
        raise SignedOut
    rag = rag_for(request)
    ctx = PageContext(request, rag, session, section=section)
    kbs_result, me_result = await asyncio.gather(rag.list_kbs(), rag.me(), return_exceptions=True)
    for result in (kbs_result, me_result):
        if isinstance(result, RagError) and result.status == 401:
            raise result
    if isinstance(kbs_result, BaseException):
        ctx.error = friendly(kbs_result)
    else:
        ctx.kbs = kbs_result
    if isinstance(me_result, dict):
        ctx.access = Access(tuple(me_result.get("roles") or ()))
    if slug is not None:
        ctx.kb = next((k for k in ctx.kbs if k["slug"] == slug), None)
    return ctx


# ---------------------------------------------------------------------- responses


def is_htmx(request: Request) -> bool:
    return request.headers.get("hx-request") == "true"


def render(
    request: Request, name: str, context: dict[str, Any] | None = None, status_code: int = 200
) -> HTMLResponse:
    ctx = {"request": request, **(context or {})}
    flash = request.cookies.get(FLASH)
    if flash and not is_htmx(request):
        with contextlib.suppress(ValueError):
            ctx["flash"] = json.loads(base64.urlsafe_b64decode(flash + "=" * (-len(flash) % 4)))
    response = templates.TemplateResponse(request, name, ctx, status_code=status_code)
    if flash and not is_htmx(request):
        response.delete_cookie(FLASH, path="/")
    return response


def alert_fragment(request: Request, message: str, tone: str = "danger") -> HTMLResponse:
    """An alert to swap into the error slot of a form (status 200, so htmx swaps it)."""
    return render(request, "partials/alert.html", {"message": message, "tone": tone})


def graph_defaults(cfg: Config) -> dict[str, Any]:
    """Initial values of the graph fields of "new folder" and "turn on the graph". With an
    extraction model in the configuration, the option of "new folder" starts on: the operator
    sets DOCMIND_GRAPH_MODEL only when the server has the graph."""
    return {
        "provider": cfg.graph_provider,
        "model": cfg.graph_model,
        "tokens": cfg.graph_max_output_tokens,
        "on": bool(cfg.graph_model.strip()),
    }


def toast(response: Response, kind: ToastKind, text: str) -> Response:
    """Show a toast after the htmx swap (event ``toast`` on window, read by static/js/app.js)."""
    events: dict[str, Any] = {}
    if existing := response.headers.get("hx-trigger"):
        try:
            events = json.loads(existing)
        except ValueError:
            events = {existing: None}
    toasts = events.get("toast")
    item = {"kind": kind, "text": text}
    events["toast"] = [*toasts, item] if isinstance(toasts, list) else item
    response.headers["HX-Trigger"] = json.dumps(events)  # headers are Latin-1: keep it ASCII
    return response


def redirect(
    request: Request, url: str, *, toast_kind: ToastKind | None = None, toast_text: str = ""
) -> Response:
    """Go to ``url``: HX-Redirect for htmx, 303 otherwise. The toast survives the redirect."""
    if is_htmx(request):
        response: Response = Response(status_code=204, headers={"HX-Redirect": url})
    else:
        response = RedirectResponse(url, status_code=303)
    if toast_kind:
        # base64url: a cookie value is ASCII without quotes, commas or semicolons.
        data = json.dumps({"kind": toast_kind, "text": toast_text}).encode()
        response.set_cookie(
            FLASH,
            base64.urlsafe_b64encode(data).decode().rstrip("="),
            max_age=30,
            httponly=True,
            samesite="strict",
            path="/",
        )
    return response


async def folder_page(request: Request, slug: str, section: str) -> PageContext | Response:
    """Context of a folder page, or a redirect to ``/`` when the folder does not exist."""
    ctx = await page_context(request, section, slug)
    if ctx.kb is None and ctx.error is None:
        return redirect(request, "/", toast_kind="info", toast_text="Essa pasta não existe mais.")
    return ctx


def render_folder_page(
    ctx: PageContext, name: str, status_code: int = 200, **extra: Any
) -> HTMLResponse:
    """Render a full folder page and remember the folder and section for ``/``."""
    response = render(ctx.request, name, ctx.as_dict(**extra), status_code)
    if ctx.kb is not None:
        remember_folder(response, ctx.kb["slug"], ctx.section)
    return response


def folder_url(slug: str, section: str = "chat") -> str:
    return f"/f/{quote(slug, safe='')}/{section}"


def remember_folder(response: Response, slug: str, section: str) -> None:
    """The last folder and section open: ``/`` goes back to them."""
    response.set_cookie(
        LAST_FOLDER,
        json.dumps({"slug": slug, "section": section}),
        max_age=365 * 24 * 3600,
        httponly=True,
        samesite="strict",
        path="/",
    )


def last_folder(request: Request) -> tuple[str | None, str]:
    try:
        data = json.loads(request.cookies.get(LAST_FOLDER) or "{}")
        section = data.get("section") if data.get("section") in FOLDER_SECTIONS else "chat"
        return (data.get("slug") or None), section
    except (ValueError, AttributeError):
        return None, "chat"

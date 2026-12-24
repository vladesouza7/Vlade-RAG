"""ASGI application of DocMind."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import httpx2
from fastapi import FastAPI, Request
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException
from starlette.responses import JSONResponse, Response

from docmind import __version__
from docmind.config import Config
from docmind.errors import friendly
from docmind.rag import RagError, new_client
from docmind.routes import auth, chat, docs, folders, graph, search, settings, wiki
from docmind.security import AccessLog, CsrfGuard, SecurityHeaders
from docmind.session import SessionCodec
from docmind.web import HERE, SignedOut, codec, is_htmx, redirect, render


def create_app(cfg: Config, transport: httpx2.AsyncBaseTransport | None = None) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        async with new_client(transport) as client:
            app.state.http = client
            yield

    app = FastAPI(
        title="DocMind",
        version=__version__,
        lifespan=lifespan,
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
    )
    app.state.config = cfg
    app.state.codec = SessionCodec(cfg.secret_key, secure=cfg.cookie_secure)
    app.mount("/static", StaticFiles(directory=str(HERE / "static")), name="static")

    @app.get("/health")
    async def health() -> JSONResponse:
        return JSONResponse({"status": "ok", "version": __version__})

    for module in (auth, folders, settings, chat, docs, search, wiki, graph):
        app.include_router(module.router)

    @app.exception_handler(SignedOut)
    async def signed_out(request: Request, _: SignedOut) -> Response:
        return redirect(request, "/")

    @app.exception_handler(RagError)
    async def rag_error(request: Request, exc: RagError) -> Response:
        """A RagError that a route did not handle. A 401 ends the session."""
        if exc.status == 401:
            response = redirect(
                request,
                "/",
                toast_kind="error",
                toast_text="A chave de acesso é inválida ou expirou. Conecte de novo.",
            )
            codec(request).clear(response)
            return response
        # htmx does not swap a 5xx response: static/js/app.js shows its data-message as a toast.
        name = "partials/error.html" if is_htmx(request) else "error.html"
        return render(request, name, {"message": friendly(exc)}, status_code=502)

    @app.exception_handler(HTTPException)
    async def http_error(request: Request, exc: HTTPException) -> Response:
        message = "Página não encontrada." if exc.status_code == 404 else str(exc.detail)
        if is_htmx(request):
            return render(
                request, "partials/error.html", {"message": message}, status_code=exc.status_code
            )
        return render(request, "error.html", {"message": message}, status_code=exc.status_code)

    # The first middleware added is the innermost.
    app.add_middleware(CsrfGuard)
    app.add_middleware(SecurityHeaders)
    app.add_middleware(AccessLog)
    return app


def dev_app() -> FastAPI:
    """Factory for ``uvicorn --factory --reload`` (make dev), configured from the environment."""
    from docmind.config import load

    return create_app(load())

"""Pure ASGI middlewares: they do not buffer, so a streamed answer passes through at once."""

from __future__ import annotations

import logging
import time
from urllib.parse import urlsplit

from starlette.responses import PlainTextResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

log = logging.getLogger("docmind")

# Alpine.js evaluates its directives with Function(): 'unsafe-eval' is the cost of the standard
# build. No inline <script> runs: 'unsafe-inline' applies to styles only (htmx and Alpine set them).
CSP = (
    "default-src 'self'; script-src 'self' 'unsafe-eval'; style-src 'self' 'unsafe-inline'; "
    "img-src 'self' data: blob:; font-src 'self'; connect-src 'self'; object-src 'none'; "
    "base-uri 'self'; form-action 'self'; frame-ancestors 'none'"
)
SECURITY_HEADERS = [
    (b"content-security-policy", CSP.encode()),
    (b"x-content-type-options", b"nosniff"),
    (b"referrer-policy", b"same-origin"),
    (b"x-frame-options", b"DENY"),
    (b"permissions-policy", b"camera=(), microphone=(), geolocation=()"),
]
UNSAFE = frozenset({"POST", "PUT", "PATCH", "DELETE"})


class SecurityHeaders:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            return await self.app(scope, receive, send)

        async def wrapped(message: Message) -> None:
            if message["type"] == "http.response.start":
                names = {h for h, _ in SECURITY_HEADERS}
                headers = [(k, v) for k, v in message.get("headers", []) if k.lower() not in names]
                message["headers"] = headers + SECURITY_HEADERS
            await send(message)

        await self.app(scope, receive, wrapped)


class CsrfGuard:
    """Refuse a state-changing request that does not come from a page of this server.

    The session cookie is SameSite=Strict. As a second barrier, a POST, PUT, PATCH or DELETE must
    carry a header that a cross-site form cannot set (``HX-Request`` from htmx or
    ``X-DocMind: 1`` from fetch), and its ``Origin``, when present, must be this host.
    """

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope["method"] not in UNSAFE:
            return await self.app(scope, receive, send)
        headers = {k.decode("latin-1"): v.decode("latin-1") for k, v in scope["headers"]}
        host = headers.get("host", "")
        origin = headers.get("origin")
        fetch_site = headers.get("sec-fetch-site")
        marked = headers.get("hx-request") == "true" or headers.get("x-docmind") == "1"
        same_origin = origin is None or urlsplit(origin).netloc == host
        if not marked or not same_origin or fetch_site == "cross-site":
            log.warning(
                "csrf refused method=%s path=%s origin=%s", scope["method"], scope["path"], origin
            )
            response = PlainTextResponse("Requisição recusada.", status_code=403)
            return await response(scope, receive, send)
        await self.app(scope, receive, send)


class AccessLog:
    """Log method, path, status and duration. Never log the query string: it can hold text."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        start = time.perf_counter()
        status = 0

        async def wrapped(message: Message) -> None:
            nonlocal status
            if message["type"] == "http.response.start":
                status = message["status"]
            await send(message)

        try:
            await self.app(scope, receive, wrapped)
        finally:
            ms = int((time.perf_counter() - start) * 1000)
            log.info(
                "http method=%s path=%s status=%s ms=%d", scope["method"], scope["path"], status, ms
            )

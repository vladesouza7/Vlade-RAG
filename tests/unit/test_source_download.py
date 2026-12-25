"""Origin URI policy of the write tool (ARCHITECTURE section 15, MCP_SPEC section 5.7)."""

from __future__ import annotations

import asyncio
import socket
from types import SimpleNamespace
from typing import Any
from uuid import uuid4

import httpx2
import pytest

from vlade_rag.core.application.deps import Limits, SourcePolicy
from vlade_rag.core.domain import (
    InvalidArgument,
    ProviderUnavailable,
    QuotaExceeded,
    Role,
    TenantContext,
)
from vlade_rag.ingestion.sources import download as sources


def deps(allowed: tuple[str, ...] = (), max_bytes: int = 1024) -> Any:
    return SimpleNamespace(
        object_storage=SimpleNamespace(),
        sources=SourcePolicy(allowed_domains=allowed, max_bytes=max_bytes),
        limits=Limits(max_upload_bytes=10_000),
    )


def ctx() -> TenantContext:
    return TenantContext(uuid4(), uuid4(), frozenset({Role.ADMIN}), "mcp")


@pytest.mark.parametrize(
    ("host", "allowed", "expected"),
    [
        ("example.com", ["example.com"], True),
        ("docs.example.com", ["example.com"], True),
        ("example.com.br", ["example.com"], False),
        ("EXAMPLE.COM.", ["example.com"], True),
        ("example.com", [], False),
        ("example.com", ["", "other.com"], False),
    ],
)
def test_host_allowed(host: str, allowed: list[str], expected: bool) -> None:
    assert sources.host_allowed(host, allowed) is expected


@pytest.mark.anyio
@pytest.mark.parametrize(
    "uri", ["http://example.com/a.md", "ftp://example.com/a.md", "file:///a.md"]
)
async def test_only_https_and_s3_are_accepted(uri: str) -> None:
    with pytest.raises(InvalidArgument, match="s3:// or https://"):
        await sources.read_source(deps(("example.com",)), ctx(), uri)


@pytest.mark.anyio
async def test_https_needs_an_allowlist() -> None:
    with pytest.raises(InvalidArgument, match="ALLOWED_DOMAINS"):
        await sources.read_source(deps(), ctx(), "https://example.com/a.md")


@pytest.mark.anyio
async def test_https_refuses_a_host_outside_the_allowlist() -> None:
    with pytest.raises(InvalidArgument, match="not in the allowed domains"):
        await sources.read_source(deps(("good.com",)), ctx(), "https://example.com/a.md")


@pytest.mark.anyio
async def test_https_refuses_a_private_address() -> None:
    with pytest.raises(InvalidArgument, match="private or link-local"):
        await sources.read_source(deps(("localhost",)), ctx(), "https://localhost/a.md")


@pytest.mark.anyio
async def test_https_refuses_another_port() -> None:
    with pytest.raises(InvalidArgument, match="port 443"):
        await sources.read_source(deps(("example.com",)), ctx(), "https://example.com:8443/a.md")


PUBLIC_V4 = "93.184.216.34"
PUBLIC_V6 = "2606:2800:220:1:248:1893:25c8:1946"


class _Server:
    """A mock transport that records each request and can refuse some addresses."""

    def __init__(self, refuse: tuple[str, ...] = (), status: int = 200) -> None:
        self.refuse = refuse
        self.status = status
        self.requests: list[httpx2.Request] = []

    def __call__(self, request: httpx2.Request) -> httpx2.Response:
        self.requests.append(request)
        if request.url.host in self.refuse:
            raise httpx2.ConnectError("connection refused", request=request)
        return httpx2.Response(
            self.status,
            headers={"content-type": "text/markdown; charset=utf-8"},
            content=b"abcdef",
        )


def _serve(monkeypatch: pytest.MonkeyPatch, server: _Server) -> None:
    real = httpx2.AsyncClient

    def client(**kwargs: Any) -> httpx2.AsyncClient:
        return real(transport=httpx2.MockTransport(server), **kwargs)

    monkeypatch.setattr(sources.httpx2, "AsyncClient", client)


def _resolve(monkeypatch: pytest.MonkeyPatch, *answers: tuple[str, ...]) -> list[str]:
    """Make each DNS lookup return the next answer. Return the names looked up."""
    lookups: list[str] = []

    async def getaddrinfo(host: str, port: int, **kwargs: Any) -> list[Any]:
        lookups.append(host)
        answer = answers[min(len(lookups), len(answers)) - 1]
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (ip, port)) for ip in answer]

    loop = asyncio.get_running_loop()
    monkeypatch.setattr(loop, "getaddrinfo", getaddrinfo)
    return lookups


@pytest.mark.anyio
async def test_https_download(monkeypatch: pytest.MonkeyPatch) -> None:
    server = _Server()
    _serve(monkeypatch, server)
    _resolve(monkeypatch, (PUBLIC_V4,))
    content = await sources.read_source(
        deps(("example.com",)), ctx(), "https://docs.example.com/a.md?v=1"
    )
    assert content.data == b"abcdef" and content.mime_type == "text/markdown"
    (request,) = server.requests
    assert str(request.url) == f"https://{PUBLIC_V4}/a.md?v=1"
    assert request.headers["host"] == "docs.example.com"
    assert request.extensions["sni_hostname"] == "docs.example.com"


@pytest.mark.anyio
async def test_https_connects_to_the_checked_address_only(monkeypatch: pytest.MonkeyPatch) -> None:
    """DNS rebinding: a second answer with an internal address never reaches the client."""
    server = _Server()
    _serve(monkeypatch, server)
    lookups = _resolve(monkeypatch, (PUBLIC_V4,), ("127.0.0.1",))
    await sources.read_source(deps(("example.com",)), ctx(), "https://example.com/a.md")
    assert lookups == ["example.com"]
    assert [request.url.host for request in server.requests] == [PUBLIC_V4]


@pytest.mark.anyio
async def test_https_tries_the_next_checked_address(monkeypatch: pytest.MonkeyPatch) -> None:
    server = _Server(refuse=(PUBLIC_V6,))
    _serve(monkeypatch, server)
    _resolve(monkeypatch, (PUBLIC_V6, PUBLIC_V6, PUBLIC_V4))
    content = await sources.read_source(deps(("example.com",)), ctx(), "https://example.com/a.md")
    assert content.data == b"abcdef"
    assert [request.url.host for request in server.requests] == [PUBLIC_V6, PUBLIC_V4]
    assert server.requests[0].url.netloc == f"[{PUBLIC_V6}]".encode()


@pytest.mark.anyio
async def test_https_unreachable_when_no_address_connects(monkeypatch: pytest.MonkeyPatch) -> None:
    _serve(monkeypatch, _Server(refuse=(PUBLIC_V4,)))
    _resolve(monkeypatch, (PUBLIC_V4,))
    with pytest.raises(ProviderUnavailable, match="not reachable"):
        await sources.read_source(deps(("example.com",)), ctx(), "https://example.com/a.md")


@pytest.mark.anyio
async def test_https_refuses_a_host_with_one_private_address(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    server = _Server()
    _serve(monkeypatch, server)
    _resolve(monkeypatch, (PUBLIC_V4, "10.0.0.5"))
    with pytest.raises(InvalidArgument, match="private or link-local"):
        await sources.read_source(deps(("example.com",)), ctx(), "https://example.com/a.md")
    assert server.requests == []


@pytest.mark.anyio
async def test_https_refuses_a_redirect(monkeypatch: pytest.MonkeyPatch) -> None:
    _serve(monkeypatch, _Server(status=302))
    _resolve(monkeypatch, (PUBLIC_V4,))
    with pytest.raises(InvalidArgument, match="must not redirect"):
        await sources.read_source(deps(("example.com",)), ctx(), "https://example.com/a.md")


@pytest.mark.anyio
async def test_https_size_limit(monkeypatch: pytest.MonkeyPatch) -> None:
    _serve(monkeypatch, _Server())
    _resolve(monkeypatch, (PUBLIC_V4,))
    with pytest.raises(QuotaExceeded):
        await sources.read_source(
            deps(("example.com",), max_bytes=4), ctx(), "https://example.com/a.md"
        )


class _Storage:
    bucket = "bucket"

    def __init__(self) -> None:
        self.key = ""

    async def get(self, ctx: TenantContext, key: str) -> bytes:
        self.key = key
        return b"conteudo"


@pytest.mark.anyio
async def test_s3_reads_an_object_of_the_tenant() -> None:
    tenant = ctx()
    storage = _Storage()
    dependencies = deps()
    dependencies.object_storage = storage
    uri = f"s3://bucket/{tenant.tenant_id}/imports/a.md"
    content = await sources.read_source(dependencies, tenant, uri)
    assert content.data == b"conteudo" and storage.key == "imports/a.md"


@pytest.mark.anyio
@pytest.mark.parametrize(
    "uri",
    ["s3://bucket/a.md", "s3://other/00000000-0000-4000-8000-000000000000/a.md", "s3://bucket/"],
)
async def test_s3_refuses_a_foreign_object(uri: str) -> None:
    dependencies = deps()
    dependencies.object_storage = _Storage()
    with pytest.raises(InvalidArgument):
        await sources.read_source(dependencies, ctx(), uri)

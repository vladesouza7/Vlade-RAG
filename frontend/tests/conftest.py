"""Test fixtures: DocMind against a fake Vlade-RAG API (httpx2.MockTransport).

``FakeApi`` keeps the state of the API in memory. A screen test adds the routes it needs with
``fake.route(method, regex)``; the handler gets the request and the regex match.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from typing import Any

import httpx2
import pytest
from fastapi.testclient import TestClient

from docmind.app import create_app
from docmind.config import Config

API = "http://rag.test"
KEY = "vrag_test_key_123456"
Handler = Callable[[httpx2.Request, re.Match[str]], httpx2.Response]


def problem(status: int, detail: str, code: str = "error") -> httpx2.Response:
    return httpx2.Response(status, json={"title": detail, "detail": detail, "code": code})


@dataclass
class FakeApi:
    keys: dict[str, list[str]] = field(default_factory=lambda: {KEY: ["admin"]})
    kbs: list[dict[str, Any]] = field(default_factory=list)
    documents: dict[str, list[dict[str, Any]]] = field(default_factory=dict)
    active_jobs: dict[str, int] = field(default_factory=dict)
    calls: list[tuple[str, str]] = field(default_factory=list)
    routes: list[tuple[str, re.Pattern[str], Handler]] = field(default_factory=list)
    down: bool = False

    def add_kb(self, slug: str, name: str | None = None, **extra: Any) -> dict[str, Any]:
        kb = {
            "id": f"kb-{slug}",
            "slug": slug,
            "name": name or slug.title(),
            "document_count": 0,
            "config": {},
            "created_at": "2026-12-01T12:00:00Z",
            **extra,
        }
        self.kbs.append(kb)
        self.documents.setdefault(slug, [])
        return kb

    def route(self, method: str, pattern: str) -> Callable[[Handler], Handler]:
        def register(fn: Handler) -> Handler:
            self.routes.insert(0, (method, re.compile(pattern + "$"), fn))
            return fn

        return register

    def kb(self, slug: str) -> dict[str, Any] | None:
        return next((k for k in self.kbs if k["slug"] == slug), None)

    # ------------------------------------------------------------------ transport

    def __call__(self, request: httpx2.Request) -> httpx2.Response:
        path = request.url.path
        self.calls.append((request.method, path))
        if self.down:
            raise httpx2.ConnectError("down", request=request)
        if path == "/health/live":
            return httpx2.Response(200, json={"status": "ok"})
        auth = request.headers.get("authorization", "")
        roles = self.keys.get(auth.removeprefix("Bearer "))
        if roles is None:
            return problem(401, "Invalid API key.", "unauthorized")
        for method, pattern, fn in self.routes:
            if method == request.method and (m := pattern.match(path)):
                return fn(request, m)
        return self.builtin(request, path, roles)

    def builtin(self, request: httpx2.Request, path: str, roles: list[str]) -> httpx2.Response:
        method = request.method
        if path == "/v1/me":
            return httpx2.Response(200, json={"tenant_id": "t1", "roles": roles})
        if path == "/v1/usage":
            return httpx2.Response(
                200,
                json={
                    "documents": 3,
                    "bytes": 2048,
                    "requests_today": 7,
                    "quotas": {"documents": 100, "bytes": None, "requests_per_day": 1000},
                },
            )
        if path == "/v1/knowledge-bases" and method == "GET":
            return httpx2.Response(200, json=self.kbs)
        if path == "/v1/knowledge-bases" and method == "POST":
            if "admin" not in roles:
                return problem(403, "Forbidden.")
            body = json.loads(request.content)
            if self.kb(body["slug"]):
                return problem(409, "Knowledge base already exists.")
            kb = self.add_kb(body["slug"], body["name"], config=body.get("config") or {})
            return httpx2.Response(201, json=kb)
        if m := re.fullmatch(r"/v1/knowledge-bases/([^/]+)", path):
            kb = self.kb(m.group(1))
            if kb is None:
                return problem(404, "Knowledge base not found.")
            if method == "GET":
                return httpx2.Response(200, json=kb)
            if method == "DELETE":
                if "admin" not in roles:
                    return problem(403, "Forbidden.")
                confirm = request.url.params.get("confirm") == "true"
                active = self.active_jobs.get(kb["slug"], 0)
                if confirm and active:
                    return problem(409, "The knowledge base has pending or running jobs.")
                docs = self.documents.get(kb["slug"], [])
                out = {
                    "executed": confirm,
                    "knowledge_base_id": kb["id"],
                    "slug": kb["slug"],
                    "active_jobs": active,
                    "audit_event_id": None,
                    "will_delete": {
                        "documents": len(docs),
                        "versions": len(docs),
                        "chunks": 4 * len(docs),
                        "embeddings": 4 * len(docs),
                        "stored_objects": len(docs),
                        "wiki_pages": 0,
                    },
                }
                if confirm:
                    self.kbs.remove(kb)
                    self.documents.pop(kb["slug"], None)
                return httpx2.Response(200, json=out)
        return problem(404, f"No fake route for {method} {path}.")


@pytest.fixture
def fake() -> FakeApi:
    return FakeApi()


@pytest.fixture
def cfg() -> Config:
    return Config(api_url=API, secret_key="test-secret-key-0123456789")


@pytest.fixture
def client(fake: FakeApi, cfg: Config) -> Iterator[TestClient]:
    app = create_app(cfg, transport=httpx2.MockTransport(fake))
    with TestClient(app, base_url="http://docmind.test", follow_redirects=False) as c:
        yield c


HTMX = {"HX-Request": "true"}


@pytest.fixture
def signed_in(client: TestClient) -> TestClient:
    """A client with a session for KEY (an admin key)."""
    res = client.post("/connect", data={"api_key": KEY}, headers=HTMX)
    assert res.status_code == 204, res.text
    return client

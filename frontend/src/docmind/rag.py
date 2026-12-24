"""Client of the Vlade-RAG REST API (packages/python/vlade_rag/api/routes/v1.py).

Every call raises ``RagError`` on failure. The JSON bodies come back as plain ``dict`` and
``list``: the templates read them as they are, and docs/ARCHITECTURE.md section 14.1 of Vlade-RAG
describes the fields.
"""

from __future__ import annotations

import json
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any
from urllib.parse import quote

import httpx2

log = logging.getLogger("docmind")

# The API accepts files up to 50 MiB (max_upload_bytes).
MAX_UPLOAD = 50 << 20

JSON = dict[str, Any]


class RagError(Exception):
    """An error of the API in the RFC 9457 format, or a failure to reach it (status 0)."""

    def __init__(self, status: int, code: str, message: str, retryable: bool = False) -> None:
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message
        self.retryable = retryable


def new_client(transport: httpx2.AsyncBaseTransport | None = None) -> httpx2.AsyncClient:
    return httpx2.AsyncClient(
        transport=transport,
        # An answer starts only after the search and the first token of the model: it can take
        # long. When streaming, the read limit applies to the gap between two chunks.
        timeout=httpx2.Timeout(connect=10.0, read=300.0, write=60.0, pool=10.0),
        # The API (uvicorn) closes idle connections after 5 s. A POST on one of them fails and is
        # not retried: close idle connections before that.
        limits=httpx2.Limits(keepalive_expiry=4.0),
        follow_redirects=False,
        trust_env=False,
    )


def _error(res: httpx2.Response) -> RagError:
    try:
        body = res.json()
        return RagError(
            res.status_code,
            str(body.get("code") or "error"),
            str(body.get("detail") or body.get("title") or res.reason_phrase),
            bool(body.get("retryable")),
        )
    except (ValueError, AttributeError):
        return RagError(res.status_code, "http_error", f"{res.status_code} {res.reason_phrase}")


def _kb(slug: str) -> str:
    return f"/v1/knowledge-bases/{quote(slug, safe='')}"


class Rag:
    """The API seen with one key, on one server."""

    def __init__(self, client: httpx2.AsyncClient, base_url: str, api_key: str) -> None:
        self.client = client
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key

    # ------------------------------------------------------------------ transport

    def _headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.api_key}"} if self.api_key else {}

    async def request(self, method: str, path: str, **kwargs: Any) -> Any:
        try:
            res = await self.client.request(
                method, self.base_url + path, headers=self._headers(), **kwargs
            )
        except httpx2.HTTPError as e:
            log.warning("api unreachable err=%r path=%s", e, path)
            raise RagError(0, "unreachable", "Could not reach the API server.", True) from e
        if res.status_code >= 400:
            raise _error(res)
        return res.json() if res.content else None

    # ------------------------------------------------------------------ server and key

    async def health(self) -> JSON:
        return await self.request("GET", "/health/live")

    async def ready(self) -> JSON:
        return await self.request("GET", "/health/ready")

    async def me(self) -> JSON:
        """Roles of the key. Old servers answer 404."""
        return await self.request("GET", "/v1/me")

    async def usage(self) -> JSON:
        return await self.request("GET", "/v1/usage")

    # ------------------------------------------------------------------ knowledge bases

    async def list_kbs(self) -> list[JSON]:
        return await self.request("GET", "/v1/knowledge-bases")

    async def get_kb(self, slug: str) -> JSON:
        return await self.request("GET", _kb(slug))

    async def create_kb(self, slug: str, name: str, config: JSON | None = None) -> JSON:
        body: JSON = {"slug": slug, "name": name}
        if config:
            body["config"] = config
        return await self.request("POST", "/v1/knowledge-bases", json=body)

    async def delete_kb(self, slug: str, *, confirm: bool) -> JSON:
        """Without ``confirm``: a preview, nothing changes (ADR-0037 of Vlade-RAG)."""
        return await self.request(
            "DELETE", _kb(slug), params={"confirm": "true" if confirm else "false"}
        )

    # ------------------------------------------------------------------ documents and jobs

    async def upload(
        self,
        slug: str,
        filename: str,
        data: bytes,
        content_type: str,
        *,
        title: str | None = None,
        external_id: str | None = None,
        metadata: JSON | None = None,
    ) -> JSON:
        form: dict[str, str] = {}
        if title:
            form["title"] = title
        if external_id:
            form["external_id"] = external_id
        if metadata:
            form["metadata"] = json.dumps(metadata)
        return await self.request(
            "POST",
            f"{_kb(slug)}/documents",
            files={"file": (filename, data, content_type or "application/octet-stream")},
            data=form,
        )

    async def list_documents(self, slug: str, limit: int = 100, offset: int = 0) -> list[JSON]:
        return await self.request(
            "GET", f"{_kb(slug)}/documents", params={"limit": limit, "offset": offset}
        )

    async def list_all_documents(self, slug: str, cap: int = 5000) -> list[JSON]:
        """Every document of the base, page by page (up to ``cap``)."""
        out: list[JSON] = []
        for offset in range(0, cap, 100):
            page = await self.list_documents(slug, 100, offset)
            out.extend(page)
            if len(page) < 100:
                break
        return out

    async def get_document(self, slug: str, document_id: str, include_text: bool = False) -> JSON:
        return await self.request(
            "GET",
            f"{_kb(slug)}/documents/{quote(document_id, safe='')}",
            params={"include_text": "true" if include_text else "false"},
        )

    async def delete_document(self, slug: str, document_id: str, *, confirm: bool) -> JSON:
        return await self.request(
            "DELETE",
            f"{_kb(slug)}/documents/{quote(document_id, safe='')}",
            params={"confirm": "true" if confirm else "false"},
        )

    async def get_job(self, job_id: str) -> JSON:
        return await self.request("GET", f"/v1/jobs/{quote(job_id, safe='')}")

    # ------------------------------------------------------------------ search and answers

    async def search(
        self,
        slug: str,
        query: str,
        top_k: int = 8,
        rerank: bool | None = None,
        filters: JSON | None = None,
    ) -> JSON:
        return await self.request(
            "POST",
            f"{_kb(slug)}/search",
            json={"query": query, "top_k": top_k, "rerank": rerank, "filters": filters},
        )

    async def query(
        self,
        slug: str,
        question: str,
        top_k: int | None = None,
        language: str | None = None,
        filters: JSON | None = None,
    ) -> JSON:
        return await self.request(
            "POST",
            f"{_kb(slug)}/query",
            json={
                "question": question,
                "top_k": top_k,
                "language": language,
                "filters": filters,
                "stream": False,
            },
        )

    @asynccontextmanager
    async def query_stream(self, slug: str, body: JSON) -> AsyncIterator[httpx2.Response]:
        """Open the Server-Sent Events of an answer (events delta, replace, citations, done,
        error). The caller reads ``aiter_raw()``. Raise ``RagError`` before the stream starts."""
        request = self.client.build_request(
            "POST",
            self.base_url + f"{_kb(slug)}/query",
            headers=self._headers(),
            json={**body, "stream": True},
        )
        try:
            res = await self.client.send(request, stream=True)
        except httpx2.HTTPError as e:
            log.warning("api unreachable err=%r path=query-stream", e)
            raise RagError(0, "unreachable", "Could not reach the API server.", True) from e
        try:
            if res.status_code >= 400:
                await res.aread()
                raise _error(res)
            yield res
        finally:
            await res.aclose()

    # ------------------------------------------------------------------ LLM-Wiki (ADR-0033)

    async def wiki_pages(self, slug: str) -> list[JSON]:
        return await self.request("GET", f"{_kb(slug)}/wiki/pages")

    async def wiki_page(self, slug: str, path: str) -> JSON:
        return await self.request("GET", f"{_kb(slug)}/wiki/pages/{quote(path, safe='/')}")

    async def wiki_synthesize(self, slug: str, subject: str, path: str | None = None) -> JSON:
        body: JSON = {"subject": subject}
        if path:
            body["path"] = path
        return await self.request("POST", f"{_kb(slug)}/wiki/synthesize", json=body)

    async def wiki_lint(self, slug: str) -> JSON:
        return await self.request("POST", f"{_kb(slug)}/wiki/lint")

    # ------------------------------------------------------------------ knowledge graph (ADR-0032)

    async def graph_search(
        self, slug: str, query: str, mode: str | None = None, top_k: int | None = None
    ) -> JSON:
        return await self.request(
            "POST",
            f"{_kb(slug)}/graph/search",
            json={"query": query, "mode": mode, "top_k": top_k},
        )

    async def graph_reindex(self, slug: str, *, confirm: bool) -> JSON:
        return await self.request(
            "POST",
            f"{_kb(slug)}/graph/reindex",
            params={"confirm": "true" if confirm else "false"},
        )

    async def graph_enable(self, slug: str, settings: JSON, *, confirm: bool) -> JSON:
        """Turn on the graph of a folder that exists (ADR-0039 of Vlade-RAG). Without
        ``confirm``: the preview (documents, chunks, build)."""
        return await self.request(
            "POST",
            f"{_kb(slug)}/graph/enable",
            json=settings,
            params={"confirm": "true" if confirm else "false"},
        )

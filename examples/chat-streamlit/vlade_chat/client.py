"""Small HTTP client of the Vlade-RAG REST API, used by the Streamlit chat.

It covers only the routes the chat needs. It keeps no state besides the HTTP connection.
"""

from __future__ import annotations

import json
import time
from collections.abc import Iterator
from dataclasses import dataclass
from typing import Any

import httpx

# Metadata key that the chat writes on each upload. The file filter of the chat uses it.
FILE_KEY = "chat_file_id"
FINAL_JOB_STATUSES = frozenset({"succeeded", "failed", "cancelled"})


class VladeApiError(Exception):
    """An error answer of the API (application/problem+json) or a connection failure."""

    def __init__(self, status: int, code: str, detail: str) -> None:
        super().__init__(f"{status} {code}: {detail}")
        self.status = status
        self.code = code
        self.detail = detail


@dataclass(frozen=True, slots=True)
class StreamEvent:
    """One server-sent event of POST /query with stream=true."""

    name: str  # delta, replace, citations, done or error
    data: Any


def _raise_for_problem(response: httpx.Response) -> None:
    if response.is_success:
        return
    try:
        body = response.json()
    except ValueError:
        body = {}
    code = str(body.get("code") or "http_error") if isinstance(body, dict) else "http_error"
    detail = (
        str(body.get("detail") or body.get("title") or response.text)
        if isinstance(body, dict)
        else response.text
    )
    raise VladeApiError(response.status_code, code, detail)


def parse_sse(lines: Iterator[str]) -> Iterator[StreamEvent]:
    """Turn ``event:``/``data:`` lines into events. A blank line ends each event."""
    name, data = "message", []
    for line in lines:
        if not line:
            if data:
                yield StreamEvent(name, json.loads("\n".join(data)))
            name, data = "message", []
        elif line.startswith("event:"):
            name = line[len("event:") :].strip()
        elif line.startswith("data:"):
            data.append(line[len("data:") :].strip())
    if data:
        yield StreamEvent(name, json.loads("\n".join(data)))


class VladeClient:
    def __init__(
        self,
        base_url: str,
        api_key: str,
        *,
        timeout: float = 120.0,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self.http = httpx.Client(
            base_url=base_url.rstrip("/"),
            headers={"Authorization": f"Bearer {api_key}"},
            timeout=timeout,
            transport=transport,
        )

    def close(self) -> None:
        self.http.close()

    def _request(self, method: str, url: str, **kwargs: Any) -> Any:
        try:
            response = self.http.request(method, url, **kwargs)
        except httpx.HTTPError as exc:
            raise VladeApiError(0, "connection_error", str(exc)) from exc
        _raise_for_problem(response)
        return response.json() if response.content else None

    # ------------------------------------------------------------------ server

    def ready(self) -> bool:
        try:
            return self.http.get("/health/ready").is_success
        except httpx.HTTPError:
            return False

    # ---------------------------------------------------------- knowledge bases

    def list_knowledge_bases(self) -> list[dict[str, Any]]:
        return list(self._request("GET", "/v1/knowledge-bases"))

    def create_knowledge_base(
        self, slug: str, name: str, config: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        """``config`` is partial: the server merges it over its default configuration."""
        body: dict[str, Any] = {"slug": slug, "name": name}
        if config:
            body["config"] = config
        return dict(self._request("POST", "/v1/knowledge-bases", json=body))

    # ---------------------------------------------------------------- documents

    def list_documents(self, kb: str, *, limit: int = 200) -> list[dict[str, Any]]:
        params = {"limit": limit}
        return list(self._request("GET", f"/v1/knowledge-bases/{kb}/documents", params=params))

    def upload(
        self, kb: str, filename: str, data: bytes, mime_type: str | None, file_id: str
    ) -> dict[str, Any]:
        """Send one file. The answer has ``job``, ``document_id`` and ``skipped``."""
        files = {"file": (filename, data, mime_type or "application/octet-stream")}
        form = {"metadata": json.dumps({FILE_KEY: file_id})}
        url = f"/v1/knowledge-bases/{kb}/documents"
        return dict(self._request("POST", url, files=files, data=form))

    def job(self, job_id: str) -> dict[str, Any]:
        return dict(self._request("GET", f"/v1/jobs/{job_id}"))

    def wait_job(
        self, job_id: str, *, timeout: float = 180.0, interval: float = 1.5
    ) -> dict[str, Any]:
        """Poll the job until it ends or the timeout passes. Returns the last job state."""
        deadline = time.monotonic() + timeout
        job = self.job(job_id)
        while job["status"] not in FINAL_JOB_STATUSES and time.monotonic() < deadline:
            time.sleep(interval)
            job = self.job(job_id)
        return job

    def document_text(self, kb: str, document_id: str) -> str | None:
        url = f"/v1/knowledge-bases/{kb}/documents/{document_id}"
        params = {"include_text": "true", "max_chars": 100_000}
        doc = self._request("GET", url, params=params)
        return None if doc.get("text") is None else str(doc["text"])

    def delete_document(self, kb: str, document_id: str) -> dict[str, Any]:
        url = f"/v1/knowledge-bases/{kb}/documents/{document_id}"
        return dict(self._request("DELETE", url, params={"confirm": "true"}))

    # ------------------------------------------------------- LLM-Wiki (ADR-0033)

    def wiki_pages(self, kb: str) -> list[dict[str, Any]]:
        """The OKF pages of the wiki, with ``content`` (frontmatter and body)."""
        return list(self._request("GET", f"/v1/knowledge-bases/{kb}/wiki/pages"))

    def wiki_synthesize(self, kb: str, subject: str, path: str | None = None) -> dict[str, Any]:
        """Ask the model of the base for a wiki page about ``subject``, with citations."""
        body: dict[str, Any] = {"subject": subject}
        if path:
            body["path"] = path
        url = f"/v1/knowledge-bases/{kb}/wiki/synthesize"
        return dict(self._request("POST", url, json=body))

    def wiki_lint(self, kb: str) -> dict[str, Any]:
        return dict(self._request("POST", f"/v1/knowledge-bases/{kb}/wiki/lint"))

    # ------------------------------------------------- knowledge graph (ADR-0032)

    def graph_search(
        self, kb: str, query: str, *, mode: str | None = None, top_k: int | None = None
    ) -> dict[str, Any]:
        """Entities, relations and supporting chunks of the knowledge graph of the base."""
        body: dict[str, Any] = {"query": query}
        if mode:
            body["mode"] = mode
        if top_k:
            body["top_k"] = top_k
        url = f"/v1/knowledge-bases/{kb}/graph/search"
        return dict(self._request("POST", url, json=body))

    # -------------------------------------------------------------------- query

    def query(
        self,
        kb: str,
        question: str,
        *,
        filters: dict[str, Any] | None = None,
        top_k: int | None = None,
    ) -> dict[str, Any]:
        body = _query_body(question, filters, top_k, stream=False)
        return dict(self._request("POST", f"/v1/knowledge-bases/{kb}/query", json=body))

    def query_stream(
        self,
        kb: str,
        question: str,
        *,
        filters: dict[str, Any] | None = None,
        top_k: int | None = None,
    ) -> Iterator[StreamEvent]:
        body = _query_body(question, filters, top_k, stream=True)
        url = f"/v1/knowledge-bases/{kb}/query"
        try:
            with self.http.stream("POST", url, json=body) as response:
                if not response.is_success:
                    response.read()
                    _raise_for_problem(response)
                yield from parse_sse(response.iter_lines())
        except httpx.HTTPError as exc:
            raise VladeApiError(0, "connection_error", str(exc)) from exc


def _query_body(
    question: str, filters: dict[str, Any] | None, top_k: int | None, *, stream: bool
) -> dict[str, Any]:
    body: dict[str, Any] = {"question": question, "stream": stream}
    if filters:
        body["filters"] = filters
    if top_k:
        body["top_k"] = top_k
    return body


def graph_kb_config(
    provider: str, model: str, max_output_tokens: int | None = None
) -> dict[str, Any]:
    """Partial base configuration that turns on the knowledge graph (ADR-0032).

    The extraction model reads every chunk of every document. The ``graph`` retriever puts the
    graph in the RRF fusion of each chat answer, next to the default retrievers. A model that
    always reasons needs a larger ``max_output_tokens``: the reasoning uses output tokens.
    """
    graph: dict[str, Any] = {"enabled": True, "provider": provider.strip(), "model": model.strip()}
    if max_output_tokens:
        graph["max_output_tokens"] = max_output_tokens
    return {"graph": graph, "retrieval": {"retrievers": ["dense", "lexical", "graph"]}}


def file_filter(selected: list[str], selectable: list[str]) -> dict[str, Any] | None:
    """Metadata filter for the files the user marked.

    ``None`` when every file the chat sent is marked: the query then uses the whole base,
    including documents sent by other means.
    """
    if set(selected) >= set(selectable):
        return None
    return {FILE_KEY: {"in": sorted(selected)}}

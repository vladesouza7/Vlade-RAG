"""Adapters for any OpenAI-compatible API (OpenAI, OpenRouter, vLLM, LM Studio, and others)."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import AsyncIterator, Sequence
from typing import Any

from vlade_rag.core.domain import (
    Generation,
    GenerationDelta,
    GenerationParams,
    InvalidArgument,
    Message,
    ProviderUnavailable,
    TokenUsage,
)
from vlade_rag.integrations.external.http import ProviderHttpClient, parse_sse_data

logger = logging.getLogger(__name__)


class ModelCatalog:
    """The request parameters that each model accepts, from ``GET /models``.

    OpenRouter lists them per model in ``supported_parameters``. The list is read once per
    process. When the read fails, the next call tries again.
    """

    def __init__(self, http: ProviderHttpClient) -> None:
        self.http = http
        self._parameters: dict[str, frozenset[str]] | None = None
        self._lock = asyncio.Lock()

    async def accepts(self, model: str, parameter: str) -> bool | None:
        """Whether ``model`` accepts ``parameter``. None: the list does not tell."""
        async with self._lock:
            if self._parameters is None:
                try:
                    data = await self.http.get_json("/models")
                except (ProviderUnavailable, InvalidArgument) as exc:
                    logger.warning(
                        "model list unavailable provider=%s err=%s", self.http.provider, exc
                    )
                    return None
                self._parameters = {
                    str(m["id"]): frozenset(str(p) for p in m["supported_parameters"])
                    for m in (data.get("data") or [] if isinstance(data, dict) else [])
                    if isinstance(m, dict)
                    and "id" in m
                    and isinstance(m.get("supported_parameters"), list)
                }
        params = self._parameters.get(model)
        return None if params is None else parameter in params


class OpenAICompatibleEmbeddingProvider:
    max_batch_size = 256

    def __init__(
        self,
        http: ProviderHttpClient,
        provider: str,
        model: str,
        dimension: int,
        *,
        send_dimensions: bool = False,
    ) -> None:
        self.http = http
        self.provider = provider
        self.model = model
        self.dimension = dimension
        self.send_dimensions = send_dimensions

    async def embed_documents(self, texts: Sequence[str]) -> list[list[float]]:
        if not texts:
            return []
        payload: dict[str, Any] = {"model": self.model, "input": list(texts)}
        if self.send_dimensions:
            payload["dimensions"] = self.dimension
        data = await self.http.post_json("/embeddings", payload)
        items = sorted(data.get("data", []), key=lambda d: int(d.get("index", 0)))
        vectors = [[float(x) for x in item["embedding"]] for item in items]
        if len(vectors) != len(texts):
            raise InvalidArgument(f"{self.provider} returned a different number of embeddings.")
        if any(len(v) != self.dimension for v in vectors):
            raise InvalidArgument(
                f"Model '{self.model}' returned vectors with a dimension different from "
                f"{self.dimension}."
            )
        return vectors

    async def embed_query(self, text: str) -> list[float]:
        return (await self.embed_documents([text]))[0]


class OpenAICompatibleLLM:
    def __init__(
        self,
        http: ProviderHttpClient,
        name: str,
        reasoning: dict[str, Any] | None = None,
        catalog: ModelCatalog | None = None,
    ) -> None:
        """``reasoning`` goes into each request as is. Only OpenRouter reads it. With a
        ``catalog``, a model that the catalog lists without ``reasoning`` does not get it."""
        self.http = http
        self.name = name
        self.reasoning = reasoning
        self.catalog = catalog

    def _payload(
        self, messages: Sequence[Message], params: GenerationParams, stream: bool
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "model": params.model,
            "messages": [{"role": m.role, "content": m.content} for m in messages],
            "temperature": params.temperature,
            "max_tokens": params.max_output_tokens,
            "stream": stream,
        }
        if params.stop:
            payload["stop"] = list(params.stop)
        if self.reasoning is not None:
            payload["reasoning"] = dict(self.reasoning)
        if stream:
            payload["stream_options"] = {"include_usage": True}
        return payload

    async def _body(
        self, messages: Sequence[Message], params: GenerationParams, stream: bool
    ) -> dict[str, Any]:
        payload = self._payload(messages, params, stream)
        # OpenRouter passes "reasoning" on even to a model without it, and the output can break:
        # qwen3-235b-a22b-2507 on DeepInfra wrote a blank line after each word.
        if (
            "reasoning" in payload
            and self.catalog is not None
            and await self.catalog.accepts(params.model, "reasoning") is False
        ):
            del payload["reasoning"]
        return payload

    @staticmethod
    def _usage(data: dict[str, Any]) -> TokenUsage | None:
        usage = data.get("usage")
        if not usage:
            return None
        return TokenUsage(
            int(usage.get("prompt_tokens", 0)), int(usage.get("completion_tokens", 0))
        )

    async def generate(self, messages: Sequence[Message], params: GenerationParams) -> Generation:
        data = await self.http.post_json(
            "/chat/completions", await self._body(messages, params, False)
        )
        choice = (data.get("choices") or [{}])[0]
        return Generation(
            text=str((choice.get("message") or {}).get("content") or ""),
            model=str(data.get("model", params.model)),
            usage=self._usage(data) or TokenUsage(),
            finish_reason=choice.get("finish_reason"),
        )

    async def stream(
        self, messages: Sequence[Message], params: GenerationParams
    ) -> AsyncIterator[GenerationDelta]:
        payload = await self._body(messages, params, True)
        async with self.http.stream_lines("/chat/completions", payload) as lines:
            async for line in lines:
                data = parse_sse_data(line)
                if data is None:
                    continue
                usage = self._usage(data)
                for choice in data.get("choices") or []:
                    text = (choice.get("delta") or {}).get("content") or ""
                    if text:
                        yield GenerationDelta(text=str(text))
                if usage is not None:
                    yield GenerationDelta(text="", usage=usage)

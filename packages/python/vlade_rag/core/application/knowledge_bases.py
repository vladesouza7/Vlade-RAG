"""Knowledge base use cases."""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass, replace
from typing import Any

from pydantic import ValidationError

from vlade_rag.core.application.deps import Dependencies
from vlade_rag.core.application.ingestion import knowledge_base_prefix
from vlade_rag.core.application.semantic_cache import SemanticCache
from vlade_rag.core.domain import (
    AuditEvent,
    InvalidArgument,
    KnowledgeBase,
    KnowledgeBaseConfig,
    KnowledgeBaseDeletionReport,
    Role,
    TenantContext,
)

_SLUG = re.compile(r"^[a-z0-9][a-z0-9-]{0,62}$")


@dataclass(frozen=True, slots=True)
class KnowledgeBaseSummary:
    knowledge_base: KnowledgeBase
    document_count: int


class CreateKnowledgeBase:
    def __init__(self, deps: Dependencies) -> None:
        self.deps = deps

    async def execute(
        self,
        ctx: TenantContext,
        *,
        slug: str,
        name: str,
        config: KnowledgeBaseConfig | Mapping[str, Any] | None = None,
    ) -> KnowledgeBase:
        """``config`` may be partial: it is merged over the server default configuration."""
        ctx.require(Role.ADMIN)
        if not _SLUG.match(slug):
            raise InvalidArgument(
                "The slug must have 1 to 63 characters: lowercase letters, digits and hyphens."
            )
        if not name.strip():
            raise InvalidArgument("The name must not be empty.")
        kb = await self.deps.repository.create_knowledge_base(
            ctx, slug=slug, name=name.strip(), config=self.resolve_config(config)
        )
        space = await self.deps.repository.get_embedding_space(ctx, kb.active_embedding_space_id)
        await self.deps.vector_index.ensure_space(ctx, space)
        await self.deps.audit_log.record(
            ctx,
            AuditEvent(
                tenant_id=ctx.tenant_id,
                principal_id=ctx.principal_id,
                interface=ctx.interface,
                action="knowledge_base.create",
                outcome="success",
                resource_type="knowledge_base",
                resource_id=str(kb.id),
                details={"slug": slug},
            ),
        )
        return kb

    def resolve_config(
        self, config: KnowledgeBaseConfig | Mapping[str, Any] | None
    ) -> KnowledgeBaseConfig:
        if isinstance(config, KnowledgeBaseConfig):
            return config
        merged = _deep_merge(self.deps.default_kb_config, config or {})
        try:
            return KnowledgeBaseConfig.model_validate(merged)
        except ValidationError as exc:
            raise InvalidArgument(f"Invalid knowledge base configuration: {exc}") from exc


def _deep_merge(base: Mapping[str, Any], override: Mapping[str, Any]) -> dict[str, Any]:
    out = dict(base)
    for key, value in override.items():
        if isinstance(value, Mapping) and isinstance(out.get(key), Mapping):
            out[key] = _deep_merge(out[key], value)
        else:
            out[key] = value
    return out


class ListKnowledgeBases:
    def __init__(self, deps: Dependencies) -> None:
        self.deps = deps

    async def execute(self, ctx: TenantContext) -> list[KnowledgeBaseSummary]:
        ctx.require(Role.READER)
        kbs = await self.deps.repository.list_knowledge_bases(ctx)
        return [
            KnowledgeBaseSummary(kb, await self.deps.repository.count_documents(ctx, kb.id))
            for kb in kbs
        ]


class GetKnowledgeBase:
    def __init__(self, deps: Dependencies) -> None:
        self.deps = deps

    async def execute(self, ctx: TenantContext, slug: str) -> KnowledgeBaseSummary:
        ctx.require(Role.READER)
        kb = await self.deps.repository.get_knowledge_base(ctx, slug)
        return KnowledgeBaseSummary(kb, await self.deps.repository.count_documents(ctx, kb.id))


class DeleteKnowledgeBase:
    """Delete a base and everything it holds (ADR-0037).

    Without ``confirm`` the use case returns a preview and changes nothing. With ``confirm`` it
    refuses a base with a pending or running job (``Conflict``). The database goes first: after it
    the base no longer exists for any reader. Then the original files, the vector index of the
    active space, the graph, the wiki pages and the semantic cache go. A wiki page is keyed by the
    slug: without this step, a new base with the same slug would show the old pages.
    """

    def __init__(self, deps: Dependencies) -> None:
        self.deps = deps

    async def execute(
        self, ctx: TenantContext, *, knowledge_base: str, confirm: bool
    ) -> KnowledgeBaseDeletionReport:
        ctx.require(Role.ADMIN)
        repo = self.deps.repository
        kb = await repo.get_knowledge_base(ctx, knowledge_base)
        wiki = self.deps.wiki_store
        wiki_paths = await wiki.list(ctx, kb.slug) if wiki is not None else ()
        space = await repo.get_embedding_space(ctx, kb.active_embedding_space_id)
        report = await repo.delete_knowledge_base(ctx, kb.id, dry_run=not confirm)
        graph_documents = 0
        if confirm:
            await self.deps.object_storage.delete_prefix(ctx, knowledge_base_prefix(kb.id))
            await self.deps.vector_index.drop_space(ctx, space)
            await repo.delete_embedding_space(ctx, space.id)
            if self.deps.graph_index is not None:
                # The graph may hold documents even if the base turned the graph off later.
                graph_documents = await self.deps.graph_index.delete_knowledge_base(ctx, kb)
            if wiki is not None:
                for path in wiki_paths:
                    await wiki.delete(ctx, kb.slug, path)
            cache = self.deps.semantic_cache.cache
            if cache is not None:
                await cache.delete_prefix(ctx, SemanticCache.prefix(kb.id))
        event_id = await self.deps.audit_log.record(
            ctx,
            AuditEvent(
                tenant_id=ctx.tenant_id,
                principal_id=ctx.principal_id,
                interface=ctx.interface,
                action="knowledge_base.delete",
                outcome="success" if confirm else "preview",
                resource_type="knowledge_base",
                resource_id=str(kb.id),
                details={
                    "slug": kb.slug,
                    "documents": report.documents,
                    "chunks": report.chunks,
                    "wiki_pages": len(wiki_paths),
                    "graph_documents": graph_documents,
                },
                trace_id=ctx.trace_id,
            ),
        )
        return replace(
            report,
            wiki_pages=len(wiki_paths),
            graph_documents=graph_documents,
            audit_event_id=event_id,
        )

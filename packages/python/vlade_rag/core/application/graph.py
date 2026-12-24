"""Knowledge graph use cases (phase 6, ADR-0032).

The graph is optional per base (``graph.enabled``) and per server (``Dependencies.graph_index``).
Ingestion enqueues a ``graph_index`` job after a version is published. The graph job never marks
the document version as failed: the vector index of that version stays valid.

The extraction model writes one name per chunk, so the same entity can come back as
"Barba Azul", "Barba-Azul" and "O Barba-Azul". The graph search joins these spellings into one
entity (``merge_name_variants``). It changes only the result, never the stored graph: a merge in
the store would be undone when LightRAG rebuilds an entity from its cache after a deletion.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, replace
from uuid import UUID

from pydantic import ValidationError

from vlade_rag.core.application import semconv as sc
from vlade_rag.core.application.deps import Dependencies
from vlade_rag.core.application.reindex import count_published_chunks
from vlade_rag.core.application.search import (
    Search,
    _load,
    published_graph_hits,
    require_graph,
)
from vlade_rag.core.domain import (
    AuditEvent,
    IngestionJob,
    InvalidArgument,
    JobKind,
    KnowledgeBase,
    KnowledgeBaseConfig,
    Metadata,
    NotFound,
    Role,
    ScoredChunk,
    TenantContext,
)
from vlade_rag.core.ports import GraphEntity, GraphRelation

# Job input key of the graph job. It is not "version_id" on purpose: a failed graph job must not
# mark the document version as failed.
GRAPH_VERSION_KEY = "graph_version_id"
GRAPH_MODES = ("local", "global", "hybrid", "mix", "naive")

# LightRAG joins the descriptions of one entity with this separator.
DESCRIPTION_SEP = "<SEP>"
# A leading article does not make a different entity: "O Barba-Azul" is "Barba-Azul".
_ARTICLES = frozenset({"o", "a", "os", "as", "the", "el", "la", "los", "las"})
# Spaces, the hyphen, the Unicode hyphens and dashes (U+2010 to U+2015), the underscore and the dot.
_JOINERS = re.compile(r"[\s\-\u2010-\u2015_.]+")


def name_key(name: str) -> str:
    """The spelling-free key of an entity name: no case, accents, hyphens, spaces or article."""
    text = unicodedata.normalize("NFKD", name)
    text = "".join(c for c in text if not unicodedata.combining(c)).casefold()
    words = _JOINERS.sub(" ", text).split()
    if len(words) > 1 and words[0] in _ARTICLES:
        words = words[1:]
    return "".join(words)


def _join(texts: list[str], split: str, sep: str) -> str:
    """Join the parts of ``texts`` (cut at ``split``) with ``sep``, each part once, in order."""
    seen: list[str] = []
    for text in texts:
        for part in text.split(split):
            part = part.strip()
            if part and part not in seen:
                seen.append(part)
    return sep.join(seen)


def _has_article(name: str) -> bool:
    words = name.split()
    return len(words) > 1 and words[0].casefold() in _ARTICLES


def merge_name_variants(
    entities: tuple[GraphEntity, ...], relations: tuple[GraphRelation, ...]
) -> tuple[tuple[GraphEntity, ...], tuple[GraphRelation, ...]]:
    """Join the entities whose names differ only in spelling, and their relations.

    The kept name is the one with the most relations in the result, then a name without a
    leading article, then the first one. The kept entity has the type of that name and the
    descriptions of all the spellings. Relations point to the kept name; a relation between two
    spellings of one entity goes away, and relations between the same two entities become one.
    The order of the result does not change: each group sits where its first spelling was.
    """
    degree: dict[str, int] = {}
    for r in relations:
        degree[r.source] = degree.get(r.source, 0) + 1
        degree[r.target] = degree.get(r.target, 0) + 1
    groups: dict[str, list[GraphEntity]] = {}
    for e in entities:
        groups.setdefault(name_key(e.name) or e.name, []).append(e)

    canonical: dict[str, str] = {}
    merged: list[GraphEntity] = []
    for key, group in groups.items():
        kept = min(
            enumerate(group),
            key=lambda item: (-degree.get(item[1].name, 0), _has_article(item[1].name), item[0]),
        )[1]
        canonical[key] = kept.name
        if len(group) == 1:
            merged.append(kept)
            continue
        others = [e.description for e in group if e is not kept]
        description = _join([kept.description, *others], DESCRIPTION_SEP, DESCRIPTION_SEP)
        merged.append(GraphEntity(name=kept.name, type=kept.type, description=description))

    def name_of(name: str) -> str:
        return canonical.get(name_key(name) or name, name)

    pairs: dict[tuple[str, str], list[GraphRelation]] = {}
    for r in relations:
        source, target = name_of(r.source), name_of(r.target)
        if source == target:
            continue
        if (source, target) != (r.source, r.target):
            r = GraphRelation(source, target, r.keywords, r.description, r.weight)
        pairs.setdefault((min(source, target), max(source, target)), []).append(r)
    joined = tuple(
        group[0]
        if len(group) == 1
        else GraphRelation(
            source=group[0].source,
            target=group[0].target,
            keywords=_join([r.keywords for r in group], ",", ", "),
            description=_join([r.description for r in group], DESCRIPTION_SEP, DESCRIPTION_SEP),
            weight=sum(r.weight for r in group),
        )
        for group in pairs.values()
    )
    return tuple(merged), joined


async def enqueue_graph_index(
    deps: Dependencies,
    ctx: TenantContext,
    kb: KnowledgeBase,
    document_id: UUID,
    version_id: UUID,
) -> IngestionJob | None:
    """Enqueue the graph job of a published version. None when the base has no graph."""
    if deps.graph_index is None or not kb.config.graph.enabled:
        return None
    return await deps.job_queue.enqueue(
        ctx,
        kind=JobKind.GRAPH_INDEX,
        knowledge_base_id=kb.id,
        input={"document_id": str(document_id), GRAPH_VERSION_KEY: str(version_id)},
    )


class GraphIndexRunner:
    """Worker side of a ``graph_index`` job."""

    def __init__(self, deps: Dependencies) -> None:
        self.deps = deps

    async def run(self, ctx: TenantContext, job: IngestionJob) -> Metadata:
        repo = self.deps.repository
        if job.knowledge_base_id is None:
            raise InvalidArgument("The job has no knowledge base.")
        kb = await repo.get_knowledge_base_by_id(ctx, job.knowledge_base_id)
        graph = require_graph(self.deps, kb)
        document_id = UUID(str(job.input["document_id"]))
        version_id = UUID(str(job.input[GRAPH_VERSION_KEY]))
        try:
            current = await repo.get_current_version(ctx, document_id)
        except NotFound:
            removed = await graph.delete_document(ctx, kb, document_id)
            return {"document_id": str(document_id), "skipped": True, "removed": removed}
        if current is None or current.id != version_id:
            # A newer version was published; its own graph job replaces this one.
            return {"document_id": str(document_id), "skipped": True}
        chunks = await repo.list_chunks(ctx, version_id)
        limit = kb.config.graph.max_chunks_per_document
        if len(chunks) > limit:
            raise InvalidArgument(
                f"The document has {len(chunks)} chunks; graph.max_chunks_per_document is {limit}."
            )
        with self.deps.tracer.span(
            "graph.index", {sc.SPAN_KIND: sc.CHAIN, "vlade.chunks": len(chunks)}
        ):
            indexed = await graph.index_document(ctx, kb, document_id, version_id, chunks)
        return {
            "document_id": str(document_id),
            "version_id": str(version_id),
            "chunks": indexed,
            "skipped": False,
        }


@dataclass(frozen=True, slots=True)
class GraphSearchView:
    knowledge_base: KnowledgeBase
    entities: tuple[GraphEntity, ...]
    relations: tuple[GraphRelation, ...]
    chunks: list[ScoredChunk]
    trace_id: str | None


class SearchGraph:
    """Explore the graph of a base: entities, relations and the chunks that support them."""

    def __init__(self, deps: Dependencies) -> None:
        self.deps = deps

    async def execute(
        self,
        ctx: TenantContext,
        *,
        knowledge_base: str,
        text: str,
        mode: str | None = None,
        top_k: int | None = None,
    ) -> GraphSearchView:
        ctx.require(Role.READER)
        kb = await self.deps.repository.get_knowledge_base(ctx, knowledge_base)
        graph = require_graph(self.deps, kb)
        cfg = kb.config.graph
        search = Search(self.deps)
        query = search.validate_text(text)
        if mode is not None and mode not in GRAPH_MODES:
            raise InvalidArgument(f"mode must be one of: {', '.join(GRAPH_MODES)}.")
        k = cfg.top_k if top_k is None else top_k
        if not 1 <= k <= 200:
            raise InvalidArgument("top_k must be between 1 and 200.")
        with self.deps.tracer.span("graph.search", {sc.SPAN_KIND: sc.RETRIEVER, "vlade.top_k": k}):
            result = await graph.search(ctx, kb, query, mode=mode or cfg.mode, top_k=k)
        hits = await published_graph_hits(self.deps, ctx, kb, result.chunk_hits, None)
        chunks = await _load(self.deps, ctx, hits[: self.deps.limits.max_top_k], "graph")
        entities, relations = merge_name_variants(result.entities, result.relations)
        return GraphSearchView(
            knowledge_base=kb,
            entities=entities[:k],
            relations=relations[:k],
            chunks=chunks,
            trace_id=self.deps.tracer.current_trace_id(),
        )


@dataclass(frozen=True, slots=True)
class GraphReindexResult:
    executed: bool
    documents: int
    jobs: int
    job_ids: tuple[UUID, ...] = ()


class ReindexGraph:
    """Enqueue a graph job for every published document of the base.

    Use it after the graph is enabled on a base with documents, or after a change of the
    extraction model. Without ``confirm`` it only counts the documents. With it, the result has
    the id of each job, so the client can follow the progress with ``GET /v1/jobs/{id}``.
    """

    def __init__(self, deps: Dependencies) -> None:
        self.deps = deps

    async def execute(
        self, ctx: TenantContext, *, knowledge_base: str, confirm: bool
    ) -> GraphReindexResult:
        ctx.require(Role.ADMIN)
        repo = self.deps.repository
        kb = await repo.get_knowledge_base(ctx, knowledge_base)
        require_graph(self.deps, kb)
        current = await repo.list_current_versions(ctx, kb.id)
        if not confirm:
            return GraphReindexResult(executed=False, documents=len(current), jobs=0)
        job_ids = await _enqueue_all(self.deps, ctx, kb)
        jobs = len(job_ids)
        await self.deps.audit_log.record(
            ctx,
            AuditEvent(
                tenant_id=ctx.tenant_id,
                principal_id=ctx.principal_id,
                interface=ctx.interface,
                action="graph.reindex",
                outcome="success",
                resource_type="knowledge_base",
                resource_id=str(kb.id),
                details={"documents": len(current), "jobs": jobs},
                trace_id=ctx.trace_id,
            ),
        )
        return GraphReindexResult(
            executed=True, documents=len(current), jobs=jobs, job_ids=tuple(job_ids)
        )


async def _enqueue_all(deps: Dependencies, ctx: TenantContext, kb: KnowledgeBase) -> list[UUID]:
    """One graph job per published document of the base. Returns the ids of the jobs."""
    job_ids: list[UUID] = []
    for document, version in await deps.repository.list_current_versions(ctx, kb.id):
        job = await enqueue_graph_index(deps, ctx, kb, document.id, version.id)
        if job is not None:
            job_ids.append(job.id)
    return job_ids


# ---------------------------------------------------------------- turn the graph on and off

# Settings that change what the extraction model writes. A change needs a new extraction.
_EXTRACTION_FIELDS = ("provider", "model", "max_output_tokens")


@dataclass(frozen=True, slots=True)
class GraphSettingsResult:
    """Result of ``EnableGraph`` and ``DisableGraph``.

    In a preview (``executed`` false), ``knowledge_base`` holds the configuration the call would
    store, and nothing changed. ``chunks`` is the number of extraction calls a build costs.
    """

    executed: bool
    knowledge_base: KnowledgeBase
    changed: bool
    documents: int
    chunks: int
    build: bool
    jobs: int = 0
    job_ids: tuple[UUID, ...] = ()


def _with_graph(
    kb: KnowledgeBase, graph: dict[str, object], *, in_chat: bool
) -> KnowledgeBaseConfig:
    """The configuration of ``kb`` with ``graph`` merged over its graph settings and the
    ``graph`` retriever added (``in_chat``) or removed. ``InvalidArgument`` when it is invalid."""
    retrievers: list[str] = [r for r in kb.config.retrieval.retrievers if r != "graph"]
    if in_chat:
        retrievers.append("graph")
    if not retrievers:
        raise InvalidArgument(
            "The 'graph' retriever is the only retriever of the base; it cannot leave the chat."
        )
    data = kb.config.model_dump(mode="json")
    data["graph"] = {**data["graph"], **graph}
    data["retrieval"]["retrievers"] = retrievers
    try:
        return KnowledgeBaseConfig.model_validate(data)
    except ValidationError as exc:
        raise InvalidArgument(f"Invalid graph configuration: {exc.errors()[0]['msg']}") from exc


class EnableGraph:
    """Turn on the knowledge graph of a base that already exists, and build it (ADR-0039).

    Without ``confirm`` it returns a preview: the configuration it would store, the published
    documents and chunks, and whether it would build the graph. With ``confirm`` it stores the
    configuration, records an audit event and, when ``build`` is true, enqueues one graph job
    per published document, as ``ReindexGraph`` does.

    ``use_in_chat`` adds the ``graph`` retriever, so ``query`` and ``search`` use the graph.
    ``build`` None means: build when the graph was off or an extraction setting changed. A call
    on a base whose graph is on, with only ``use_in_chat``, costs no extraction.
    """

    def __init__(self, deps: Dependencies) -> None:
        self.deps = deps

    async def execute(
        self,
        ctx: TenantContext,
        *,
        knowledge_base: str,
        provider: str | None = None,
        model: str | None = None,
        max_output_tokens: int | None = None,
        mode: str | None = None,
        use_in_chat: bool = True,
        build: bool | None = None,
        confirm: bool = False,
    ) -> GraphSettingsResult:
        ctx.require(Role.ADMIN)
        if self.deps.graph_index is None:
            raise InvalidArgument("The knowledge graph is not configured on this server.")
        if mode is not None and mode not in GRAPH_MODES:
            raise InvalidArgument(f"mode must be one of: {', '.join(GRAPH_MODES)}.")
        repo = self.deps.repository
        kb = await repo.get_knowledge_base(ctx, knowledge_base)
        changes: dict[str, object] = {"enabled": True}
        for name, value in (
            ("provider", provider),
            ("model", model),
            ("max_output_tokens", max_output_tokens),
            ("mode", mode),
        ):
            if value is not None:
                changes[name] = value.strip() if isinstance(value, str) else value
        config = _with_graph(kb, changes, in_chat=use_in_chat)
        before, after = kb.config.graph, config.graph
        extraction_changed = any(
            getattr(before, f) != getattr(after, f) for f in _EXTRACTION_FIELDS
        )
        do_build = (not before.enabled or extraction_changed) if build is None else build
        documents = len(await repo.list_current_versions(ctx, kb.id))
        chunks = await count_published_chunks(self.deps, ctx, kb.id)
        changed = config != kb.config
        if not confirm:
            return GraphSettingsResult(
                executed=False,
                knowledge_base=replace(kb, config=config),
                changed=changed,
                documents=documents,
                chunks=chunks,
                build=do_build,
            )
        updated = await repo.update_knowledge_base_config(ctx, kb.id, config) if changed else kb
        job_ids = await _enqueue_all(self.deps, ctx, updated) if do_build else []
        await self.deps.audit_log.record(
            ctx,
            AuditEvent(
                tenant_id=ctx.tenant_id,
                principal_id=ctx.principal_id,
                interface=ctx.interface,
                action="graph.enable",
                outcome="success",
                resource_type="knowledge_base",
                resource_id=str(kb.id),
                details={
                    "provider": after.provider,
                    "model": after.model,
                    "in_chat": use_in_chat,
                    "changed": changed,
                    "documents": documents,
                    "jobs": len(job_ids),
                },
                trace_id=ctx.trace_id,
            ),
        )
        return GraphSettingsResult(
            executed=True,
            knowledge_base=updated,
            changed=changed,
            documents=documents,
            chunks=chunks,
            build=do_build,
            jobs=len(job_ids),
            job_ids=tuple(job_ids),
        )


class DisableGraph:
    """Turn off the knowledge graph of a base (ADR-0039).

    It sets ``graph.enabled`` to false and removes the ``graph`` retriever. The graph data stays
    in the graph database: ``DeleteDocument`` and ``DeleteKnowledgeBase`` still remove it.
    Ingestion stops enqueueing graph jobs, so a later ``EnableGraph`` builds the graph again.
    The call costs nothing and changes no document, so it has no preview.
    """

    def __init__(self, deps: Dependencies) -> None:
        self.deps = deps

    async def execute(self, ctx: TenantContext, *, knowledge_base: str) -> GraphSettingsResult:
        ctx.require(Role.ADMIN)
        repo = self.deps.repository
        kb = await repo.get_knowledge_base(ctx, knowledge_base)
        config = _with_graph(kb, {"enabled": False}, in_chat=False)
        changed = config != kb.config
        updated = await repo.update_knowledge_base_config(ctx, kb.id, config) if changed else kb
        await self.deps.audit_log.record(
            ctx,
            AuditEvent(
                tenant_id=ctx.tenant_id,
                principal_id=ctx.principal_id,
                interface=ctx.interface,
                action="graph.disable",
                outcome="success",
                resource_type="knowledge_base",
                resource_id=str(kb.id),
                details={"changed": changed},
                trace_id=ctx.trace_id,
            ),
        )
        return GraphSettingsResult(
            executed=True,
            knowledge_base=updated,
            changed=changed,
            documents=0,
            chunks=0,
            build=False,
        )

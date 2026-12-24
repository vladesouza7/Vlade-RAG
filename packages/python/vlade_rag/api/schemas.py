"""Request and response models of the REST API."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from vlade_rag.core.application import (
    EvaluationResult,
    GraphSearchView,
    GraphSettingsResult,
    KnowledgeBaseSummary,
    ReindexResult,
    UsageView,
    WikiPageView,
)
from vlade_rag.core.domain import (
    Answer,
    AuditEvent,
    Citation,
    DeletionReport,
    Document,
    DocumentVersion,
    IngestionJob,
    KnowledgeBaseConfig,
    KnowledgeBaseDeletionReport,
    Role,
    ScoredChunk,
    TenantContext,
)


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid")


class KnowledgeBaseCreate(_Model):
    slug: str = Field(min_length=1, max_length=63)
    name: str = Field(min_length=1, max_length=200)
    config: dict[str, Any] | None = Field(
        default=None, description="Partial configuration, merged over the server default."
    )


class KnowledgeBaseOut(_Model):
    id: UUID
    slug: str
    name: str
    language: str
    document_count: int
    config: KnowledgeBaseConfig

    @classmethod
    def of(cls, summary: KnowledgeBaseSummary) -> KnowledgeBaseOut:
        kb = summary.knowledge_base
        return cls(
            id=kb.id,
            slug=kb.slug,
            name=kb.name,
            language=kb.language,
            document_count=summary.document_count,
            config=kb.config,
        )


class StepOut(_Model):
    name: str
    status: str
    attempt: int
    error: dict[str, Any] | None = None
    started_at: datetime | None = None
    finished_at: datetime | None = None


class JobOut(_Model):
    id: UUID
    kind: str
    status: str
    knowledge_base_id: UUID | None
    input: dict[str, Any]
    result: dict[str, Any] | None
    error: dict[str, Any] | None
    attempt: int
    steps: list[StepOut]
    created_at: datetime | None
    started_at: datetime | None
    finished_at: datetime | None

    @classmethod
    def of(cls, job: IngestionJob) -> JobOut:
        return cls(
            id=job.id,
            kind=job.kind.value,
            status=job.status.value,
            knowledge_base_id=job.knowledge_base_id,
            input=dict(job.input),
            result=None if job.result is None else dict(job.result),
            error=None if job.error is None else dict(job.error),
            attempt=job.attempt,
            steps=[
                StepOut(
                    name=s.name,
                    status=s.status.value,
                    attempt=s.attempt,
                    error=None if s.error is None else dict(s.error),
                    started_at=s.started_at,
                    finished_at=s.finished_at,
                )
                for s in job.steps
            ],
            created_at=job.created_at,
            started_at=job.started_at,
            finished_at=job.finished_at,
        )


class ReindexIn(_Model):
    mode: Literal["embeddings", "full"]
    # Partial configurations merged over the current one (ADR-0027).
    embeddings: dict[str, Any] | None = None
    chunking: dict[str, Any] | None = None
    confirm: bool = False


class ReindexOut(_Model):
    executed: bool
    knowledge_base: str
    mode: str
    documents: int
    chunks: int
    estimated_embedding_calls: int
    embeddings: dict[str, Any] | None
    chunking: dict[str, Any] | None
    job: JobOut | None

    @classmethod
    def of(cls, result: ReindexResult) -> ReindexOut:
        p = result.preview
        return cls(
            executed=result.executed,
            knowledge_base=p.knowledge_base,
            mode=p.mode,
            documents=p.documents,
            chunks=p.chunks,
            estimated_embedding_calls=p.estimated_embedding_calls,
            embeddings=None if p.embeddings is None else p.embeddings.model_dump(mode="json"),
            chunking=None if p.chunking is None else p.chunking.model_dump(mode="json"),
            job=None if result.job is None else JobOut.of(result.job),
        )


class EvaluationIn(_Model):
    knowledge_base: str
    dataset: str = Field(min_length=1, max_length=100)
    metrics: list[str] | None = None
    k: int | None = Field(default=None, ge=1)


class EvaluationOut(_Model):
    job: JobOut
    dataset: str
    items: int
    k: int
    metrics: list[str]

    @classmethod
    def of(cls, result: EvaluationResult) -> EvaluationOut:
        return cls(
            job=JobOut.of(result.job),
            dataset=result.dataset,
            items=result.items,
            k=result.k,
            metrics=list(result.metrics),
        )


class SyncIn(_Model):
    cursor: str | None = None
    limit: int | None = Field(default=None, ge=1, le=1000)


class SyncOut(_Model):
    ingested: int
    next_cursor: str | None = None


class IngestOut(_Model):
    job: JobOut
    document_id: UUID
    skipped: bool


class DocumentOut(_Model):
    id: UUID
    title: str
    mime_type: str
    source_type: str
    source_uri: str | None
    external_id: str | None
    metadata: dict[str, Any]
    version: int | None
    status: str | None
    created_at: datetime | None
    updated_at: datetime | None
    text: str | None = None
    truncated: bool = False

    @classmethod
    def of(
        cls,
        doc: Document,
        version: DocumentVersion | None,
        text: str | None = None,
        truncated: bool = False,
    ) -> DocumentOut:
        return cls(
            id=doc.id,
            title=doc.title,
            mime_type=doc.mime_type,
            source_type=doc.source_type,
            source_uri=doc.source_uri,
            external_id=doc.external_id,
            metadata=dict(doc.metadata),
            version=None if version is None else version.version,
            status=None if version is None else version.status.value,
            created_at=doc.created_at,
            updated_at=doc.updated_at,
            text=text,
            truncated=truncated,
        )


class DeletionOut(_Model):
    executed: bool
    document_id: UUID
    will_delete: dict[str, int]

    @classmethod
    def of(cls, report: DeletionReport) -> DeletionOut:
        return cls(
            executed=report.executed,
            document_id=report.document_id,
            will_delete={
                "versions": report.versions,
                "chunks": report.chunks,
                "embeddings": report.embeddings,
                "stored_objects": report.stored_objects,
            },
        )


class KnowledgeBaseDeletionOut(_Model):
    """Without ``confirm``: a preview. ``active_jobs`` above 0 makes the confirmation fail."""

    executed: bool
    knowledge_base_id: UUID
    slug: str
    active_jobs: int
    will_delete: dict[str, int]
    audit_event_id: UUID | None = None

    @classmethod
    def of(cls, report: KnowledgeBaseDeletionReport) -> KnowledgeBaseDeletionOut:
        return cls(
            executed=report.executed,
            knowledge_base_id=report.knowledge_base_id,
            slug=report.slug,
            active_jobs=report.active_jobs,
            will_delete={
                "documents": report.documents,
                "versions": report.versions,
                "chunks": report.chunks,
                "embeddings": report.embeddings,
                "stored_objects": report.stored_objects,
                "wiki_pages": report.wiki_pages,
            },
            audit_event_id=report.audit_event_id,
        )


class SearchIn(_Model):
    query: str = Field(min_length=1)
    top_k: int = Field(default=8, ge=1)
    filters: dict[str, Any] | None = None
    rerank: bool | None = None


class SearchHit(_Model):
    rank: int
    score: float
    chunk_id: UUID
    document_id: UUID
    document_title: str
    text: str
    page: int | None
    section: str | None
    metadata: dict[str, Any]

    @classmethod
    def of(cls, item: ScoredChunk, rank: int) -> SearchHit:
        c = item.chunk
        return cls(
            rank=rank,
            score=item.score,
            chunk_id=c.id,
            document_id=c.document_id,
            document_title=c.document_title,
            text=c.text,
            page=c.page,
            section=c.section,
            metadata=dict(c.metadata),
        )


class SearchOut(_Model):
    results: list[SearchHit]
    trace_id: str | None


class GraphSearchIn(_Model):
    query: str = Field(min_length=1)
    mode: Literal["local", "global", "hybrid", "mix", "naive"] | None = None
    top_k: int | None = Field(default=None, ge=1, le=200)


class GraphEntityOut(_Model):
    name: str
    type: str
    description: str


class GraphRelationOut(_Model):
    source: str
    target: str
    keywords: str
    description: str
    weight: float


class GraphSearchOut(_Model):
    entities: list[GraphEntityOut]
    relations: list[GraphRelationOut]
    chunks: list[SearchHit]
    trace_id: str | None

    @classmethod
    def of(cls, view: GraphSearchView) -> GraphSearchOut:
        return cls(
            entities=[
                GraphEntityOut(name=e.name, type=e.type, description=e.description)
                for e in view.entities
            ],
            relations=[
                GraphRelationOut(
                    source=r.source,
                    target=r.target,
                    keywords=r.keywords,
                    description=r.description,
                    weight=r.weight,
                )
                for r in view.relations
            ],
            chunks=[SearchHit.of(item, rank) for rank, item in enumerate(view.chunks, start=1)],
            trace_id=view.trace_id,
        )


class GraphReindexOut(_Model):
    executed: bool
    documents: int
    jobs: int
    job_ids: list[UUID] = Field(
        default_factory=list, description="The graph jobs created; empty in a preview."
    )


class GraphEnableIn(_Model):
    """Graph settings to store. An absent field keeps the current value of the base."""

    provider: str | None = Field(default=None, min_length=1)
    model: str | None = Field(default=None, min_length=1)
    max_output_tokens: int | None = Field(default=None, ge=256, le=32768)
    mode: Literal["local", "global", "hybrid", "mix", "naive"] | None = None
    use_in_chat: bool = Field(
        default=True, description="Add the 'graph' retriever, so query and search use the graph."
    )
    build: bool | None = Field(
        default=None,
        description="Enqueue one graph job per document. Null: build when the graph was off or "
        "the provider, the model or max_output_tokens changed.",
    )


class GraphSettingsOut(_Model):
    executed: bool
    changed: bool = Field(description="The configuration is (or would be) different.")
    knowledge_base: str
    graph: dict[str, Any] = Field(description="The graph settings, after the call.")
    retrievers: list[str]
    in_chat: bool
    documents: int
    chunks: int = Field(description="Published chunks: the extraction calls of a build.")
    build: bool
    jobs: int
    job_ids: list[UUID] = Field(default_factory=list)

    @classmethod
    def of(cls, result: GraphSettingsResult) -> GraphSettingsOut:
        config = result.knowledge_base.config
        retrievers = [str(r) for r in config.retrieval.retrievers]
        return cls(
            executed=result.executed,
            changed=result.changed,
            knowledge_base=result.knowledge_base.slug,
            graph=config.graph.model_dump(mode="json"),
            retrievers=retrievers,
            in_chat="graph" in retrievers,
            documents=result.documents,
            chunks=result.chunks,
            build=result.build,
            jobs=result.jobs,
            job_ids=list(result.job_ids),
        )


class MeOut(_Model):
    """The caller, as the credential tells it. ``admin`` includes ``writer``, which includes
    ``reader``."""

    tenant_id: UUID
    principal_id: UUID
    roles: list[str]

    @classmethod
    def of(cls, ctx: TenantContext) -> MeOut:
        order = [Role.READER, Role.WRITER, Role.ADMIN]
        return cls(
            tenant_id=ctx.tenant_id,
            principal_id=ctx.principal_id,
            roles=[r.value for r in sorted(ctx.roles, key=order.index)],
        )


class WikiPageIn(_Model):
    path: str = Field(min_length=1, max_length=256)
    type: str = Field(min_length=1)
    title: str | None = None
    description: str | None = None
    body: str = ""
    tags: list[str] = Field(default_factory=list)


class WikiPageOut(_Model):
    path: str
    type: str
    title: str | None
    description: str | None
    content: str

    @classmethod
    def of(cls, view: WikiPageView) -> WikiPageOut:
        return cls(
            path=view.path,
            type=view.page.type,
            title=view.page.title,
            description=view.page.description,
            content=view.content,
        )


class WikiLintOut(_Model):
    pages: int
    links: int
    problems: list[str]


class WikiSynthesisIn(_Model):
    subject: str = Field(min_length=1)
    path: str | None = Field(default=None, max_length=256)


class QueryIn(_Model):
    question: str = Field(min_length=1)
    top_k: int | None = Field(default=None, ge=1)
    filters: dict[str, Any] | None = None
    language: Literal["pt", "pt-BR", "en"] | None = None
    stream: bool = False


class CitationOut(_Model):
    index: int
    document_id: UUID
    chunk_id: UUID
    document_title: str
    page: int | None
    start_offset: int
    end_offset: int

    @classmethod
    def of(cls, c: Citation) -> CitationOut:
        return cls(
            index=c.index,
            document_id=c.document_id,
            chunk_id=c.chunk_id,
            document_title=c.document_title,
            page=c.page,
            start_offset=c.start_offset,
            end_offset=c.end_offset,
        )


class UsageOut(_Model):
    input_tokens: int
    output_tokens: int


class AnswerOut(_Model):
    answer: str
    grounded: bool
    citations: list[CitationOut]
    model: str
    prompt_name: str
    prompt_version: str
    usage: UsageOut
    trace_id: str | None

    @classmethod
    def of(cls, a: Answer) -> AnswerOut:
        return cls(
            answer=a.text,
            grounded=a.grounded,
            citations=[CitationOut.of(c) for c in a.citations],
            model=a.model,
            prompt_name=a.prompt_name,
            prompt_version=a.prompt_version,
            usage=UsageOut(input_tokens=a.usage.input_tokens, output_tokens=a.usage.output_tokens),
            trace_id=a.trace_id,
        )


class Problem(_Model):
    """RFC 9457 problem details."""

    type: str = "about:blank"
    title: str
    status: int
    detail: str
    code: str
    retryable: bool = False


class QuotasOut(_Model):
    documents: int | None
    bytes: int | None
    requests_per_day: int | None


class TenantUsageOut(_Model):
    documents: int
    bytes: int
    requests_today: int
    quotas: QuotasOut

    @classmethod
    def of(cls, view: UsageView) -> TenantUsageOut:
        return cls(
            documents=view.usage.documents,
            bytes=view.usage.bytes,
            requests_today=view.usage.requests_today,
            quotas=QuotasOut(
                documents=view.quotas.documents,
                bytes=view.quotas.bytes,
                requests_per_day=view.quotas.requests_per_day,
            ),
        )


class AuditEventOut(_Model):
    action: str
    outcome: str
    interface: str
    principal_id: UUID | None
    resource_type: str | None
    resource_id: str | None
    details: dict[str, Any]
    trace_id: str | None
    created_at: datetime | None

    @classmethod
    def of(cls, event: AuditEvent) -> AuditEventOut:
        return cls(
            action=event.action,
            outcome=event.outcome,
            interface=event.interface,
            principal_id=event.principal_id,
            resource_type=event.resource_type,
            resource_id=event.resource_id,
            details=dict(event.details),
            trace_id=event.trace_id,
            created_at=event.created_at,
        )

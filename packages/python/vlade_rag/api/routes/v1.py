"""REST API v1 (docs/ARCHITECTURE.md section 14.1)."""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, File, Form, Query, UploadFile, status
from fastapi.responses import StreamingResponse

from vlade_rag.api.deps import CtxDep, RuntimeDep
from vlade_rag.api.schemas import (
    AnswerOut,
    AuditEventOut,
    CitationOut,
    DeletionOut,
    DocumentOut,
    EvaluationIn,
    EvaluationOut,
    GraphEnableIn,
    GraphReindexOut,
    GraphSearchIn,
    GraphSearchOut,
    GraphSettingsOut,
    IngestOut,
    JobOut,
    KnowledgeBaseCreate,
    KnowledgeBaseDeletionOut,
    KnowledgeBaseOut,
    MeOut,
    QueryIn,
    ReindexIn,
    ReindexOut,
    SearchHit,
    SearchIn,
    SearchOut,
    SyncIn,
    SyncOut,
    TenantUsageOut,
    WikiLintOut,
    WikiPageIn,
    WikiPageOut,
    WikiSynthesisIn,
)
from vlade_rag.core.application import (
    AnswerDelta,
    AnswerFinal,
    AnswerQuery,
    CreateKnowledgeBase,
    DeleteDocument,
    DeleteKnowledgeBase,
    DisableGraph,
    EnableGraph,
    GetDocument,
    GetIngestionStatus,
    GetKnowledgeBase,
    GetUsage,
    GetWikiPage,
    KnowledgeBaseSummary,
    LintWiki,
    ListAuditEvents,
    ListDocuments,
    ListKnowledgeBases,
    ListWikiPages,
    ReindexGraph,
    ReindexKnowledgeBase,
    RunEvaluation,
    Search,
    SearchGraph,
    SubmitIngestion,
    SyncSource,
    SynthesizeWikiPage,
    WriteWikiPage,
)
from vlade_rag.core.domain import InvalidArgument, RawDocument, VladeError, WikiActor, WikiPage

router = APIRouter(prefix="/v1")


@router.get("/knowledge-bases", response_model=list[KnowledgeBaseOut])
async def list_knowledge_bases(ctx: CtxDep, rt: RuntimeDep) -> list[KnowledgeBaseOut]:
    return [KnowledgeBaseOut.of(s) for s in await ListKnowledgeBases(rt.deps).execute(ctx)]


@router.post(
    "/knowledge-bases", response_model=KnowledgeBaseOut, status_code=status.HTTP_201_CREATED
)
async def create_knowledge_base(
    body: KnowledgeBaseCreate, ctx: CtxDep, rt: RuntimeDep
) -> KnowledgeBaseOut:
    kb = await CreateKnowledgeBase(rt.deps).execute(
        ctx, slug=body.slug, name=body.name, config=body.config
    )
    return KnowledgeBaseOut.of(KnowledgeBaseSummary(kb, 0))


@router.get("/knowledge-bases/{kb}", response_model=KnowledgeBaseOut)
async def get_knowledge_base(kb: str, ctx: CtxDep, rt: RuntimeDep) -> KnowledgeBaseOut:
    return KnowledgeBaseOut.of(await GetKnowledgeBase(rt.deps).execute(ctx, kb))


@router.delete("/knowledge-bases/{kb}", response_model=KnowledgeBaseDeletionOut)
async def delete_knowledge_base(
    kb: str, ctx: CtxDep, rt: RuntimeDep, confirm: bool = False
) -> KnowledgeBaseDeletionOut:
    """Without ``confirm``: a preview. With ``confirm``: delete the base and all it holds."""
    report = await DeleteKnowledgeBase(rt.deps).execute(ctx, knowledge_base=kb, confirm=confirm)
    return KnowledgeBaseDeletionOut.of(report)


@router.post(
    "/knowledge-bases/{kb}/documents",
    response_model=IngestOut,
    status_code=status.HTTP_202_ACCEPTED,
)
async def ingest_document(
    kb: str,
    ctx: CtxDep,
    rt: RuntimeDep,
    file: Annotated[UploadFile, File()],
    title: Annotated[str | None, Form()] = None,
    external_id: Annotated[str | None, Form()] = None,
    metadata: Annotated[str | None, Form(description="JSON object")] = None,
) -> IngestOut:
    limit = rt.deps.limits.max_upload_bytes
    data = await file.read(limit + 1)
    try:
        meta: dict[str, Any] = json.loads(metadata) if metadata else {}
    except json.JSONDecodeError as exc:
        raise InvalidArgument("The field 'metadata' must be a JSON object.") from exc
    if not isinstance(meta, dict):
        raise InvalidArgument("The field 'metadata' must be a JSON object.")
    result = await SubmitIngestion(rt.deps).execute(
        ctx,
        knowledge_base=kb,
        raw=RawDocument(
            filename=file.filename or "upload",
            mime_type=file.content_type or "",
            data=data,
            metadata=meta,
        ),
        title=title,
        external_id=external_id,
    )
    return IngestOut(
        job=JobOut.of(result.job), document_id=result.document.id, skipped=result.skipped
    )


@router.get("/knowledge-bases/{kb}/documents", response_model=list[DocumentOut])
async def list_documents(
    kb: str,
    ctx: CtxDep,
    rt: RuntimeDep,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> list[DocumentOut]:
    """Documents of the base, newest first, without text. Page with ``limit`` and ``offset``."""
    views = await ListDocuments(rt.deps).execute(ctx, knowledge_base=kb, limit=limit, offset=offset)
    return [DocumentOut.of(view.document, view.version) for view in views]


@router.get("/knowledge-bases/{kb}/documents/{document_id}", response_model=DocumentOut)
async def get_document(
    kb: str,
    document_id: UUID,
    ctx: CtxDep,
    rt: RuntimeDep,
    include_text: bool = False,
    max_chars: Annotated[int, Query(ge=1000, le=100_000)] = 20_000,
) -> DocumentOut:
    view = await GetDocument(rt.deps).execute(
        ctx,
        knowledge_base=kb,
        document_id=document_id,
        include_text=include_text,
        max_chars=max_chars,
    )
    return DocumentOut.of(view.document, view.version, view.text, view.truncated)


@router.delete("/knowledge-bases/{kb}/documents/{document_id}", response_model=DeletionOut)
async def delete_document(
    kb: str, document_id: UUID, ctx: CtxDep, rt: RuntimeDep, confirm: bool = False
) -> DeletionOut:
    report = await DeleteDocument(rt.deps).execute(
        ctx, knowledge_base=kb, document_id=document_id, confirm=confirm
    )
    return DeletionOut.of(report)


@router.post("/knowledge-bases/{kb}/reindex", response_model=ReindexOut)
async def reindex_knowledge_base(
    kb: str, body: ReindexIn, ctx: CtxDep, rt: RuntimeDep
) -> ReindexOut:
    """Without ``confirm``: a preview. With ``confirm``: a ``reindex`` job (ADR-0027)."""
    result = await ReindexKnowledgeBase(rt.deps).execute(
        ctx,
        knowledge_base=kb,
        mode=body.mode,
        embeddings=body.embeddings,
        chunking=body.chunking,
        confirm=body.confirm,
    )
    return ReindexOut.of(result)


@router.post("/evaluations", response_model=EvaluationOut, status_code=status.HTTP_202_ACCEPTED)
async def run_evaluation(body: EvaluationIn, ctx: CtxDep, rt: RuntimeDep) -> EvaluationOut:
    """Queue a retrieval evaluation of a registered dataset (ADR-0011)."""
    result = await RunEvaluation(rt.deps).execute(
        ctx,
        knowledge_base=body.knowledge_base,
        dataset=body.dataset,
        metrics=body.metrics,
        k=body.k,
    )
    return EvaluationOut.of(result)


@router.post("/knowledge-bases/{kb}/sources/{source}/sync", response_model=SyncOut)
async def sync_source(kb: str, source: str, body: SyncIn, ctx: CtxDep, rt: RuntimeDep) -> SyncOut:
    """Ingest the items of a configured source connector (ADR-0029)."""
    result = await SyncSource(rt.deps).execute(
        ctx,
        source=source,
        knowledge_base=kb,
        cursor=body.cursor,
        limit=body.limit,
    )
    return SyncOut(ingested=result.ingested, next_cursor=result.next_cursor)


@router.get("/me", response_model=MeOut)
async def me(ctx: CtxDep) -> MeOut:
    """Tenant, principal and roles of the credential. A client hides what the roles forbid."""
    return MeOut.of(ctx)


@router.get("/usage", response_model=TenantUsageOut)
async def get_usage(ctx: CtxDep, rt: RuntimeDep) -> TenantUsageOut:
    return TenantUsageOut.of(await GetUsage(rt.deps).execute(ctx))


@router.get("/audit-events", response_model=list[AuditEventOut])
async def list_audit_events(
    ctx: CtxDep,
    rt: RuntimeDep,
    action: str | None = None,
    outcome: str | None = None,
    limit: Annotated[int, Query(ge=1, le=1000)] = 100,
) -> list[AuditEventOut]:
    events = await ListAuditEvents(rt.deps).execute(
        ctx, action=action, outcome=outcome, limit=limit
    )
    return [AuditEventOut.of(e) for e in events]


@router.get("/jobs/{job_id}", response_model=JobOut)
async def get_job(job_id: UUID, ctx: CtxDep, rt: RuntimeDep) -> JobOut:
    return JobOut.of(await GetIngestionStatus(rt.deps).execute(ctx, job_id))


@router.post("/knowledge-bases/{kb}/search", response_model=SearchOut)
async def search(kb: str, body: SearchIn, ctx: CtxDep, rt: RuntimeDep) -> SearchOut:
    result = await Search(rt.deps).execute(
        ctx,
        knowledge_base=kb,
        text=body.query,
        top_k=body.top_k,
        filters=body.filters,
        rerank=body.rerank,
    )
    return SearchOut(
        results=[SearchHit.of(item, rank) for rank, item in enumerate(result.results, start=1)],
        trace_id=result.trace_id,
    )


@router.post("/knowledge-bases/{kb}/graph/search", response_model=GraphSearchOut)
async def graph_search(kb: str, body: GraphSearchIn, ctx: CtxDep, rt: RuntimeDep) -> GraphSearchOut:
    """Entities, relations and supporting chunks of the knowledge graph (phase 6, ADR-0032)."""
    view = await SearchGraph(rt.deps).execute(
        ctx, knowledge_base=kb, text=body.query, mode=body.mode, top_k=body.top_k
    )
    return GraphSearchOut.of(view)


@router.post("/knowledge-bases/{kb}/graph/reindex", response_model=GraphReindexOut)
async def graph_reindex(
    kb: str, ctx: CtxDep, rt: RuntimeDep, confirm: bool = False
) -> GraphReindexOut:
    """Without ``confirm``: the number of documents. With it: one graph job per document."""
    result = await ReindexGraph(rt.deps).execute(ctx, knowledge_base=kb, confirm=confirm)
    return GraphReindexOut(
        executed=result.executed,
        documents=result.documents,
        jobs=result.jobs,
        job_ids=list(result.job_ids),
    )


@router.post("/knowledge-bases/{kb}/graph/enable", response_model=GraphSettingsOut)
async def graph_enable(
    kb: str, body: GraphEnableIn, ctx: CtxDep, rt: RuntimeDep, confirm: bool = False
) -> GraphSettingsOut:
    """Turn on the graph of a base that exists (ADR-0039). Without ``confirm``: a preview with
    the documents and chunks a build reads. With it: store the settings and enqueue the build."""
    result = await EnableGraph(rt.deps).execute(
        ctx,
        knowledge_base=kb,
        provider=body.provider,
        model=body.model,
        max_output_tokens=body.max_output_tokens,
        mode=body.mode,
        use_in_chat=body.use_in_chat,
        build=body.build,
        confirm=confirm,
    )
    return GraphSettingsOut.of(result)


@router.post("/knowledge-bases/{kb}/graph/disable", response_model=GraphSettingsOut)
async def graph_disable(kb: str, ctx: CtxDep, rt: RuntimeDep) -> GraphSettingsOut:
    """Turn off the graph of a base and remove the 'graph' retriever (ADR-0039). The graph data
    stays; a later enable builds the graph again."""
    return GraphSettingsOut.of(await DisableGraph(rt.deps).execute(ctx, knowledge_base=kb))


@router.get("/knowledge-bases/{kb}/wiki/pages", response_model=list[WikiPageOut])
async def wiki_list(kb: str, ctx: CtxDep, rt: RuntimeDep) -> list[WikiPageOut]:
    """List the OKF pages of the wiki of a base."""
    views = await ListWikiPages(rt.deps).execute(ctx, kb)
    return [WikiPageOut.of(view) for view in views]


@router.get("/knowledge-bases/{kb}/wiki/pages/{path:path}", response_model=WikiPageOut)
async def wiki_get(kb: str, path: str, ctx: CtxDep, rt: RuntimeDep) -> WikiPageOut:
    """Read one OKF page. ``path`` is relative to the bundle root."""
    return WikiPageOut.of(await GetWikiPage(rt.deps).execute(ctx, kb, path))


@router.post("/knowledge-bases/{kb}/wiki/pages", response_model=WikiPageOut)
async def wiki_put(kb: str, body: WikiPageIn, ctx: CtxDep, rt: RuntimeDep) -> WikiPageOut:
    """Write one OKF page. The server creates generated and updates index.md and log.md."""
    page = WikiPage(
        path=body.path,
        type=body.type,
        title=body.title,
        description=body.description,
        tags=tuple(body.tags),
        body=body.body,
        generated=WikiActor(by="human:api-client"),
    )
    return WikiPageOut.of(await WriteWikiPage(rt.deps).execute(ctx, kb, page))


@router.post("/knowledge-bases/{kb}/wiki/lint", response_model=WikiLintOut)
async def wiki_lint(kb: str, ctx: CtxDep, rt: RuntimeDep) -> WikiLintOut:
    """Check links, orphan pages, stale pages and the reserved files of the wiki."""
    report = await LintWiki(rt.deps).execute(ctx, kb)
    return WikiLintOut(pages=report.pages, links=report.links, problems=list(report.problems))


@router.post("/knowledge-bases/{kb}/wiki/synthesize", response_model=WikiPageOut)
async def wiki_synthesize(
    kb: str, body: WikiSynthesisIn, ctx: CtxDep, rt: RuntimeDep
) -> WikiPageOut:
    """Create a wiki page with citations from the source documents of the base."""
    view = await SynthesizeWikiPage(rt.deps).execute(ctx, kb, body.subject, path=body.path)
    return WikiPageOut.of(view)


def _sse(event: str, data: Any) -> str:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False, default=str)}\n\n"


@router.post("/knowledge-bases/{kb}/query", response_model=AnswerOut)
async def query(kb: str, body: QueryIn, ctx: CtxDep, rt: RuntimeDep) -> Any:
    use_case = AnswerQuery(rt.deps)
    if not body.stream:
        answer = await use_case.execute(
            ctx,
            knowledge_base=kb,
            question=body.question,
            top_k=body.top_k,
            filters=body.filters,
            language=body.language,
        )
        return AnswerOut.of(answer)

    events = use_case.stream(
        ctx,
        knowledge_base=kb,
        question=body.question,
        top_k=body.top_k,
        filters=body.filters,
        language=body.language,
    )
    # Pull the first event before the response starts, so validation errors become HTTP errors.
    first = await anext(events)

    async def body_iter() -> AsyncIterator[str]:
        try:
            event = first
            while True:
                if isinstance(event, AnswerDelta):
                    yield _sse("delta", {"text": event.text})
                elif isinstance(event, AnswerFinal):
                    answer = event.answer
                    if event.replaced:
                        yield _sse("replace", {"text": answer.text})
                    yield _sse(
                        "citations",
                        [CitationOut.of(c).model_dump(mode="json") for c in answer.citations],
                    )
                    out = AnswerOut.of(answer).model_dump(mode="json", exclude={"citations"})
                    yield _sse("done", out)
                event = await anext(events)
        except StopAsyncIteration:
            return
        except VladeError as exc:
            yield _sse("error", {"code": exc.code, "message": exc.message})

    return StreamingResponse(
        body_iter(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )

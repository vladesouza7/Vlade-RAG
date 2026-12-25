"""SyncSource feeds a knowledge base from a DocumentSource (task 5.2)."""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator

import pytest

from tests.conftest import World
from vlade_rag.core.application import CreateKnowledgeBase, SyncSource
from vlade_rag.core.application.sources import ALL_TENANTS
from vlade_rag.core.domain import (
    InvalidArgument,
    KnowledgeBaseConfig,
    PermissionDenied,
    RawDocument,
    SourceItem,
    TenantContext,
)
from vlade_rag.core.domain.kb_config import EmbeddingsConfig


class FakeSource:
    name = "fake"

    def __init__(self) -> None:
        self.items = (
            SourceItem("fake://1", "um.md", "text/markdown", "ext-1", {"n": 1}),
            SourceItem("fake://2", "dois.md", "text/markdown", "ext-2", {"n": 2}),
        )
        self.calls: list[str] = []

    async def list_items(self, ctx: TenantContext, cursor: str | None) -> AsyncIterator[SourceItem]:
        self.calls.append("list_items")
        for item in self.items:
            yield item

    async def fetch(self, ctx: TenantContext, item: SourceItem) -> RawDocument:
        self.calls.append(f"fetch {item.uri}")
        return RawDocument(
            filename=item.filename,
            mime_type=item.mime_type or "text/markdown",
            data=f"# {item.filename}\n\nConteúdo {item.external_id}.".encode(),
            source_type="fake",
            source_uri=item.uri,
            metadata=dict(item.metadata),
        )


@pytest.mark.anyio
async def test_sync_ingests_items_and_deduplicates(world: World) -> None:
    config = KnowledgeBaseConfig(embeddings=EmbeddingsConfig(provider="h", model="h", dimension=64))
    await CreateKnowledgeBase(world.deps).execute(world.admin, slug="kb", name="KB", config=config)

    source = FakeSource()
    world.deps.document_sources = {"fake": source}  # type: ignore[assignment]
    world.deps.document_source_tenants = {"fake": frozenset({str(world.admin.tenant_id)})}
    sync = SyncSource(world.deps)

    first = await sync.execute(world.admin, source="fake", knowledge_base="kb")
    assert first.ingested == 2
    await world.drain_jobs()

    second = await sync.execute(world.admin, source="fake", knowledge_base="kb")
    assert second.ingested == 0
    kb = await world.deps.repository.get_knowledge_base(world.admin, "kb")
    chunks = await world.deps.repository.list_published_chunks(
        world.admin, kb.id, after=None, limit=20
    )
    assert len(chunks) == 2


@pytest.mark.anyio
async def test_configured_connectors_are_wired(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    from vlade_rag.bootstrap import build_runtime
    from vlade_rag.core.config import Settings

    tenant = "0190d1a2-7b3c-7def-8123-456789abcdef"
    monkeypatch.setenv("VLADE_SOURCES__ALLOWED_DOMAINS", '["example.com"]')
    monkeypatch.setenv("VLADE_SOURCES__WEB__SEEDS", '["https://example.com"]')
    monkeypatch.setenv("VLADE_SOURCES__WEB__TENANTS", '["*"]')
    monkeypatch.setenv("VLADE_SOURCES__GOOGLE_DRIVE__ACCESS_TOKEN", "token")
    monkeypatch.setenv("VLADE_SOURCES__SQL__URL", "sqlite+aiosqlite:///:memory:")
    monkeypatch.setenv("VLADE_SOURCES__SQL__QUERY", "SELECT 1")
    monkeypatch.setenv("VLADE_SOURCES__SQL__TENANTS", f'["{tenant.upper()}"]')
    settings = Settings(storage={"backend": "memory"}, object_storage={"backend": "memory"})  # type: ignore[arg-type]
    with caplog.at_level(logging.WARNING, logger="vlade_rag.bootstrap"):
        runtime = await build_runtime(settings, load_plugins=False)
    try:
        assert set(runtime.deps.document_sources) == {"web", "google_drive", "sql"}
        assert runtime.deps.document_source_tenants == {
            "web": frozenset({"*"}),
            "google_drive": frozenset(),
            "sql": frozenset({tenant}),
        }
        # The operator learns at start-up that nobody can sync the Drive connector.
        warnings = [r.getMessage() for r in caplog.records if r.levelno == logging.WARNING]
        assert any("VLADE_SOURCES__GOOGLE_DRIVE__TENANTS" in message for message in warnings)
        assert not any("'web'" in message or "'sql'" in message for message in warnings)
    finally:
        await runtime.aclose()


@pytest.mark.anyio
async def test_only_the_listed_tenants_can_sync(world: World) -> None:
    """A connector belongs to the operator: another tenant cannot sync it (ADR-0040)."""
    config = KnowledgeBaseConfig(embeddings=EmbeddingsConfig(provider="h", model="h", dimension=64))
    for ctx in (world.admin, world.other_admin):
        await CreateKnowledgeBase(world.deps).execute(ctx, slug="kb", name="KB", config=config)
    source = FakeSource()
    world.deps.document_sources = {"fake": source}  # type: ignore[assignment]
    world.deps.document_source_tenants = {"fake": frozenset({str(world.admin.tenant_id)})}
    sync = SyncSource(world.deps)

    with pytest.raises(InvalidArgument) as refused:
        await sync.execute(world.other_admin, source="fake", knowledge_base="kb")
    assert source.calls == []
    # The other tenant gets the same answer as for a connector that does not exist.
    with pytest.raises(InvalidArgument) as missing:
        await sync.execute(world.other_admin, source="missing", knowledge_base="kb")
    assert str(refused.value).replace("fake", "?") == str(missing.value).replace("missing", "?")

    result = await sync.execute(world.admin, source="fake", knowledge_base="kb")
    assert result.ingested == 2


@pytest.mark.anyio
@pytest.mark.parametrize("tenants", [None, frozenset()])
async def test_a_connector_without_tenants_cannot_be_synced(
    world: World, tenants: frozenset[str] | None
) -> None:
    source = FakeSource()
    world.deps.document_sources = {"fake": source}  # type: ignore[assignment]
    world.deps.document_source_tenants = {} if tenants is None else {"fake": tenants}
    with pytest.raises(InvalidArgument, match="not configured for this tenant"):
        await SyncSource(world.deps).execute(world.admin, source="fake", knowledge_base="kb")
    assert source.calls == []


@pytest.mark.anyio
async def test_the_wildcard_lets_every_tenant_sync(world: World) -> None:
    config = KnowledgeBaseConfig(embeddings=EmbeddingsConfig(provider="h", model="h", dimension=64))
    await CreateKnowledgeBase(world.deps).execute(
        world.other_admin, slug="kb", name="KB", config=config
    )
    world.deps.document_sources = {"fake": FakeSource()}  # type: ignore[assignment]
    world.deps.document_source_tenants = {"fake": frozenset({ALL_TENANTS})}
    result = await SyncSource(world.deps).execute(
        world.other_admin, source="fake", knowledge_base="kb"
    )
    assert result.ingested == 2


@pytest.mark.anyio
async def test_a_reader_cannot_sync_and_the_source_is_not_read(world: World) -> None:
    config = KnowledgeBaseConfig(embeddings=EmbeddingsConfig(provider="h", model="h", dimension=64))
    await CreateKnowledgeBase(world.deps).execute(world.admin, slug="kb", name="KB", config=config)
    source = FakeSource()
    world.deps.document_sources = {"fake": source}  # type: ignore[assignment]
    world.deps.document_source_tenants = {"fake": frozenset({str(world.admin.tenant_id)})}

    with pytest.raises(PermissionDenied):
        await SyncSource(world.deps).execute(world.reader, source="fake", knowledge_base="kb")
    # The role check comes first: the server neither lists nor downloads the source.
    assert source.calls == []
    # A reader also cannot tell which sources the server has.
    with pytest.raises(PermissionDenied):
        await SyncSource(world.deps).execute(world.reader, source="missing", knowledge_base="kb")


@pytest.mark.anyio
async def test_unknown_source_is_rejected(world: World) -> None:
    sync = SyncSource(world.deps)
    with pytest.raises(Exception, match="not configured"):
        await sync.execute(world.admin, source="missing", knowledge_base="kb")

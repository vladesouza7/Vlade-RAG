"""Unit tests of the LLM-Wiki use cases (task 6.12)."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace
from typing import Any, cast
from uuid import uuid4

import pytest

from vlade_rag.core.application import (
    DeleteWikiPage,
    GetWikiPage,
    LintWiki,
    ListWikiPages,
    SynthesizeWikiPage,
    WriteWikiPage,
)
from vlade_rag.core.application.deps import Dependencies
from vlade_rag.core.domain import InvalidArgument, NotFound, Role, TenantContext, WikiPage
from vlade_rag.knowledge.wiki.memory import MemoryWikiStore
from vlade_rag.okf.codec import OkfWikiCodec

_CTX = TenantContext(
    tenant_id=uuid4(), principal_id=uuid4(), roles=frozenset({Role.ADMIN}), interface="test"
)


def _deps(store: MemoryWikiStore) -> Dependencies:
    return cast(Dependencies, SimpleNamespace(wiki_store=store, wiki_codec=OkfWikiCodec()))


def test_write_list_read_and_log() -> None:
    async def _run() -> None:
        store = MemoryWikiStore()
        deps = _deps(store)
        page = WikiPage(
            path="teologia/batismo.md",
            type="Topic",
            title="Batismo",
            description="Estudo sobre o batismo.",
            body="# Batismo\n\nConteúdo.",
        )
        written = await WriteWikiPage(deps).execute(_CTX, "biblia", page)
        assert written.path == "teologia/batismo.md"
        assert written.page.title == "Batismo"
        assert written.content == await store.get(_CTX, "biblia", "teologia/batismo.md")
        assert written.content.startswith("---\n") and "type: Topic" in written.content

        pages = await ListWikiPages(deps).execute(_CTX, "biblia")
        assert [view.path for view in pages] == ["teologia/batismo.md"]
        assert pages[0].page.description == "Estudo sobre o batismo."

        view = await GetWikiPage(deps).execute(_CTX, "biblia", "teologia/batismo.md")
        assert "type: Topic" in view.content
        assert "Batismo" in view.content
        assert await store.get(_CTX, "biblia", "index.md") is not None
        log = await store.get(_CTX, "biblia", "log.md")
        assert log is not None and "Creation" in log

        await WriteWikiPage(deps).execute(
            _CTX, "biblia", WikiPage(path="teologia/batismo.md", type="Topic", body="Novo texto.")
        )
        log = await store.get(_CTX, "biblia", "log.md")
        assert log is not None and "Update" in log

    asyncio.run(_run())


def test_lint_finds_broken_links_without_orphan_in_a_one_page_wiki() -> None:
    async def _run() -> None:
        store = MemoryWikiStore()
        deps = _deps(store)
        await WriteWikiPage(deps).execute(
            _CTX,
            "biblia",
            WikiPage(path="a.md", type="Topic", body="Veja [faltando](faltando.md)."),
        )
        report = await LintWiki(deps).execute(_CTX, "biblia")
        assert report.pages == 1
        assert report.links == 1
        assert any("Broken link: faltando.md" in item for item in report.problems)
        # index.md lists the only page, and no other page exists to link to it.
        assert report.orphans == ()
        assert not any("Orphan" in item for item in report.problems)

    asyncio.run(_run())


def test_lint_orphans_count_links_between_pages_only() -> None:
    async def _run() -> None:
        store = MemoryWikiStore()
        deps = _deps(store)
        write = WriteWikiPage(deps).execute
        body_a = (
            "Veja [B](b.md), [esta página](a.md) e a "
            "[especificação](https://example.org/okf/SPEC.md)."
        )
        await write(_CTX, "biblia", WikiPage(path="a.md", type="Topic", body=body_a))
        await write(_CTX, "biblia", WikiPage(path="b.md", type="Topic", body="Sem links."))
        report = await LintWiki(deps).execute(_CTX, "biblia")
        assert report.pages == 2
        assert report.orphans == ("a.md",)  # the link of a.md to itself does not count
        assert report.problems == ("Orphan page: a.md.",)  # the external link is not broken

    asyncio.run(_run())


def test_log_groups_the_entries_of_one_day_newest_first() -> None:
    from vlade_rag.okf.writer import append_log_entry

    log = None
    for item in ("primeira", "segunda", "terceira"):
        log = append_log_entry(log, "2026-12-04", item)
    log = append_log_entry(log, "2026-12-05", "quarta")
    assert log == (
        "# Wiki Update Log\n\n"
        "## 2026-12-05\n\n* quarta\n\n"
        "## 2026-12-04\n\n* terceira\n* segunda\n* primeira\n\n"
    )


def test_synthesis_reads_the_configured_number_of_sources(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """VLADE_WIKI__MAX_SOURCES reaches the search, and an explicit top_k wins over it."""
    from vlade_rag.core.application import wiki

    seen: list[int] = []

    class _Search:
        def __init__(self, deps: object) -> None:
            pass

        async def execute(self, ctx: object, *, knowledge_base: str, text: str, top_k: int) -> Any:
            seen.append(top_k)
            return SimpleNamespace(results=[])

    async def _kb(ctx: object, slug: str) -> object:
        return SimpleNamespace(slug=slug)

    monkeypatch.setattr(wiki, "Search", _Search)
    deps = cast(
        Dependencies,
        SimpleNamespace(
            wiki_store=MemoryWikiStore(),
            wiki_codec=OkfWikiCodec(),
            wiki_max_sources=3,
            repository=SimpleNamespace(get_knowledge_base=_kb),
        ),
    )

    async def _run(top_k: int | None) -> None:
        with pytest.raises(InvalidArgument):  # the fake search finds nothing
            await SynthesizeWikiPage(deps).execute(_CTX, "biblia", "Batismo", top_k=top_k)

    asyncio.run(_run(None))
    asyncio.run(_run(5))
    assert seen == [3, 5]


def test_delete_updates_the_index() -> None:
    async def _run() -> None:
        store = MemoryWikiStore()
        deps = _deps(store)
        await WriteWikiPage(deps).execute(
            _CTX, "biblia", WikiPage(path="a.md", type="Topic", body="Texto.")
        )
        await DeleteWikiPage(deps).execute(_CTX, "biblia", "a.md")
        assert await ListWikiPages(deps).execute(_CTX, "biblia") == ()
        index = await store.get(_CTX, "biblia", "index.md")
        assert index is not None and "a.md" not in index
        try:
            await GetWikiPage(deps).execute(_CTX, "biblia", "a.md")
        except NotFound:
            pass
        else:
            raise AssertionError("A deleted page must not be readable.")

    asyncio.run(_run())


def test_tenant_isolation() -> None:
    async def _run() -> None:
        store = MemoryWikiStore()
        deps = _deps(store)
        await WriteWikiPage(deps).execute(
            _CTX, "biblia", WikiPage(path="privado.md", type="Topic", body="Texto.")
        )
        other = TenantContext(
            tenant_id=uuid4(), principal_id=uuid4(), roles=frozenset({Role.ADMIN}), interface="test"
        )
        assert await ListWikiPages(deps).execute(other, "biblia") == ()
        assert await store.get(other, "biblia", "privado.md") is None

    asyncio.run(_run())


@pytest.mark.parametrize("language", ["pt", "en"])
def test_wiki_prompt_leaves_the_source_list_to_the_system(language: str) -> None:
    """The server appends the footnotes. A source list from the model would repeat them."""
    from vlade_rag.generation.prompts import BuiltinPromptRegistry

    template = asyncio.run(BuiltinPromptRegistry().get("wiki_synthesis", language))
    assert template.version == "2"
    rule = next(line for line in template.system.splitlines() if line.startswith("2."))
    if language == "pt":
        assert "Não escreva lista de fontes" in rule
        assert template.system.startswith("Você mantém uma página de wiki")
    else:
        assert "Do not write a source list" in rule


def test_footnote_tells_the_page_of_the_chunk() -> None:
    """The chunks of one PDF must not give the same footnote many times."""
    from vlade_rag.core.application.wiki import _note
    from vlade_rag.core.domain import WikiSource

    source = WikiSource(resource="vlade://kb/x/documents/1#chunk/2", id="1", title="barbaazul.pdf")
    with_page = cast(Any, SimpleNamespace(chunk=SimpleNamespace(page=3)))
    without_page = cast(Any, SimpleNamespace(chunk=SimpleNamespace(page=None)))
    assert _note(source, with_page) == "barbaazul.pdf, p. 3"
    assert _note(source, without_page) == "barbaazul.pdf"
    untitled = WikiSource(resource="vlade://kb/x/documents/1#chunk/2", id="1")
    assert _note(untitled, with_page) == "vlade://kb/x/documents/1#chunk/2, p. 3"

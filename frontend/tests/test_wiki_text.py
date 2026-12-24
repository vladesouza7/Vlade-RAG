"""Texts of the wiki screen (port of DocMind's wikiText.test.ts and splitFrontmatter)."""

from __future__ import annotations

import pytest

from docmind.wiki_text import lint_message, split_frontmatter, type_label, without_title


def test_without_title_removes_the_repeated_title() -> None:
    body = "# Barba Azul\n\n## Visão geral\nTexto"
    assert without_title(body, "Barba Azul") == "## Visão geral\nTexto"


def test_without_title_ignores_accents_case_and_hyphens() -> None:
    assert without_title("# O conto de Barba-Azul\nTexto", "o conto de barba azul") == "Texto"
    assert without_title("# Ação Única\nTexto", "acao unica") == "Texto"
    assert without_title("# Barba\u2013Azul \u2014 conto\nTexto", "Barba Azul conto") == "Texto"


def test_without_title_keeps_another_title_and_subtitles() -> None:
    assert without_title("# Outro assunto\nTexto", "Barba Azul") == "# Outro assunto\nTexto"
    assert without_title("## Barba Azul\nTexto", "Barba Azul") == "## Barba Azul\nTexto"


def test_without_title_without_a_page_title() -> None:
    assert without_title("# Barba Azul", None) == "# Barba Azul"
    assert without_title("# Barba Azul", "Barba Azul") == ""


def test_type_label() -> None:
    assert type_label("Topic") == "Tema"
    assert type_label("concept") == "Conceito"
    assert type_label("Receita") == "Receita"


@pytest.mark.parametrize(
    ("problem", "expected"),
    [
        ("Broken link: pessoas/ana.md.", "Link quebrado: pessoas/ana.md não existe."),
        (
            "Orphan page: barba-azul.md.",
            "Página órfã: nenhuma outra página aponta para barba-azul.md.",
        ),
        ("Missing index.md.", "Falta o arquivo index.md."),
        (
            "a.md: stale after 2026-01-01.",
            "a.md: venceu em 2026-01-01; a página precisa de revisão.",
        ),
        ("a.md: invalid 'stale_after'.", "a.md: a data de vencimento (stale_after) é inválida."),
    ],
)
def test_lint_message(problem: str, expected: str) -> None:
    assert lint_message(problem) == expected


def test_lint_message_keeps_an_unknown_message() -> None:
    assert lint_message("Something new.") == "Something new."


def test_split_frontmatter() -> None:
    page = "---\r\ntype: Topic\r\ntitle: X\r\n---\r\n\r\n# X\nTexto"
    assert split_frontmatter(page) == ("type: Topic\ntitle: X", "# X\nTexto")
    assert split_frontmatter("# Sem cabeçalho") == ("", "# Sem cabeçalho")
    assert split_frontmatter("---\nsem fim") == ("", "---\nsem fim")
    assert split_frontmatter("---\na: 1\n---") == ("a: 1", "")

"""Texts of the wiki screen (port of DocMind's wikiText.ts and splitFrontmatter of okf.ts)."""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Callable

_TITLE = re.compile(r"\s*#\s+(.+?)\s*#*\s*(?:\n|\Z)")
# Spaces, hyphens, en dashes (U+2013) and em dashes (U+2014).
_DASHES = re.compile(r"[\s\-\u2013\u2014]+")


def _fold(s: str) -> str:
    plain = "".join(c for c in unicodedata.normalize("NFD", s) if not 0x300 <= ord(c) <= 0x36F)
    return _DASHES.sub(" ", plain).strip().lower()


def split_frontmatter(content: str) -> tuple[str, str]:
    """Split an OKF page into (YAML frontmatter, Markdown body). Without one: ('', content)."""
    text = content.replace("\r\n", "\n")
    if not text.startswith("---\n"):
        return "", text
    end = text.find("\n---", 4)
    if end == -1:
        return "", text
    after = text.find("\n", end + 4)
    body = "" if after == -1 else text[after + 1 :]
    return text[4:end], body.lstrip("\n")


def without_title(body: str, title: str | None) -> str:
    """Remove a leading "# Title" that repeats the page title, already at the top of the card."""
    if not title:
        return body
    m = _TITLE.match(body)
    if m and _fold(m.group(1)) == _fold(title):
        return body[m.end() :].lstrip("\n")
    return body


# The OKF "type" is free text; generation writes "Topic". Common types get a Portuguese name.
TYPES = {
    "topic": "Tema",
    "concept": "Conceito",
    "entity": "Entidade",
    "person": "Pessoa",
    "organization": "Organização",
    "place": "Lugar",
    "location": "Lugar",
    "event": "Evento",
    "guide": "Guia",
    "procedure": "Procedimento",
    "policy": "Política",
    "faq": "Perguntas frequentes",
    "glossary": "Glossário",
    "summary": "Resumo",
    "note": "Nota",
}


def type_label(type_: str | None) -> str:
    """Portuguese name of an OKF type; an unknown type stays as it came."""
    type_ = type_ or ""
    return TYPES.get(type_.strip().lower(), type_)


# Messages of the wiki lint (Vlade-RAG, LintWiki). A new message stays in English until added.
LINT: list[tuple[re.Pattern[str], Callable[[re.Match[str]], str]]] = [
    (re.compile(r"Broken link: (.+)\.\Z"), lambda m: f"Link quebrado: {m[1]} não existe."),
    (
        re.compile(r"Orphan page: (.+)\.\Z"),
        lambda m: f"Página órfã: nenhuma outra página aponta para {m[1]}.",
    ),
    (re.compile(r"Missing (.+)\.\Z"), lambda m: f"Falta o arquivo {m[1]}."),
    (
        re.compile(r"(.+): stale after (.+)\.\Z"),
        lambda m: f"{m[1]}: venceu em {m[2]}; a página precisa de revisão.",
    ),
    (
        re.compile(r"(.+): invalid 'stale_after'\.\Z"),
        lambda m: f"{m[1]}: a data de vencimento (stale_after) é inválida.",
    ),
]


def lint_message(problem: str) -> str:
    """Lint message in Portuguese."""
    for pattern, say in LINT:
        if m := pattern.match(problem):
            return say(m)
    return problem

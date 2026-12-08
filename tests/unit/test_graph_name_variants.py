"""The graph search joins the spellings of one entity (phase 6, ADR-0032)."""

from __future__ import annotations

import pytest

from vlade_rag.core.application.graph import merge_name_variants, name_key
from vlade_rag.core.ports import GraphEntity, GraphRelation


@pytest.mark.parametrize(
    "name",
    ["Barba Azul", "Barba-Azul", "O Barba-Azul", "barba azul", "BarbaAzul", "o  barba\u2013azul"],
)
def test_spellings_of_one_name_have_one_key(name: str) -> None:
    assert name_key(name) == "barbaazul"


@pytest.mark.parametrize(
    ("a", "b"),
    [("Acácio", "Acacio"), ("The Bluebeard", "Bluebeard"), ("Esquerda.net", "Esquerda net")],
)
def test_accents_articles_and_dots_do_not_change_the_key(a: str, b: str) -> None:
    assert name_key(a) == name_key(b)


@pytest.mark.parametrize(("a", "b"), [("Ana", "Anão"), ("A", "O"), ("Irmãos", "Irmã")])
def test_different_names_keep_different_keys(a: str, b: str) -> None:
    assert name_key(a) != name_key(b)


def test_an_article_alone_is_a_name() -> None:
    assert name_key("A") == "a"


def _e(name: str, type_: str = "pessoa", description: str = "") -> GraphEntity:
    return GraphEntity(name=name, type=type_, description=description or f"Sobre {name}.")


def _r(source: str, target: str, keywords: str = "k", weight: float = 1.0) -> GraphRelation:
    return GraphRelation(source, target, keywords, f"{source} e {target}.", weight)


def test_spellings_become_one_entity_with_all_descriptions() -> None:
    entities = (
        _e("Barba Azul", "conceito", "Um homem rico."),
        _e("Ana"),
        _e("Barba-Azul", "pessoa", "Marido da jovem.<SEP>Um homem rico."),
        _e("O Barba-Azul", "conteudo", "O conto."),
    )
    relations = (
        _r("Barba-Azul", "Ana", "ameaça"),
        _r("Ana", "Barba Azul", "medo, ameaça", 2.0),
        _r("Barba-Azul", "Chave"),
        _r("O Barba-Azul", "Barba-Azul"),
    )
    merged, joined = merge_name_variants(entities, relations)
    # "Barba-Azul" has the most relations; the group stays where its first spelling was.
    assert [e.name for e in merged] == ["Barba-Azul", "Ana"]
    kept = merged[0]
    assert kept.type == "pessoa"
    assert kept.description.split("<SEP>") == ["Marido da jovem.", "Um homem rico.", "O conto."]
    assert merged[1] is entities[1]
    # Barba-Azul and Ana: one relation with both keywords and the sum of the weights. The relation
    # between two spellings of Barba-Azul goes away.
    pairs = [(r.source, r.target) for r in joined]
    assert pairs == [("Barba-Azul", "Ana"), ("Barba-Azul", "Chave")]
    assert joined[0].keywords == "ameaça, medo" and joined[0].weight == 3.0
    assert joined[0].description.split("<SEP>") == ["Barba-Azul e Ana.", "Ana e Barba Azul."]
    assert joined[1] is relations[2]


def test_without_degree_the_name_without_article_wins() -> None:
    merged, _ = merge_name_variants((_e("O Castelo"), _e("Castelo")), ())
    assert [e.name for e in merged] == ["Castelo"]


def test_a_result_without_variants_does_not_change() -> None:
    entities = (_e("Ana"), _e("Irmãos"))
    relations = (_r("Ana", "Irmãos"),)
    merged, joined = merge_name_variants(entities, relations)
    assert merged == entities and joined == relations
    assert all(a is b for a, b in zip(joined, relations, strict=True))


def test_relation_endpoints_follow_the_kept_name_even_out_of_the_entities() -> None:
    entities = (_e("Barba-Azul"), _e("Barba Azul"))
    relations = (_r("O Barba-Azul", "Torre"), _r("Barba-Azul", "Ana"))
    _, joined = merge_name_variants(entities, relations)
    pairs = [(r.source, r.target) for r in joined]
    assert pairs == [("Barba-Azul", "Torre"), ("Barba-Azul", "Ana")]

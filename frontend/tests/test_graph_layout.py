"""Layout of the knowledge graph (port of DocMind's layout.test.ts)."""

from __future__ import annotations

import math
from typing import Any

import pytest

from docmind.graph_layout import LABEL_H, Layout, LayoutNode, W, js_hash, layout, short


def entity(name: str, type_: str = "pessoa") -> dict[str, Any]:
    return {"name": name, "type": type_, "description": ""}


def rel(source: str, target: str) -> dict[str, Any]:
    return {"source": source, "target": target, "keywords": "", "description": "", "weight": 1}


def sample(n: int) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """A graph like a real result: a tree with shortcuts, some loose pairs and lone nodes."""
    entities = [entity(f"Entidade número {i}") for i in range(n)]
    relations: list[dict[str, Any]] = []
    seed = 7

    def rnd() -> float:
        # The generator of layout.test.ts, with the float64 rounding of JavaScript, so the
        # sample graphs are the same as in DocMind.
        nonlocal seed
        seed = int(float(seed) * 1103515245.0 + 12345.0) & 0x7FFFFFFF
        return seed / 0x7FFFFFFF

    linked = math.floor(n * 0.8)
    for i in range(1, linked):
        relations.append(rel(entities[i]["name"], entities[math.floor(rnd() * i)]["name"]))
        if rnd() < 0.4:
            relations.append(rel(entities[i]["name"], entities[math.floor(rnd() * linked)]["name"]))
    for i in range(linked, n - 1, 3):
        relations.append(rel(entities[i]["name"], entities[i + 1]["name"]))
    return entities, relations


_runs: dict[int, Layout] = {}


def run(n: int) -> Layout:
    if n not in _runs:
        _runs[n] = layout(*sample(n))
    return _runs[n]


def overlap(a: LayoutNode, b: LayoutNode) -> float:
    """Overlap of the boxes (circle + label) of two nodes; 0 when they do not cross."""
    ox = a.hw + b.hw - abs(a.x - b.x)
    top, low = (a, b) if a.y <= b.y else (b, a)
    oy = top.r + LABEL_H + low.r - (low.y - top.y)
    return max(0.0, min(ox, oy))


def assert_inside(out: Layout) -> None:
    eps = 1e-9
    for v in out.nodes:
        assert v.x - v.hw >= -eps, v.id
        assert v.x + v.hw <= out.width + eps, v.id
        assert v.y - v.r >= -eps, v.id
        assert v.y + v.r + LABEL_H <= out.height + eps, v.id


def test_empty_result_gives_an_empty_frame() -> None:
    out = layout([], [])
    assert out.nodes == []
    assert out.width == W


def test_same_result_draws_the_same_graph() -> None:
    entities, relations = sample(40)
    assert layout(entities, relations) == layout(entities, relations)


def test_nodes_only_in_relations_are_created_and_radius_follows_degree() -> None:
    hub = "Barba-Azul"
    others = [f"Esposa {i}" for i in range(10)]
    out = layout([entity(hub)], [rel(hub, o) for o in others])
    by_id = {v.id: v for v in out.nodes}
    assert len(out.nodes) == 11
    v = by_id["Esposa 3"]
    assert (v.type, v.degree, v.r) == ("", 1, 8)
    h = by_id[hub]
    assert (h.type, h.degree, h.r) == ("pessoa", 10, 15)  # the radius stops growing at degree 8


def test_self_relation_is_ignored_in_the_groups() -> None:
    out = layout([entity("A"), entity("B")], [rel("A", "A")])
    assert all(math.isfinite(v.x) and math.isfinite(v.y) for v in out.nodes)
    assert_inside(out)


def test_box_uses_the_short_label() -> None:
    name = "Um nome de entidade bem mais comprido que o rótulo"
    [v] = layout([entity(name)], []).nodes
    assert len(short(name)) == 22
    assert v.hw == pytest.approx(22 * 6.4 / 2)


@pytest.mark.parametrize("n", [5, 12, 40, 100])
def test_nodes_stay_inside_the_frame(n: int) -> None:
    assert_inside(run(n))


@pytest.mark.parametrize("n", [12, 40, 100])
def test_boxes_do_not_cover_each_other(n: int) -> None:
    nodes = run(n).nodes
    for i, a in enumerate(nodes):
        for b in nodes[i + 1 :]:
            assert overlap(a, b) < 0.5, f"{a.id} x {b.id}"


def test_lone_nodes_and_loose_pairs_go_to_the_bottom_strip() -> None:
    main = ["A", "B", "C", "D"]
    entities = [entity(n) for n in [*main, "Solto", "Par 1", "Par 2"]]
    relations = [rel("A", "B"), rel("B", "C"), rel("C", "D"), rel("D", "A"), rel("Par 1", "Par 2")]
    out = layout(entities, relations)
    y = {v.id: v.y for v in out.nodes}
    lowest_main = max(y[n] for n in main)
    for n in ["Solto", "Par 1", "Par 2"]:
        assert y[n] > lowest_main, n
    assert y["Par 1"] == y["Par 2"]  # the pair stays on the same row
    assert_inside(out)


def test_height_grows_with_many_nodes() -> None:
    assert run(100).height > run(12).height


def test_hash_matches_javascript() -> None:
    # Values of layout.ts hash() in Node.js: 32-bit overflow and UTF-16 code units.
    assert js_hash("") == 0
    assert js_hash("abc") == 96354
    assert js_hash("Entidade número 7") == 965847516
    assert js_hash("😀 Barba-Azul de Perrault, 1697") == 83907473


def test_sample_heights_match_docmind() -> None:
    # Heights of layout.ts for the same samples (Node.js). The positions can differ by a few
    # units: Math.cos and Math.sin of V8 differ from libm in the last bit for some angles.
    assert [run(n).height for n in (12, 40, 100)] == [388, 658, 1591]

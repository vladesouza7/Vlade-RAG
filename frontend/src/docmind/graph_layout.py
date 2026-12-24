"""Positions of the nodes of the knowledge graph (port of DocMind's layout.ts).

The same search result always draws the same graph: nothing here is random.

1. Groups of 3 or more nodes go to the main area. A force layout (Fruchterman-Reingold) with
   gravity places them, and then the positions are stretched to fill the area.
2. Nodes without relations and loose pairs go to a strip at the bottom. Before, the repulsion
   threw them to the edges, and fitting the frame shrank the main group into an unreadable lump.
3. At the end, boxes (circle + label) that overlap are pushed apart, so labels do not cover
   each other.
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any

W = 860  # width of the drawing, in viewBox units; the height depends on the bottom strip
MAIN_H = 520  # height of the main area
PAD = 14  # margin of the edges
LABEL_H = 15  # height of the label, under the circle
CHAR_W = 6.4  # mean width of a label character (11 px, semibold)
GAP = 6  # minimum space between two boxes
STRIP_MAX = 2  # largest group that goes to the bottom strip
ROW_H = 54  # height of one row of the strip


@dataclass
class LayoutNode:
    id: str
    type: str
    description: str
    degree: int = 0
    r: float = 0.0
    hw: float = 0.0  # half width of the box of the node: the larger of circle and label
    x: float = 0.0
    y: float = 0.0


@dataclass
class Layout:
    nodes: list[LayoutNode]
    width: float
    height: float


def js_hash(s: str) -> int:
    """The string hash of layout.ts: 32-bit ``h * 31 + code`` over UTF-16 code units."""
    h = 0
    data = s.encode("utf-16-le")
    for i in range(0, len(data), 2):
        h = (h * 31 + (data[i] | data[i + 1] << 8)) & 0xFFFFFFFF
    if h >= 0x80000000:
        h -= 0x100000000
    return abs(h)


def short(s: str, n: int = 22) -> str:
    return f"{s[: n - 1]}…" if len(s) > n else s


def _round(x: float) -> int:
    """Math.round of JavaScript (half up), not the banker's rounding of Python."""
    return math.floor(x + 0.5)


def _components(nodes: list[LayoutNode], edges: list[tuple[int, int]]) -> list[list[int]]:
    """Groups of linked nodes, from the largest to the smallest."""
    adj: list[list[int]] = [[] for _ in nodes]
    for i, j in edges:
        adj[i].append(j)
        adj[j].append(i)
    seen: set[int] = set()
    out: list[list[int]] = []
    for s in range(len(nodes)):
        if s in seen:
            continue
        comp: list[int] = []
        stack = [s]
        seen.add(s)
        while stack:
            u = stack.pop()
            comp.append(u)
            for w in adj[u]:
                if w not in seen:
                    seen.add(w)
                    stack.append(w)
        out.append(comp)
    out.sort(key=lambda c: (-len(c), nodes[c[0]].id))
    return out


def _forces(nodes: list[LayoutNode], edges: list[tuple[int, int]], w: float, h: float) -> None:
    """Forces in the main area; the positions come out centered on 0, in arbitrary units.

    The floating-point operations keep the order of layout.ts, so both draw the same graph."""
    n = len(nodes)
    xs = [0.0] * n
    ys = [0.0] * n
    for i, v in enumerate(nodes):
        a = (2 * math.pi * i) / n
        xs[i] = math.cos(a) * w * 0.3 + (js_hash(v.id) % 17)
        ys[i] = math.sin(a) * h * 0.3 + (js_hash(v.id) % 13)
    k = math.sqrt((w * h) / n) * 0.6
    k2 = k * k
    gravity = 0.06  # pulls to the center in proportion to the distance
    t = w / 6
    sqrt = math.sqrt
    for _ in range(400):
        dx = [0.0] * n
        dy = [0.0] * n
        for i in range(n):
            xi = xs[i]
            yi = ys[i]
            fx = dx[i]
            fy = dy[i]
            for j in range(i + 1, n):
                x = xi - xs[j]
                y = yi - ys[j]
                d = sqrt(x * x + y * y)
                if d < 0.01:
                    x = 0.01 * (i - j)
                    y = 0.01
                    d = 0.02
                f = k2 / d
                px = (x / d) * f
                py = (y / d) * f
                fx += px
                fy += py
                dx[j] -= px
                dy[j] -= py
            dx[i] = fx
            dy[i] = fy
        for i, j in edges:
            x = xs[i] - xs[j]
            y = ys[i] - ys[j]
            d = max(sqrt(x * x + y * y), 0.01)
            f = (d * d) / k
            px = (x / d) * f
            py = (y / d) * f
            dx[i] -= px
            dy[i] -= py
            dx[j] += px
            dy[j] += py
        for i in range(n):
            ddx = dx[i] - xs[i] * gravity * k * 0.1
            ddy = dy[i] - ys[i] * gravity * k * 0.1
            d = max(sqrt(ddx * ddx + ddy * ddy), 0.01)
            m = min(d, t)
            xs[i] += (ddx / d) * m
            ys[i] += (ddy / d) * m
        t = max(t * 0.985, 0.5)
    for i, v in enumerate(nodes):
        v.x = xs[i]
        v.y = ys[i]


def _fit(nodes: list[LayoutNode], x0: float, y0: float, x1: float, y1: float) -> None:
    """Stretch the positions to fill the rectangle, each axis by itself."""
    if len(nodes) == 1:
        nodes[0].x = (x0 + x1) / 2
        nodes[0].y = (y0 + y1) / 2
        return
    min_x = min(v.x for v in nodes)
    max_x = max(v.x for v in nodes)
    min_y = min(v.y for v in nodes)
    max_y = max(v.y for v in nodes)
    sx = (x1 - x0) / max(max_x - min_x, 1)
    sy = (y1 - y0) / max(max_y - min_y, 1)
    # Without too much distortion: one axis stretches at most 1.8 times the other.
    ax = min(sx, sy * 1.8)
    ay = min(sy, sx * 1.8)
    ox = (x0 + x1 - (max_x - min_x) * ax) / 2
    oy = (y0 + y1 - (max_y - min_y) * ay) / 2
    for v in nodes:
        v.x = ox + (v.x - min_x) * ax
        v.y = oy + (v.y - min_y) * ay


def _separate(nodes: list[LayoutNode], x0: float, y0: float, x1: float, y1: float) -> None:
    """Push apart the boxes that overlap, without leaving the rectangle."""

    def clamp(v: LayoutNode) -> None:
        v.x = min(max(v.x, x0 + v.hw), x1 - v.hw)
        v.y = min(max(v.y, y0 + v.r), y1 - v.r - LABEL_H)

    for v in nodes:
        clamp(v)
    n = len(nodes)
    for _ in range(200):
        moved = False
        for i in range(n):
            a = nodes[i]
            for j in range(i + 1, n):
                b = nodes[j]
                ox = a.hw + b.hw + GAP - abs(a.x - b.x)
                if ox <= 0:
                    continue
                # Vertical box: from the top of the circle to the bottom of the label.
                top, low = (a, b) if a.y <= b.y else (b, a)
                oy = top.r + LABEL_H + low.r + GAP - (low.y - top.y)
                if oy <= 0:
                    continue
                moved = True
                # Push along the axis that needs less; the order breaks a tie.
                if ox < oy:
                    s = -1 if a.x <= b.x else 1
                    a.x += s * ox / 2
                    b.x -= s * ox / 2
                else:
                    top.y -= oy / 2
                    low.y += oy / 2
                clamp(a)
                clamp(b)
        if not moved:
            break


def _strip(groups: list[list[LayoutNode]], top: float) -> float:
    """Bottom strip: small groups in a row, side by side, wrapping like text."""

    def width(g: list[LayoutNode]) -> float:
        return sum(2 * v.hw for v in g) + (len(g) - 1) * 28

    rows: list[list[list[LayoutNode]]] = [[]]
    used = 0.0
    for g in groups:
        gw = width(g)
        if used > 0 and used + 24 + gw > W - 2 * PAD:
            rows.append([])
            used = 0.0
        used += (24 if used > 0 else 0) + gw
        rows[-1].append(g)
    for r, row in enumerate(rows):
        total = sum(width(g) for g in row) + (len(row) - 1) * 24
        x = (W - total) / 2
        y = top + r * ROW_H + 22
        for g in row:
            for i, v in enumerate(g):
                x += v.hw
                v.x = x
                v.y = y
                x += v.hw + (28 if i < len(g) - 1 else 24)
    return len(rows) * ROW_H + 8


def layout(entities: Iterable[Mapping[str, Any]], relations: Iterable[Mapping[str, Any]]) -> Layout:
    """Nodes of the entities and of the ends of the relations, with their positions."""
    by_id: dict[str, LayoutNode] = {}

    def add(node_id: str, type_: str = "", description: str = "") -> LayoutNode:
        if node_id not in by_id:
            by_id[node_id] = LayoutNode(node_id, type_, description)
        return by_id[node_id]

    rels = list(relations)
    for e in entities:
        add(str(e["name"]), str(e.get("type") or ""), str(e.get("description") or ""))
    for r in rels:
        add(str(r["source"])).degree += 1
        add(str(r["target"])).degree += 1
    nodes = list(by_id.values())
    for v in nodes:
        v.r = 7 + min(v.degree, 8)
        v.hw = max(v.r, len(short(v.id)) * CHAR_W / 2)
    if not nodes:
        return Layout(nodes, W, MAIN_H)

    index = {v.id: i for i, v in enumerate(nodes)}
    edges = [(index[str(r["source"])], index[str(r["target"])]) for r in rels]
    edges = [(i, j) for i, j in edges if i != j]
    groups = _components(nodes, edges)
    main = [i for g in groups if len(g) > STRIP_MAX for i in g]
    small = [[nodes[i] for i in g] for g in groups if len(g) <= STRIP_MAX]

    height = 0.0
    if main:
        main_nodes = [nodes[i] for i in main]
        local = {i: k for k, i in enumerate(main)}
        main_edges = [(local[i], local[j]) for i, j in edges if i in local and j in local]
        # Fewer nodes, a smaller area: a group of 3 does not need 520 of height. With many
        # nodes, the area grows down until the boxes fill at most one third of it.
        need = sum((2 * v.hw + GAP) * (2 * v.r + LABEL_H + GAP) for v in main_nodes)
        main_h = _round(max(min(MAIN_H, 200 + 14 * len(main_nodes)), need / (W / 3)))
        _forces(main_nodes, main_edges, W, main_h)
        margin = min(max(v.hw for v in main_nodes), 80)
        _fit(main_nodes, PAD + margin, PAD + 16, W - PAD - margin, main_h - PAD - LABEL_H - 8)
        _separate(main_nodes, PAD, PAD, W - PAD, main_h - PAD)
        height = main_h
    if small:
        height += _strip(small, height)
    return Layout(nodes, W, max(height, 120))

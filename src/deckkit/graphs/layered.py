"""Measured layers for directed acyclic graphs."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from itertools import groupby
from typing import Literal, Union

from ..geometry import Bounds, Point
from ..units import Length, pt
from ._alignment import align_centers, align_orders
from ._layers import _Layers
from ._ordering import LayerGraph, Vertex
from .constraints import AlignCenters, LayerGap, LayerOrder, SameLayer, _groups
from .layout import GraphLayoutContext, GraphLayoutResult

_Constraint = Union[SameLayer, LayerGap, LayerOrder, AlignCenters]


def _ranks(
    context: GraphLayoutContext, constraints: Sequence[_Constraint] = ()
) -> dict[str, int]:
    """Longest paths after contracting nodes that must share a layer."""
    for rule in constraints:
        rule._check(context.nodes)
    groups = _groups(
        context.nodes, (r for r in constraints if isinstance(r, SameLayer))
    )
    children: dict[str, list[tuple[str, int]]] = {
        group: [] for group in groups.values()
    }
    incoming = dict.fromkeys(children, 0)

    def link(source: str, target: str, minimum: int) -> None:
        parent, child = groups[source], groups[target]
        children[parent].append((child, minimum))
        incoming[child] += 1

    for edge in context.edges:
        link(edge.source, edge.target, 1)
    for rule in constraints:
        if isinstance(rule, LayerGap):
            link(rule.keys[0], rule.keys[1], rule.minimum)

    ready = [key for key in children if not incoming[key]]
    ranks = dict.fromkeys(children, 0)
    for parent in ready:
        for child, minimum in children[parent]:
            ranks[child] = max(ranks[child], ranks[parent] + minimum)
            incoming[child] -= 1
            if incoming[child] == 0:
                ready.append(child)
    if len(ready) != len(children):
        blocked = [k for k, group in groups.items() if incoming[group]]
        raise ValueError(
            f"LayeredLayout found a cycle blocking {blocked}. Check layer constraints "
            "or move feedback edges to Graph annotations"
        )
    return {key: ranks[group] for key, group in groups.items()}


def _fit_offsets(targets: list[float], room: float) -> list[float]:
    """Fit nondecreasing offsets by pooling adjacent out-of-order blocks."""
    blocks: list[tuple[float, int]] = []
    for total in targets:
        count = 1
        while blocks and blocks[-1][0] / blocks[-1][1] > total / count:
            previous, size = blocks.pop()
            total += previous
            count += size
        blocks.append((total, count))
    return [
        max(0.0, min(room, total / count))
        for total, count in blocks
        for _ in range(count)
    ]


def _align(
    graph: LayerGraph, breadth: Mapping[Vertex, Length], gap: Length
) -> dict[Vertex, Length]:
    """Move nodes toward their neighbors within the widest layer's span."""
    base = {}
    widths = []
    for layer in graph.layers:
        cursor = 0.0
        for key in layer:
            base[key] = cursor + breadth[key].points / 2
            cursor += breadth[key].points + gap.points
        widths.append(cursor - gap.points)
    span = max(widths)
    cross = {
        k: base[k] + (span - width) / 2
        for layer, width in zip(graph.layers, widths)
        for k in layer
    }
    neighbors = {k: graph.incoming[k] + graph.outgoing[k] for k in cross}

    # In a tightly packed layer, shifting a node right requires at least
    # the same shift for every following node. Fit those shifts together.
    rows = list(zip(graph.layers, widths))
    for _ in range(4):
        for layer, width in rows:
            if width == span:
                continue
            targets = []
            for key in layer:
                adjacent = neighbors[key]
                target = (
                    sum(cross[n] for n in adjacent) / len(adjacent)
                    if adjacent
                    else cross[key]
                )
                targets.append(target - base[key])
            for key, offset in zip(layer, _fit_offsets(targets, span - width)):
                cross[key] = base[key] + offset
        rows.reverse()
    return {k: pt(x) for k, x in cross.items()}


def _straighten(
    graph: LayerGraph,
    cross: dict[Vertex, Length],
    breadth: Mapping[Vertex, Length],
    gap: Length,
) -> None:
    """Use a single track if it clears the neighbors in every skipped layer."""
    slots = {
        key: (row, i)
        for row in graph.layers
        for i, key in enumerate(row)
        if isinstance(key, int)
    }
    span = max(cross[key] + breadth[key] / 2 for key in cross)
    for indices in graph.guides.values():
        if len(indices) < 2:
            continue
        left, right = pt(0), span
        for key in indices:
            row, i = slots[key]
            if i:
                previous = row[i - 1]
                left = max(left, cross[previous] + breadth[previous] / 2 + gap)
            if i + 1 < len(row):
                following = row[i + 1]
                right = min(right, cross[following] - breadth[following] / 2 - gap)
        if left <= right:
            target = sum((cross[k] for k in indices), pt(0)) / len(indices)
            for key in indices:
                cross[key] = min(right, max(left, target))


@dataclass(frozen=True)
class LayeredLayout(_Layers):
    """Arrange directed edges in successive layers, allowing shared children."""

    constraints: Sequence[_Constraint] = ()
    ordering: Literal["automatic", "declared"] = "automatic"

    def __post_init__(self) -> None:
        super().__post_init__()
        if self.ordering not in ("automatic", "declared"):
            raise ValueError("LayeredLayout ordering must be automatic or declared")
        rules = tuple(self.constraints)
        for rule in rules:
            if not isinstance(rule, (SameLayer, LayerGap, LayerOrder, AlignCenters)):
                raise TypeError(f"Unsupported LayeredLayout constraint {rule!r}")
        object.__setattr__(self, "constraints", rules)

    def _orders(self, rows: Mapping[str, int]) -> list[list[tuple[str, str]]]:
        pairs: list[list[tuple[str, str]]] = [[] for _ in range(max(rows.values()) + 1)]
        if self.ordering == "declared":
            previous: dict[int, str] = {}
            for key, row in rows.items():
                if row in previous:
                    pairs[row].append((previous[row], key))
                previous[row] = key
        for rule in self.constraints:
            if isinstance(rule, LayerOrder):
                for a, b in rule._pairs():
                    if rows[a] != rows[b]:
                        raise ValueError(
                            f"LayerOrder requires {a!r} and {b!r} in the same layer. Use SameLayer to group them"
                        )
                    pairs[rows[a]].append((a, b))
        return pairs

    def layout(self, context: GraphLayoutContext) -> GraphLayoutResult:
        ranks = _ranks(context, self.constraints)
        # Empty layers add spacing but need neither rows nor routing guides.
        occupied = sorted(set(ranks.values()))
        indices = {rank: i for i, rank in enumerate(occupied)}
        rows = {k: indices[v] for k, v in ranks.items()}
        graph = LayerGraph.build(rows, context.edges)
        orders = self._orders(rows)
        alignments = [
            rule for rule in self.constraints if isinstance(rule, AlignCenters)
        ]
        columns = align_orders(alignments, rows, orders) if alignments else {}
        graph.reduce_crossings(orders)
        empty = Bounds(pt(0), pt(0), pt(0), pt(0))
        boxes: dict[Vertex, Bounds] = {
            k: context.nodes[k] if isinstance(k, str) else empty for k in graph.incoming
        }
        breadth = {k: self._breadth(b) for k, b in boxes.items()}
        cross = _align(graph, breadth, self.node_spacing)
        if columns:
            align_centers(graph.layers, columns, cross, breadth, self.node_spacing)
        if graph.guides:
            _straighten(graph, cross, breadth, self.node_spacing)
        points = self._project(graph.layers, boxes, cross, occupied)
        centers = {k: points[k] for k in context.nodes}
        if not graph.guides:
            return GraphLayoutResult(centers)
        return GraphLayoutResult(centers, self._waypoints(graph, points, boxes))

    def _waypoints(
        self,
        graph: LayerGraph,
        points: Mapping[Vertex, Point],
        boxes: Mapping[Vertex, Bounds],
    ) -> dict[str, tuple[Point, ...]]:
        # Traverse the full thickness of each skipped layer along its reserved
        # channel. Diagonal transitions happen in the gaps between layers.
        vertical = self.direction in ("up", "down")
        reverse = self.direction in ("up", "left")
        passes: dict[int, tuple[Point, Point]] = {}
        for row in graph.layers:
            half = max(boxes[k].height if vertical else boxes[k].width for k in row) / 2
            for key in row:
                if isinstance(key, int):
                    p = points[key]
                    if vertical:
                        entry, departure = (
                            Point(p.x, p.y - half),
                            Point(p.x, p.y + half),
                        )
                    else:
                        entry, departure = (
                            Point(p.x - half, p.y),
                            Point(p.x + half, p.y),
                        )
                    passes[key] = (departure, entry) if reverse else (entry, departure)

        def coordinate(index: int) -> Length:
            return points[index].x if vertical else points[index].y

        waypoints = {}
        for keys, indices in graph.guides.items():
            bends: list[Point] = []
            for _, run in groupby(indices, coordinate):
                aligned = list(run)
                bends.extend((passes[aligned[0]][0], passes[aligned[-1]][1]))
            for name in keys:
                waypoints[name] = tuple(bends)
        return waypoints

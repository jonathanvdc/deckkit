"""Measured layers for directed acyclic graphs."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass

from ..geometry import Bounds, Point
from ..units import Length, pt
from ._layers import _Layers
from ._ordering import LayerGraph, Vertex
from .layout import GraphLayoutContext


def _ranks(context: GraphLayoutContext) -> dict[str, int]:
    """Longest path from any source, in topological order."""
    children: dict[str, list[str]] = {key: [] for key in context.nodes}
    incoming = dict.fromkeys(context.nodes, 0)
    for parent, child in context.edges:
        children[parent].append(child)
        incoming[child] += 1

    ready = [key for key in context.nodes if not incoming[key]]
    ranks = dict.fromkeys(context.nodes, 0)
    for parent in ready:
        for child in children[parent]:
            ranks[child] = max(ranks[child], ranks[parent] + 1)
            incoming[child] -= 1
            if incoming[child] == 0:
                ready.append(child)
    if len(ready) != len(context.nodes):
        raise ValueError(
            "LayeredLayout found a cycle. Move feedback edges to Graph annotations"
        )
    return ranks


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


@dataclass(frozen=True)
class LayeredLayout(_Layers):
    """Arrange directed edges in successive layers, allowing shared children."""

    def positions(self, context: GraphLayoutContext) -> Mapping[str, Point]:
        graph = LayerGraph.build(_ranks(context), context.edges)
        graph.reduce_crossings()
        empty = Bounds(pt(0), pt(0), pt(0), pt(0))
        boxes: dict[Vertex, Bounds] = {
            k: context.nodes[k] if isinstance(k, str) else empty for k in graph.incoming
        }
        breadth = {k: self._breadth(b) for k, b in boxes.items()}
        cross = _align(graph, breadth, self.node_spacing)
        points = self._project(graph.layers, boxes, cross)
        return {k: points[k] for k in context.nodes}

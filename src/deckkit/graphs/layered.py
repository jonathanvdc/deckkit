"""Measured layers for directed acyclic graphs."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass

from ..geometry import Point
from ..units import pt
from ._layers import _Layers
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


@dataclass(frozen=True)
class LayeredLayout(_Layers):
    """Arrange directed edges in successive layers, allowing shared children."""

    def positions(self, context: GraphLayoutContext) -> Mapping[str, Point]:
        ranks = _ranks(context)
        layers: list[list[str]] = [[] for _ in range(max(ranks.values()) + 1)]
        for key, rank in ranks.items():
            layers[rank].append(key)

        breadth = {k: self._breadth(b) for k, b in context.nodes.items()}
        widths = [
            sum((breadth[k] for k in layer), pt(0))
            + self.node_spacing * (len(layer) - 1)
            for layer in layers
        ]
        span = max(widths)
        cross = {}
        for layer, width in zip(layers, widths):
            cursor = (span - width) / 2
            for key in layer:
                cross[key] = cursor + breadth[key] / 2
                cursor += breadth[key] + self.node_spacing
        return self._project(layers, context.nodes, cross)

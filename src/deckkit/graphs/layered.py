"""Measured layers for directed acyclic graphs."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from itertools import groupby
from typing import Literal

from ..geometry import Bounds, Point
from ..units import Length, pt
from ._alignment import coordinates, order_columns
from ._constraints import Constraint, Constraints
from ._layers import _Layers
from ._ordering import LayerGraph, Vertex
from ._ranking import ranks as assign_ranks
from .constraints import AlignCenters, AlignPorts, LayerGap, LayerOrder, SameLayer
from .layout import GraphLayoutContext, GraphLayoutResult


@dataclass(frozen=True)
class LayeredLayout(_Layers):
    """Arrange directed edges in successive layers, allowing shared children."""

    constraints: Sequence[Constraint] = ()
    ordering: Literal["automatic", "declared"] = "automatic"

    def __post_init__(self) -> None:
        super().__post_init__()
        if self.ordering not in ("automatic", "declared"):
            raise ValueError("LayeredLayout ordering must be automatic or declared")
        rules = tuple(self.constraints)
        for rule in rules:
            if not isinstance(
                rule, (SameLayer, LayerGap, LayerOrder, AlignCenters, AlignPorts)
            ):
                raise TypeError(f"Unsupported LayeredLayout constraint {rule!r}")
        object.__setattr__(self, "constraints", rules)

    def layout(self, context: GraphLayoutContext) -> GraphLayoutResult:
        constraints = Constraints.compile(
            context, self.constraints, vertical=self.direction in ("down", "up")
        )
        ranks = assign_ranks(context, constraints)
        # Empty layers add spacing but need neither rows nor routing guides.
        occupied = sorted(set(ranks.values()))
        indices = {rank: i for i, rank in enumerate(occupied)}
        rows = {k: indices[v] for k, v in ranks.items()}
        graph = LayerGraph.build(rows, context.topology)
        orders = constraints.layer_orders(rows, self.ordering == "declared")
        columns = constraints.columns
        if columns:
            order_columns(graph, columns, constraints.shifts, rows, orders)
        else:
            graph.reduce_crossings(orders)
        empty = Bounds(pt(0), pt(0), pt(0), pt(0))
        boxes: dict[Vertex, Bounds] = {
            k: context.nodes[k].reserved if isinstance(k, str) else empty
            for k in graph.incoming
        }
        breadth = {k: self._breadth(b) for k, b in boxes.items()}
        cross = coordinates(
            graph, breadth, self.node_spacing, columns, constraints.shifts
        )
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
        for name, indices in graph.guides.items():
            bends: list[Point] = []
            for _, run in groupby(indices, coordinate):
                aligned = list(run)
                bends.extend((passes[aligned[0]][0], passes[aligned[-1]][1]))
            waypoints[name] = tuple(bends)
        return waypoints

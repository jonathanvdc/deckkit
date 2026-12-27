"""Measured layers for directed acyclic graphs."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from itertools import groupby
from typing import Literal

from ..geometry import Bounds, Point
from ..units import Length, pt
from ._alignment import coordinates
from ._constraints import Constraints
from ._layers import _Layers
from ._ordering import LayerGraph, Vertex
from ._placement import refine
from ._ranking import ranks as assign_ranks
from .constraints import Align, LayerConstraint, LayerGap, LayerOrder, SameLayer
from .layout import GraphLayoutContext, GraphLayoutResult
from .reference import KeepPositions


@dataclass(frozen=True)
class LayeredLayout(_Layers):
    """Arrange directed edges in successive layers, allowing shared children."""

    constraints: Iterable[LayerConstraint] = ()
    ordering: Literal["automatic", "declared"] = "automatic"

    def __post_init__(self) -> None:
        super().__post_init__()
        if self.ordering not in ("automatic", "declared"):
            raise ValueError("LayeredLayout ordering must be automatic or declared")
        rules = tuple(self.constraints)
        for rule in rules:
            if not isinstance(
                rule, (SameLayer, LayerGap, LayerOrder, Align, KeepPositions)
            ) and not callable(getattr(rule, "relations", None)):
                raise TypeError(f"Unsupported LayeredLayout constraint {rule!r}")
        object.__setattr__(self, "constraints", rules)

    def layout(self, context: GraphLayoutContext) -> GraphLayoutResult:
        axes = self._axes
        constraints = Constraints.compile(
            context, self.constraints, vertical=axes.vertical
        )
        ranks = assign_ranks(context, constraints)
        # Empty layers add spacing but need neither rows nor routing guides.
        occupied = sorted(set(ranks.values()))
        indices = {rank: i for i, rank in enumerate(occupied)}
        rows = {k: indices[v] for k, v in ranks.items()}
        graph = LayerGraph.build(rows, context.topology)
        orders = constraints.layer_orders(rows, self.ordering == "declared")
        columns = constraints.columns
        empty = Bounds(pt(0), pt(0), pt(0), pt(0))
        boxes: dict[Vertex, Bounds] = {
            k: context.nodes[k].reserved if isinstance(k, str) else empty
            for k in graph.incoming
        }
        breadth = {k: axes.breadth(b) for k, b in boxes.items()}
        graph, cross = coordinates(
            graph, breadth, self.node_spacing, columns, constraints.shifts, rows, orders
        )
        points = self._project(graph.layers, boxes, cross, occupied)
        if constraints.positions:
            refined = refine(
                graph,
                points,
                boxes,
                constraints,
                axes.vertical,
                axes.reverse,
                orders,
                self.node_spacing,
            )
            return GraphLayoutResult(
                refined.centers,
                self._waypoints(graph, points, boxes),
                unmet=refined.unmet,
            )
        return GraphLayoutResult(
            {k: points[k] for k in context.nodes}, self._waypoints(graph, points, boxes)
        )

    def _waypoints(
        self,
        graph: LayerGraph,
        points: Mapping[Vertex, Point],
        boxes: Mapping[Vertex, Bounds],
    ) -> dict[str, tuple[Point, ...]]:
        if not graph.guides:
            return {}
        # Traverse the full thickness of each skipped layer along its reserved
        # channel. Diagonal transitions happen in the gaps between layers.
        axes = self._axes
        passes: dict[int, tuple[Point, Point]] = {}
        for row in graph.layers:
            half = max(axes.depth(boxes[k]) for k in row) / 2
            for key in row:
                if isinstance(key, int):
                    cross, along = axes.cross(points[key]), axes.along(points[key])
                    entry = axes.point(cross, along - half)
                    departure = axes.point(cross, along + half)
                    passes[key] = (
                        (departure, entry) if axes.reverse else (entry, departure)
                    )

        def coordinate(index: int) -> Length:
            return axes.cross(points[index])

        waypoints = {}
        for name, indices in graph.guides.items():
            bends: list[Point] = []
            for _, run in groupby(indices, coordinate):
                aligned = list(run)
                bends.extend((passes[aligned[0]][0], passes[aligned[-1]][1]))
            waypoints[name] = tuple(bends)
        return waypoints

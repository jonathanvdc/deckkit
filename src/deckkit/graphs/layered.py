"""Measured layers for directed acyclic graphs."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Literal

from ..constraints import PreferenceViolation
from ..constraints._model import is_position_constraint
from ..geometry import Bounds, Point
from ..units import Length, pt
from ._alignment import coordinates
from ._constraints import Constraints
from ._guides import waypoints
from ._layers import Direction, LayerGeometry, _Layers
from ._ordering import LayerGraph, Vertex
from ._placement import refine
from ._ranking import ranks as assign_ranks
from .constraints import Align, LayerConstraint, LayerGap, LayerOrder, SameLayer
from .layout import GraphLayoutContext, GraphLayoutResult
from .reference import KeepPositions


@dataclass(frozen=True, init=False)
class LayeredLayout(_Layers):
    """Arrange directed edges in successive layers, allowing shared children."""

    constraints: tuple[LayerConstraint, ...] = ()
    ordering: Literal["automatic", "declared"] = "automatic"

    def __init__(
        self,
        direction: Direction = _Layers.direction,
        node_spacing: Length = _Layers.node_spacing,
        layer_spacing: Length = _Layers.layer_spacing,
        constraints: Iterable[LayerConstraint] = (),
        ordering: Literal["automatic", "declared"] = "automatic",
    ) -> None:
        super().__init__(direction, node_spacing, layer_spacing)
        if ordering not in ("automatic", "declared"):
            raise ValueError("LayeredLayout ordering must be automatic or declared")
        object.__setattr__(self, "ordering", ordering)
        rules = tuple(constraints)
        for rule in rules:
            if not isinstance(
                rule, (SameLayer, LayerGap, LayerOrder, Align, KeepPositions)
            ) and not is_position_constraint(rule):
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
        geometry = LayerGeometry(axes, boxes, self.node_spacing)
        graph, cross = coordinates(
            graph,
            geometry.breadth,
            geometry.gap,
            columns,
            constraints.shifts,
            rows,
            orders,
        )
        projection = self._project(
            graph.layers, boxes, cross, context.topology, occupied
        )
        points = projection.points
        centers: Mapping[str, Point]
        unmet: tuple[PreferenceViolation, ...] = ()
        if constraints.positions:
            graph, result = refine(graph, projection, geometry, constraints, orders)
            centers, unmet = result.centers, result.unmet
        else:
            centers = {k: points[k] for k in context.nodes}
        return GraphLayoutResult(
            centers, waypoints(graph, geometry, points, centers), unmet=unmet
        )

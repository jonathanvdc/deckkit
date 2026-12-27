"""Measured layers for directed acyclic graphs."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Literal

from ..constraints import PreferenceViolation
from ..geometry import Bounds, Point
from ..units import pt
from ._alignment import coordinates
from ._constraints import Constraints
from ._guides import waypoints
from ._layers import LayerGeometry, _Layers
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
        points = self._project(graph.layers, boxes, cross, occupied)
        centers: Mapping[str, Point]
        unmet: tuple[PreferenceViolation, ...] = ()
        if constraints.positions:
            graph, result = refine(graph, points, geometry, constraints, orders)
            centers, unmet = result.centers, result.unmet
        else:
            centers = {k: points[k] for k in context.nodes}
        return GraphLayoutResult(
            centers, waypoints(graph, geometry, points, centers), unmet=unmet
        )

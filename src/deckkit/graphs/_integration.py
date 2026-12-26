"""Bridge measured views and resolved connector annotations to graph geometry."""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from types import MappingProxyType
from typing import TYPE_CHECKING

from ..annotations import Annotated
from ..geometry import Point
from ..identity import ViewIdentity
from ..layout import LayoutChild, LayoutContext, LayoutPlan, Placement, ProposedSize
from ..layouts.annotations import AnnotatedLayout, ResolvedAnnotation, ResolvedConnector
from ..units import pt
from ..views import LayoutView, View
from ._routing import Automatic, GraphRouter
from .layout import GraphLayout, GraphLayoutContext, GraphLayoutResult, LayoutEdge

if TYPE_CHECKING:
    from .graph import Edge, Graph


@dataclass(frozen=True)
class _NodePlan(LayoutPlan):
    edges: tuple[LayoutEdge, ...] = ()
    keys: tuple[str, ...] = ()
    waypoints: Mapping[str, tuple[Point, ...]] = field(default_factory=dict)


@dataclass(frozen=True)
class _NodeLayout:
    keys: tuple[str, ...]
    edges: tuple[LayoutEdge, ...]
    strategy: GraphLayout

    def measure(
        self,
        proposal: ProposedSize,
        children: Sequence[LayoutChild],
        context: LayoutContext,
    ) -> LayoutPlan:
        plans = [child.measure(ProposedSize()) for child in children]
        nodes = {key: plan.bounds for key, plan in zip(self.keys, plans)}
        result = self.strategy.layout(
            GraphLayoutContext(MappingProxyType(nodes), self.edges, proposal)
        )
        if not isinstance(result, GraphLayoutResult):
            raise TypeError("Graph layout must return a GraphLayoutResult")
        centers = result.centers
        if nodes.keys() != centers.keys():
            missing = sorted(nodes.keys() - centers.keys())
            extra = sorted(centers.keys() - nodes.keys())
            raise ValueError(
                f"Graph positions must match nodes (missing {missing}, unknown {extra})"
            )
        unknown = result.waypoints.keys() - {edge.key for edge in self.edges}
        if unknown:
            raise ValueError(
                f"Graph waypoints refer to unknown edges {sorted(unknown)}"
            )

        # Preserve space between the authored origin and the first node.
        # Expand to the left or above it if a node extends past zero.
        frames = [
            box.translated(centers[k].x - box.width / 2, centers[k].y - box.height / 2)
            for k, box in nodes.items()
        ]
        left = min(pt(0), min(b.x for b in frames))
        top = min(pt(0), min(b.y for b in frames))
        right = max(pt(0), max(b.x + b.width for b in frames))
        bottom = max(pt(0), max(b.y + b.height for b in frames))
        guides = {
            edge.key: tuple(
                Point(p.x - left, p.y - top) for p in result.waypoints[edge.key]
            )
            for edge in self.edges
            if edge.automatic and edge.key in result.waypoints
        }
        return _NodePlan(
            right - left,
            bottom - top,
            tuple(
                Placement(child, plan, b.x - left, b.y - top, propagates_guides=False)
                for child, plan, b in zip(children, plans, frames)
            ),
            edges=self.edges,
            keys=self.keys,
            waypoints=MappingProxyType(guides),
        )


class _EdgeLayout(AnnotatedLayout):
    def _annotations_for(self, main: LayoutPlan) -> tuple[ResolvedAnnotation, ...]:
        if not isinstance(main, _NodePlan):
            return self.annotations
        boxes = {key: p.bounds for key, p in zip(main.keys, main.placements)}
        # Hidden edges also occupy a lane so builds never recenter a bundle.
        pairs = [(link.source, link.target) for link in main.edges]
        counts = Counter(
            pair for pair, link in zip(pairs, main.edges) if link.automatic
        )
        seen: Counter[tuple[str, str]] = Counter()
        annotations = list(self.annotations)
        for i, link in enumerate(main.edges):
            edge = annotations[i]
            if isinstance(edge, ResolvedConnector) and isinstance(
                edge.route, Automatic
            ):
                obstacles = tuple(
                    box
                    for key, box in boxes.items()
                    if key not in (link.source, link.target)
                )
                pair = pairs[i]
                route = GraphRouter(
                    obstacles,
                    edge.route.clearance,
                    loop=link.source == link.target,
                    index=seen[pair],
                    count=counts[pair],
                )
                seen[pair] += 1
                annotations[i] = replace(
                    edge,
                    route=route,
                    waypoints=main.waypoints.get(link.key, ()),
                )
        return tuple(annotations)


class _Diagram(Annotated):
    def resolve_layout(self, lookup: Callable[[str], ViewIdentity]) -> AnnotatedLayout:
        plan = super().resolve_layout(lookup)
        return _EdgeLayout(plan.annotations, plan.background_indices)


@dataclass(frozen=True, init=False)
class _Nodes(LayoutView):
    _scope_child_contents = True
    policy: _NodeLayout

    def __init__(
        self, nodes: Mapping[str, View], edges: tuple[Edge, ...], layout: GraphLayout
    ) -> None:
        super().__init__(*(view.key(key) for key, view in nodes.items()))
        object.__setattr__(
            self,
            "policy",
            _NodeLayout(
                tuple(nodes),
                tuple(
                    LayoutEdge(
                        str(edge.key),
                        *edge.endpoints,
                        automatic=isinstance(edge.route, Automatic),
                        constrain=edge.constrain,
                    )
                    for edge in edges
                ),
                layout,
            ),
        )

    def resolve_layout(self, lookup: Callable[[str], ViewIdentity]) -> _NodeLayout:
        return self.policy


def graph_view(graph: Graph) -> View:
    return _Diagram(
        _Nodes(graph.nodes, graph.edges, graph.layout), *graph.edges, *graph.annotations
    )

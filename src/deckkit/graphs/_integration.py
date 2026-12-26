"""Bridge measured views and resolved connector annotations to graph geometry."""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import TYPE_CHECKING

from ..annotations import Annotated
from ..geometry import Bounds, Point
from ..identity import ViewIdentity
from ..layout import LayoutChild, LayoutContext, LayoutPlan, Placement, ProposedSize
from ..layouts.annotations import (
    AnchorGeometry,
    AnchorTarget,
    AnnotatedLayout,
    ResolvedAnnotation,
    ResolvedConnector,
)
from ..units import pt
from ..views import LayoutView, View
from ._connections import route_connections
from ._ports import distribute_ports
from ._routing import Automatic
from .layout import GraphLayout, GraphLayoutContext, GraphLayoutResult, LayoutEdge
from .port import as_port

if TYPE_CHECKING:
    from .graph import Edge, Graph


@dataclass(frozen=True)
class _NodeRouting:
    edges: tuple[LayoutEdge, ...] = ()
    keys: tuple[str, ...] = ()
    unavailable: frozenset[str] = frozenset()
    waypoints: Mapping[str, tuple[Point, ...]] = field(default_factory=dict)


@dataclass(frozen=True)
class _NodeLayout:
    keys: tuple[str, ...]
    edges: tuple[LayoutEdge, ...]
    strategy: GraphLayout
    hidden: frozenset[str]

    def measure(
        self,
        proposal: ProposedSize,
        children: Sequence[LayoutChild],
        context: LayoutContext,
    ) -> LayoutPlan:
        plans = {
            key: child.measure(ProposedSize())
            for key, child in zip(self.keys, children)
        }
        nodes = {key: plan.node_geometry for key, plan in plans.items()}
        unavailable = set()
        for edge in self.edges:
            for port in (edge.source_port, edge.target_port):
                if port is None or port.member is None:
                    continue
                member = nodes[port.node].members.get(port.member)
                if member is None:
                    raise ValueError(
                        f"Unknown member {port.member!r} on graph node {port.node!r}"
                    )
                if member.bounds is None:
                    if edge.key not in self.hidden:
                        raise ValueError(
                            f"Unavailable member {port.member!r} on graph node {port.node!r} in visible edge {edge.key!r}"
                        )
                    unavailable.add(edge.key)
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
            node.reserved.translated(
                centers[k].x - node.reserved.width / 2,
                centers[k].y - node.reserved.height / 2,
            )
            for k, node in nodes.items()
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
        return LayoutPlan.box(
            right - left,
            bottom - top,
            tuple(
                Placement(child, plan, b.x - left, b.y - top, propagates_guides=False)
                for child, plan, b in zip(children, plans.values(), frames)
            ),
            payload=_NodeRouting(
                edges=self.edges,
                keys=self.keys,
                unavailable=frozenset(unavailable),
                waypoints=MappingProxyType(guides),
            ),
        )


class _Inactive(ResolvedAnnotation):
    """Keep the hidden child in the view tree without inventing a route."""

    available = False
    inherit_visibility = True

    @property
    def dependencies(self) -> tuple[AnchorTarget, ...]:
        return ()

    def place(
        self,
        child: LayoutChild,
        bounds: Mapping[AnchorTarget, AnchorGeometry],
        container: Bounds,
    ) -> Placement:
        return Placement(child, child.measure(ProposedSize(pt(0), pt(0))))


class _EdgeLayout(AnnotatedLayout):
    def _annotations_for(
        self, main: LayoutPlan, bounds: Mapping[AnchorTarget, AnchorGeometry]
    ) -> tuple[ResolvedAnnotation, ...]:
        routing = main.payload
        if not isinstance(routing, _NodeRouting):
            return self.annotations
        connections = {}
        for link, annotation in zip(routing.edges, self.annotations):
            if link.key not in routing.unavailable:
                assert isinstance(annotation, ResolvedConnector)
                connections[link.key] = annotation
        assigned = distribute_ports(
            routing.edges, connections, bounds, routing.waypoints
        )
        routed = route_connections(
            dict(zip(routing.keys, main.placements)),
            routing.edges,
            assigned,
            routing.waypoints,
        )
        return (
            *(routed.get(link.key, _Inactive()) for link in routing.edges),
            *self.annotations[len(routing.edges) :],
        )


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
                        source_port=as_port(edge.start),
                        target_port=as_port(edge.end),
                    )
                    for edge in edges
                ),
                layout,
                frozenset(str(e.key) for e in edges if e.visible is not True),
            ),
        )

    def resolve_layout(self, lookup: Callable[[str], ViewIdentity]) -> _NodeLayout:
        return self.policy


def graph_view(graph: Graph) -> View:
    return _Diagram(
        _Nodes(graph.nodes, graph.edges, graph.layout), *graph.edges, *graph.annotations
    )

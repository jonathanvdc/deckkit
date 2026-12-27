"""Bridge measured views and resolved connector annotations to graph geometry."""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from types import MappingProxyType
from typing import TYPE_CHECKING

from ..annotations import Annotated
from ..geometry import Point
from ..identity import ViewIdentity
from ..layout import (
    AnchorGeometry,
    AnchorTarget,
    Arrangement,
    LayoutChild,
    LayoutChildInfo,
    LayoutContext,
    LayoutDependencies,
    LayoutPlan,
    LayoutResult,
    LayoutValueKey,
    LayoutValues,
    Measurement,
    Placement,
    ProposedSize,
)
from ..layout.policies import PositionDecisions
from ..layout.policies.annotations import (
    AnnotatedLayout,
    ResolvedAnchor,
    ResolvedAnnotation,
    ResolvedConnector,
    ResolvedPathAnchor,
)
from ..units import Length
from ..views import LayoutView, View
from ._connections import route_connections
from ._decisions import EdgeBinding, GraphDecisions, PortBinding
from ._label_space import SPACES, Reservation, measure_spaces, reservations
from ._ports import distribute_ports
from ._routing import Automatic
from .layout import (
    GraphLayout,
    GraphLayoutContext,
    LayoutEdge,
    NodeGeometry,
)
from .port import Port, as_port

if TYPE_CHECKING:
    from .graph import Edge, Graph


@dataclass(frozen=True)
class _NodeRouting:
    edges: tuple[LayoutEdge, ...] = ()
    keys: tuple[str, ...] = ()
    waypoints: Mapping[str, tuple[Point, ...]] = field(default_factory=dict)


_ROUTING = LayoutValueKey("graph.routing", _NodeRouting)


@dataclass(frozen=True)
class _NodeLayout:
    @staticmethod
    def dependencies(children: Sequence[LayoutChildInfo]) -> LayoutDependencies:
        return LayoutDependencies.combining(children).reading(SPACES)

    keys: tuple[str, ...]
    edges: tuple[LayoutEdge, ...]
    strategy: GraphLayout
    forced_visible: frozenset[str]

    def measure(
        self,
        proposal: ProposedSize,
        children: Sequence[LayoutChild],
        context: LayoutContext,
    ) -> LayoutPlan:
        labels = context.environment.get(SPACES)
        environment = context.environment.without(SPACES)
        plans = {
            key: child.measure(ProposedSize(), environment=environment)
            for key, child in zip(self.keys, children)
        }
        nodes = {
            key: NodeGeometry.from_result(measured.result)
            for key, measured in plans.items()
        }
        graph = GraphLayoutContext(MappingProxyType(nodes), self.edges, proposal)
        for edge in self.edges:
            for port in (edge.source_port, edge.target_port):
                if port is None:
                    continue
                if edge.key in self.forced_visible:
                    graph.require_port_bounds(port)
                else:
                    graph.port_bounds(port)
        if labels is not None:
            by_identity = {
                plan.child.view_identity: nodes[key] for key, plan in plans.items()
            }
            graph = replace(graph, edges=labels.apply(self.edges, by_identity))
        result = graph.place(self.strategy)
        arranged = Arrangement.centered(plans, result.centers)
        offset = arranged.offset
        guides = {
            edge.key: tuple(
                Point(p.x + offset.x, p.y + offset.y)
                for p in result.waypoints[edge.key]
            )
            for edge in self.edges
            if edge.automatic and edge.key in result.waypoints
        }
        return LayoutPlan(
            arranged.geometry,
            arranged.placements,
            decisions=PositionDecisions.from_violations(result.unmet),
            values=LayoutValues().with_value(
                _ROUTING,
                _NodeRouting(
                    edges=graph.edges,
                    keys=self.keys,
                    waypoints=MappingProxyType(guides),
                ),
            ),
        )


@dataclass(frozen=True)
class _EdgeLayout(AnnotatedLayout):
    requests: tuple[Reservation, ...] = ()

    @staticmethod
    def dependencies(children: Sequence[LayoutChildInfo]) -> LayoutDependencies:
        return LayoutDependencies.combining(children).providing(SPACES)

    def _measure_content(
        self,
        content: LayoutChild,
        proposal: ProposedSize,
        annotations: Sequence[LayoutChild],
        context: LayoutContext,
    ) -> Measurement:
        if not self.requests:
            return content.measure(proposal)
        spaces = measure_spaces(self.requests, annotations, self.annotations)
        return content.measure(
            proposal, environment=context.environment.with_value(SPACES, spaces)
        )

    def _annotations_for(
        self, main: LayoutResult, bounds: Mapping[AnchorTarget, AnchorGeometry]
    ) -> tuple[ResolvedAnnotation, ...]:
        routing = main.values.require(_ROUTING)
        connections = {}
        for link, annotation in zip(routing.edges, self.annotations):
            assert isinstance(annotation, ResolvedConnector)
            # Distribute only routes with both endpoints. The annotation
            # resolver handles suppressed or missing targets in every layer.
            if annotation.start.target in bounds and annotation.end.target in bounds:
                connections[link.key] = annotation
        assigned = distribute_ports(
            routing.edges, connections, bounds, routing.waypoints
        )
        routed = route_connections(
            dict(zip(routing.keys, main.placements)),
            routing.edges,
            assigned,
            routing.waypoints,
            bounds,
        )
        return (
            # Retain the original dependencies for removed members. The ordinary
            # annotation resolver suppresses them and any dependent labels.
            *(
                routed.get(link.key, original)
                for link, original in zip(routing.edges, self.annotations)
            ),
            *self.annotations[len(routing.edges) :],
        )

    def _assemble(
        self,
        content: Placement,
        placed: Sequence[tuple[ResolvedAnnotation, Placement]],
        authored: int,
        bounds: Mapping[AnchorTarget, AnchorGeometry],
    ) -> LayoutPlan:
        plan = super()._assemble(content, placed, authored, bounds)
        routing = content.result.values.require(_ROUTING)

        def bind(
            key: str,
            port: Port | None,
            anchor: ResolvedAnchor | ResolvedPathAnchor,
            routed: bool,
        ) -> PortBinding:
            assert isinstance(anchor, ResolvedAnchor)
            region = bounds.get(anchor.target)
            assigned = (
                anchor.endpoint(region).point
                if routed and region is not None and anchor.position is not None
                else None
            )
            return PortBinding(port or Port(key), assigned)

        edges = []
        for link, (annotation, placement) in zip(routing.edges, placed):
            assert isinstance(annotation, ResolvedConnector)
            routed = placement.exports.path is not None
            edges.append(
                EdgeBinding(
                    link.key,
                    placement.child.view_identity,
                    bind(link.source, link.source_port, annotation.start, routed),
                    bind(link.target, link.target_port, annotation.end, routed),
                )
            )
        decisions = GraphDecisions(
            content=content.child.view_identity,
            nodes=tuple(
                (key, item.child.view_identity)
                for key, item in zip(routing.keys, content.children)
            ),
            edges=tuple(edges),
        )
        return replace(plan, decisions=decisions)


@dataclass(frozen=True, init=False)
class _Diagram(Annotated):
    edges: tuple[Edge, ...]

    def __init__(self, graph: Graph) -> None:
        super().__init__(
            _Nodes(graph.nodes, graph.edges, graph.layout),
            *graph.edges,
            *graph.annotations,
        )
        object.__setattr__(self, "edges", graph.edges)

    def resolve_layout(self, lookup: Callable[[str], ViewIdentity]) -> AnnotatedLayout:
        layout = super().resolve_layout(lookup)
        margins: dict[AnchorTarget, tuple[str, Length]] = {
            lookup(str(edge.key)): (str(edge.key), edge.label_clearance + edge.gap)
            for edge in self.edges
            if edge.label_clearance is not None
        }
        annotations, requests = reservations(layout.annotations, margins)
        return _EdgeLayout(annotations, layout.background_indices, requests)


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
                        automatic=type(edge.route) is Automatic,
                        constrain=edge.constrain,
                        source_port=as_port(edge.start),
                        target_port=as_port(edge.end),
                    )
                    for edge in edges
                ),
                layout,
                frozenset(str(e.key) for e in edges if e.visible is True),
            ),
        )

    def resolve_layout(self, lookup: Callable[[str], ViewIdentity]) -> _NodeLayout:
        return self.policy


def graph_view(graph: Graph) -> View:
    return _Diagram(graph)

"""Bridge measured views and resolved connector annotations to graph geometry."""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field, replace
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
from ._ports import distribute_ports
from ._routing import Automatic, GraphRouter
from .layout import GraphLayout, GraphLayoutContext, GraphLayoutResult, LayoutEdge, Port

if TYPE_CHECKING:
    from .graph import Edge, Graph


@dataclass(frozen=True)
class _NodePlan(LayoutPlan):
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
        nodes = {key: plan.geometry for key, plan in plans.items()}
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
        return _NodePlan(
            right - left,
            bottom - top,
            tuple(
                Placement(child, plan, b.x - left, b.y - top, propagates_guides=False)
                for child, plan, b in zip(children, plans.values(), frames)
            ),
            edges=self.edges,
            keys=self.keys,
            unavailable=frozenset(unavailable),
            waypoints=MappingProxyType(guides),
        )


def _obstacles(
    boxes: Mapping[str, Bounds],
    members: Mapping[str, Mapping[str, Bounds]],
    link: LayoutEdge,
) -> tuple[Bounds, ...]:
    # An edge can cross the enclosure of its own node. Other members
    # inside that enclosure still obstruct the path.
    obstacles = [
        box for key, box in boxes.items() if key not in (link.source, link.target)
    ]
    for key in dict.fromkeys((link.source, link.target)):
        if key in members:
            endpoints = {
                port.member
                for port in (link.source_port, link.target_port)
                if port and port.node == key and port.member is not None
            }
            if endpoints:
                obstacles.extend(
                    b for name, b in members[key].items() if name not in endpoints
                )
    return tuple(obstacles)


class _Inactive(ResolvedAnnotation):
    """Keep the hidden child in the view tree without inventing a route."""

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
        if not isinstance(main, _NodePlan):
            return self.annotations
        boxes = {}
        members = {}
        for key, p in zip(main.keys, main.placements):
            geometry = p.plan.geometry
            boxes[key] = p.transform.bounds(geometry.enclosure)
            members[key] = {
                name: p.transform.bounds(m.bounds)
                for name, m in geometry.members.items()
                if m.obstacle and m.bounds is not None
            }
        annotations = list(self.annotations)
        for i, link in enumerate(main.edges):
            if link.key in main.unavailable:
                annotations[i] = _Inactive()
        distribute_ports(main.edges, annotations, bounds, main.waypoints)
        # Distributed ends already have separate lanes. Keep hidden links
        # in both counts so revealing an edge does not move its neighbors.
        pairs = [
            (
                link.source,
                link.source_port,
                link.target,
                link.target_port,
                link.key if link.distributed else None,
            )
            for link in main.edges
        ]
        counts = Counter(
            pair
            for pair, link in zip(pairs, main.edges)
            if link.automatic and link.key not in main.unavailable
        )
        seen: Counter[tuple[str, Port | None, str, Port | None, str | None]] = Counter()
        for i, link in enumerate(main.edges):
            edge = annotations[i]
            if isinstance(edge, ResolvedConnector) and isinstance(
                edge.route, Automatic
            ):
                source = link.source_port.member if link.source_port else None
                target = link.target_port.member if link.target_port else None
                pair = pairs[i]
                route = GraphRouter(
                    _obstacles(boxes, members, link),
                    edge.route.clearance,
                    loop=link.source == link.target and source == target,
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
                        source_port=edge.start
                        if isinstance(edge.start, Port)
                        else None,
                        target_port=edge.end if isinstance(edge.end, Port) else None,
                    )
                    for edge in edges
                ),
                layout,
                frozenset(str(e.key) for e in edges if not e.visible),
            ),
        )

    def resolve_layout(self, lookup: Callable[[str], ViewIdentity]) -> _NodeLayout:
        return self.policy


def graph_view(graph: Graph) -> View:
    return _Diagram(
        _Nodes(graph.nodes, graph.edges, graph.layout), *graph.edges, *graph.annotations
    )

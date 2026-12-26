"""Compose keyed views with ordinary connector and label annotations."""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field, replace
from types import MappingProxyType

from .._routing import Route, RoutingContext
from ..annotations import (
    Anchor,
    Annotated,
    Annotation,
    AnnotationLayer,
    Connector,
    PathAnchor,
)
from ..context import Context
from ..geometry import PathGeometry
from ..identity import ViewIdentity
from ..layout import LayoutPlan
from ..layouts.annotations import AnnotatedLayout, ResolvedAnnotation, ResolvedConnector
from ..views import CompositeView, LayoutView, View
from ..views.view import _as_view
from .layout import GraphLayout, LayoutEdge, _Key, _keyed, _NodeLayout, _NodePlan


@dataclass(frozen=True)
class _AutomaticRoute:
    def route(self, context: RoutingContext) -> PathGeometry:
        return context.via(*context.waypoints)


class _EdgeLayout(AnnotatedLayout):
    def _annotations_for(self, main: LayoutPlan) -> tuple[ResolvedAnnotation, ...]:
        if not isinstance(main, _NodePlan) or not main.waypoints:
            return self.annotations
        annotations = list(self.annotations)
        for i, points in main.waypoints.items():
            edge = annotations[i]
            if isinstance(edge, ResolvedConnector) and isinstance(
                edge.route, _AutomaticRoute
            ):
                annotations[i] = replace(edge, waypoints=points)
        return tuple(annotations)


class _Diagram(Annotated):
    def resolve_layout(self, lookup: Callable[[str], ViewIdentity]) -> AnnotatedLayout:
        plan = super().resolve_layout(lookup)
        return _EdgeLayout(plan.annotations, plan.background_indices)


@dataclass(frozen=True)
class Edge(Connector):
    """A directed connection between graph nodes, painted behind them by default."""

    start: str | int | Anchor
    end: str | int | Anchor
    layer: AnnotationLayer = "background"
    route: Route = field(default_factory=_AutomaticRoute)

    def __post_init__(self) -> None:
        super().__post_init__()
        if isinstance(self.start, PathAnchor) or isinstance(self.end, PathAnchor):
            raise TypeError(
                "Graph edges join nodes. Use a Connector annotation for a PathAnchor"
            )

    @property
    def endpoints(self) -> tuple[str, str]:
        def key(endpoint: str | int | Anchor) -> str:
            return str(endpoint.target if isinstance(endpoint, Anchor) else endpoint)

        return key(self.start), key(self.end)


@dataclass(frozen=True, init=False)
class _Nodes(LayoutView):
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
                        automatic=isinstance(edge.route, _AutomaticRoute),
                    )
                    for edge in edges
                ),
                layout,
            ),
        )

    def resolve_layout(self, lookup: Callable[[str], ViewIdentity]) -> _NodeLayout:
        return self.policy


@dataclass(frozen=True, init=False)
class Graph(CompositeView):
    """A graph has its own key scope. Only edges participate in node layout."""

    nodes: Mapping[str, View]
    edges: tuple[Edge, ...]
    layout: GraphLayout
    annotations: tuple[Annotation, ...]

    def __init__(
        self,
        nodes: Mapping[_Key, str | View],
        edges: Iterable[Edge] = (),
        *,
        layout: GraphLayout,
        annotations: Iterable[Annotation] = (),
    ) -> None:
        views = {k: _as_view(v, "Graph node") for k, v in _keyed(nodes).items()}
        if not views:
            raise ValueError("Graph requires at least one node")
        if not callable(getattr(layout, "positions", None)):
            raise TypeError("Expected a graph layout with a positions method")
        links = tuple(edges)
        extras = tuple(annotations)
        if not all(isinstance(item, Annotation) for item in extras):
            raise TypeError("Graph annotations must be Annotation values")
        for edge in links:
            if not isinstance(edge, Edge):
                raise TypeError("Graph edges must be Edge values")
            for key in edge.endpoints:
                if key not in views:
                    raise ValueError(
                        f"Unknown graph node {key!r} in edge {edge.endpoints!r}"
                    )
        # Inserting unrelated edges on later builds must not rename existing links.
        used = set(views)
        used.update(str(a.key) for a in (*links, *extras) if a.key is not None)
        keyed = []
        for edge in links:
            if edge.key is None:
                base = f"edge:{edge.endpoints!r}"
                key = base
                index = 1
                while key in used:
                    index += 1
                    key = f"{base}:{index}"
                used.add(key)
                edge = replace(edge, key=key)
            keyed.append(edge)
        object.__setattr__(self, "nodes", MappingProxyType(views))
        object.__setattr__(self, "edges", tuple(keyed))
        object.__setattr__(self, "layout", layout)
        object.__setattr__(self, "annotations", extras)

    def body(self, context: Context) -> View:
        return _Diagram(
            _Nodes(self.nodes, self.edges, self.layout), *self.edges, *self.annotations
        )

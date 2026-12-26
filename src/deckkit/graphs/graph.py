"""Compose keyed views with ordinary connector and label annotations."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field, replace
from types import MappingProxyType

from .._routing import Route
from ..annotations import (
    Anchor,
    Annotation,
    AnnotationLayer,
    Connector,
    PathAnchor,
)
from ..context import Context
from ..views import CompositeView, View
from ..views.view import _as_view
from ._integration import graph_view
from ._routing import Automatic
from .layout import GraphLayout, Port, _Key, _keyed


@dataclass(frozen=True)
class Edge(Connector):
    """A directed connection between graph nodes, painted behind them by default."""

    start: str | int | Anchor
    end: str | int | Anchor
    layer: AnnotationLayer = "background"
    route: Route = field(default_factory=Automatic)
    constrain: bool = True

    def __post_init__(self) -> None:
        super().__post_init__()
        if not isinstance(self.constrain, bool):
            raise TypeError("Edge constrain must be a bool")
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
class Graph(CompositeView):
    """A graph has its own key scope. Only constraining edges participate in node layout."""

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
        if not callable(getattr(layout, "layout", None)):
            raise TypeError("Expected a graph layout with a layout method")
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
                members = tuple(
                    p.member if isinstance(p, Port) else None
                    for p in (edge.start, edge.end)
                )
                if any(members):
                    base += f":{members!r}"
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
        return graph_view(self)

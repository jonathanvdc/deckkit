"""Compose keyed views with ordinary connector and label annotations."""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field, replace
from types import MappingProxyType

from .._keys import K as _Key
from .._routing import Route
from ..annotations import (
    Anchor,
    AnchorReference,
    Annotation,
    AnnotationLayer,
    Connector,
    PathAnchor,
)
from ..context import Context
from ..identity import ViewIdentity
from ..layout.policies.annotations import ResolvedAnchor, ResolvedPathAnchor
from ..units import Length, pt, require_length
from ..views import CompositeView, View
from ..views.view import _as_view
from ._integration import graph_view
from ._keys import _keyed
from ._routing import Automatic
from .group import NodeGroup
from .layout import GraphLayout
from .port import Port, as_port


@dataclass(frozen=True)
class Edge(Connector):
    """A directed connection between graph nodes, painted behind them by default."""

    start: str | int | Anchor | Port
    end: str | int | Anchor | Port
    layer: AnnotationLayer = "background"
    route: Route = field(default_factory=Automatic)
    constrain: bool = True
    label_clearance: Length | None = None

    def __post_init__(self) -> None:
        super().__post_init__()
        if self.label_clearance is not None:
            require_length(self.label_clearance)
            if self.label_clearance < pt(0):
                raise ValueError("Edge label clearance must be nonnegative")
        if not isinstance(self.constrain, bool):
            raise TypeError("Edge constrain must be a bool")
        if not all(
            isinstance(e, (str, int, Anchor, Port)) for e in (self.start, self.end)
        ):
            raise TypeError(
                "Graph edges join nodes. Use a Connector annotation for a PathAnchor"
            )

    def _resolve_endpoint(
        self,
        endpoint: AnchorReference | PathAnchor | str | int,
        lookup: Callable[[str], ViewIdentity],
    ) -> ResolvedAnchor | ResolvedPathAnchor:
        if isinstance(endpoint, Port):
            return endpoint.resolve_edge(lookup)
        return super()._resolve_endpoint(endpoint, lookup)

    @property
    def endpoints(self) -> tuple[str, str]:
        def key(endpoint: str | int | Anchor | Port) -> str:
            if isinstance(endpoint, Port):
                return endpoint.node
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
        for item in (*links, *extras):
            if item.key is not None:
                name = str(item.key)
                if name in used:
                    raise ValueError(f"Duplicate graph key {name!r}")
                used.add(name)
        keyed = []
        for edge in links:
            if edge.key is None:
                base = f"edge:{edge.endpoints!r}"
                members = tuple(
                    p.member if p else None
                    for p in (as_port(edge.start), as_port(edge.end))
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

    def _reserving(
        self,
        *,
        nodes: frozenset[str],
        members: frozenset[tuple[str, str]],
        edges: frozenset[str],
    ) -> Graph:
        """Keep the reference layout, keys, modifiers and hidden slots in order."""
        if not (nodes or members or edges):
            return self
        by_node: dict[str, set[str]] = {}
        for key, member in members:
            by_node.setdefault(key, set()).add(member)
        projected = dict(self.nodes)
        for key, hidden in by_node.items():
            node = projected[key]
            assert isinstance(node, NodeGroup)
            projected[key] = node._reserving(frozenset(hidden))
        for key in nodes:
            projected[key] = projected[key].hidden()
        result = self._copy()
        object.__setattr__(result, "nodes", MappingProxyType(projected))
        if edges:
            object.__setattr__(
                result,
                "edges",
                tuple(
                    replace(edge, visible=False) if str(edge.key) in edges else edge
                    for edge in self.edges
                ),
            )
        return result

    def body(self, context: Context) -> View:
        return graph_view(self)

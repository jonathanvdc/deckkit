"""Read authored graph relationships and resolved contacts from one layout."""

from __future__ import annotations

from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass
from functools import cached_property
from types import MappingProxyType

from typing_extensions import Unpack

from ..geometry import PathGeometry, Point
from ..graphs import Boundary, Graph, GraphChanges, GraphElements, Port
from ..graphs._decisions import GraphDecisions, PortBinding
from ..graphs.evolution import _Topology
from ..layout import AnchorGeometry
from ..units import POINT_TOLERANCE, matches
from ._filters import _LayoutFilters, _NodeFilters
from .queries import LayoutQuery, LayoutSelector, Selection, root_selector, selector_for
from .snapshot import LayoutNode


@dataclass(frozen=True)
class GraphEndpoint:
    """A port and its geometry in slide coordinates before trimming the edge."""

    port: Port
    anchor: AnchorGeometry | None
    assigned: Point | None
    point: Point | None

    @property
    def on_boundary(self) -> bool:
        """Whether the untrimmed contact lies on the actual oriented outline."""
        if self.point is None or self.anchor is None:
            return False
        region = self.anchor.region
        return region.contains(
            self.point, inset=-POINT_TOLERANCE
        ) and not region.contains(self.point, inset=POINT_TOLERANCE)

    @property
    def attached(self) -> bool:
        """Whether the route meets the requested boundary or assigned point."""
        if isinstance(self.port.attachment, Boundary):
            return self.on_boundary
        return (
            self.anchor is not None
            and self.point is not None
            and self.assigned is not None
            and matches(self.assigned.x, self.point.x)
            and matches(self.assigned.y, self.point.y)
        )


@dataclass(frozen=True)
class GraphEdge:
    key: str
    placement: LayoutNode
    source: GraphEndpoint
    target: GraphEndpoint

    @property
    def path(self) -> PathGeometry | None:
        """The path after applying the edge gap."""
        return self.placement.path


@dataclass(frozen=True)
class GraphInspection:
    """One graph's local namespace. Descendant graphs have their own bindings."""

    root: LayoutNode
    nodes: Mapping[str, LayoutNode]
    edges: Mapping[str, GraphEdge]

    def node(self, key: str | int) -> LayoutNode:
        return self.nodes[str(key)]

    def edge(self, key: str | int) -> GraphEdge:
        return self.edges[str(key)]

    def find_nodes(
        self, selector: LayoutSelector | None = None, **filters: Unpack[_LayoutFilters]
    ) -> tuple[LayoutNode, ...]:
        """Match direct graph nodes in declaration order."""
        select = selector_for(selector, filters)
        return tuple(node for node in self.nodes.values() if select.matches(node))

    def find_edges(
        self,
        selector: LayoutSelector | None = None,
        *,
        where: Callable[[GraphEdge], bool] | None = None,
        **filters: Unpack[_NodeFilters],
    ) -> tuple[GraphEdge, ...]:
        """Filter local edges by placement properties and a semantic predicate."""
        select = selector_for(selector, filters)
        return tuple(
            edge
            for edge in self.edges.values()
            if select.matches(edge.placement) and (where is None or where(edge))
        )

    @cached_property
    def _visible(self) -> _Topology:
        nodes = {k for k, node in self.nodes.items() if node.visible_bounds is not None}
        members = (
            (key, name)
            for key in nodes
            for name, anchor in self.nodes[key].anchors.items()
            if anchor.visible
        )
        endpoints = {
            key: (edge.source.port, edge.target.port)
            for key, edge in self.edges.items()
            if edge.placement.visible
        }
        return _Topology(nodes, members, endpoints)

    @property
    def visible_elements(self) -> GraphElements:
        """Visible nodes, exported member anchors and edges, by local key."""
        return self._visible.elements

    def changes_from(self, before: GraphInspection) -> GraphChanges:
        """Compare visible topology independently of styles and layout positions."""
        return self._visible.changes_from(before._visible)


def _inspect(
    root: LayoutNode, diagram: LayoutNode, bindings: GraphDecisions
) -> GraphInspection:
    # The content placement carries the node plane's transform after the
    # annotation layer has normalized and possibly rotated the graph.
    by_id = {item.identity: item for item in diagram.children}
    assert bindings.content is not None
    content = by_id[bindings.content]
    by_id.update((item.identity, item) for item in content.children)
    nodes = {k: by_id[identity] for k, identity in bindings.nodes}

    def endpoint(item: LayoutNode, end: str, binding: PortBinding) -> GraphEndpoint:
        port = binding.port
        contact = item.anchor(end)
        return GraphEndpoint(
            port,
            nodes[port.node].anchor(port.member),
            content.transform.point(binding.assigned) if binding.assigned else None,
            contact.bounds.center if contact else None,
        )

    edges = {}
    for edge in bindings.edges:
        item = by_id[edge.identity]
        edges[edge.key] = GraphEdge(
            edge.key,
            item,
            endpoint(item, "start", edge.source),
            endpoint(item, "end", edge.target),
        )
    return GraphInspection(root, MappingProxyType(nodes), MappingProxyType(edges))


def inspect_graphs(
    layout: LayoutQuery, selector: Selection | None
) -> Iterator[GraphInspection]:
    query = root_selector(selector) if selector is not None else None
    for root in layout.find_all(view_type=Graph):
        if query is None or query.matches(root):
            for child in root.children:
                if isinstance(child.decisions, GraphDecisions):
                    yield _inspect(root, child, child.decisions)

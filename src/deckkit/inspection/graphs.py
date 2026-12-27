"""Read authored graph relationships and resolved contacts from one layout."""

from __future__ import annotations

from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from types import MappingProxyType

from ..geometry import PathGeometry, Point
from ..graphs import Graph, Port
from ..graphs._decisions import GraphDecisions, PortBinding
from ..layout import AnchorGeometry
from .queries import LayoutQuery, Selection, root_selector
from .snapshot import LayoutNode


@dataclass(frozen=True)
class GraphEndpoint:
    """A port and its geometry in slide coordinates before trimming the edge."""

    port: Port
    anchor: AnchorGeometry | None
    assigned: Point | None
    point: Point | None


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

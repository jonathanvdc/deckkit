"""Checks against actual graph attachments, independent of drawing styles."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal

from .._routing import Endpoint, endpoint_crossing
from ..geometry import PathGeometry, Point
from ..graphs import Boundary, Port
from ..layout import AnchorGeometry
from ..spatial import proximity
from ..units import POINT_TOLERANCE, Length, exceeds, pt
from .checks import DiagnosticCode, SceneCheck
from .diagnostics import Diagnostic, Severity
from .graphs import GraphEdge, GraphEndpoint, GraphInspection
from .queries import Selection, root_selector
from .spatial import SpatialConflict, _distance

if TYPE_CHECKING:
    from .report import SceneInspection


_End = Literal["source", "target"]
_SOURCE: _End = "source"
_TARGET: _End = "target"


def _address(node: str, member: str | None) -> str:
    suffix = f" member {member!r}" if member is not None else ""
    return f"node {node!r}{suffix}"


@dataclass(frozen=True)
class EdgeConflict(SpatialConflict):
    """An obstacle on a route, including an optional re-entered endpoint."""

    node: str
    member: str | None
    endpoint: _End | None = None


@dataclass(frozen=True)
class AttachmentFailure:
    endpoint: _End
    port: Port
    actual: Point | None
    assigned: Point | None


def _visible_edges(
    scene: SceneInspection, graph: Selection | None, edges: Selection | None
) -> Iterator[tuple[GraphInspection, GraphEdge]]:
    selector = root_selector(edges) if edges is not None else None
    for diagram in scene.layout.graphs(graph):
        for edge in diagram.edges.values():
            if edge.placement.visible and (
                selector is None or selector.matches(edge.placement)
            ):
                yield diagram, edge


def valid_attachments(
    graph: Selection | None = None,
    *,
    edges: Selection | None = None,
    require_boundary: bool = False,
) -> SceneCheck:
    """Verify port assignments and optionally require contact with the outline."""
    if not isinstance(require_boundary, bool):
        raise TypeError("require_boundary must be a bool")

    def check(scene: SceneInspection) -> Iterator[Diagnostic]:
        for _, edge in _visible_edges(scene, graph, edges):
            for end, contact in ((_SOURCE, edge.source), (_TARGET, edge.target)):
                attached = contact.attached
                if attached and (not require_boundary or contact.on_boundary):
                    continue
                port = contact.port
                target = _address(port.node, port.member)
                expected = "outline of" if attached else "requested port on"
                details = AttachmentFailure(end, port, contact.point, contact.assigned)
                yield Diagnostic(
                    DiagnosticCode.INVALID_ATTACHMENT,
                    Severity.WARNING,
                    scene.at(edge.placement),
                    f"Edge {end} misses the {expected} {target}",
                    details,
                    group_key=details,
                )

    return SceneCheck(check)


def _obstacles(
    diagram: GraphInspection, edge: GraphEdge
) -> Iterator[tuple[str, str | None, AnchorGeometry]]:
    for key, node in diagram.nodes.items():
        if node.hidden:
            continue
        endpoints = [
            p.port.member for p in (edge.source, edge.target) if p.port.node == key
        ]
        if not endpoints:
            region = node.anchor()
            if region and region.visible:
                yield key, None, region
        elif any(name is not None for name in endpoints):
            # A member port intentionally crosses the parent enclosure.
            for name, member in node.anchors.items():
                if name not in endpoints and member.obstacle and member.visible:
                    yield key, name, member


def _endpoint(contact: GraphEndpoint) -> Endpoint | None:
    if contact.point is None or contact.anchor is None:
        return None
    port = contact.port
    return Endpoint(
        contact.point,
        contact.anchor.region,
        None if isinstance(port.attachment, Boundary) else port.position,
    )


def minimum_edge_clearance(
    minimum: Length = pt(0),
    *,
    graph: Selection | None = None,
    edges: Selection | None = None,
) -> SceneCheck:
    """Check visible routes against nodes, including siblings of member ports.

    Own endpoints are exempt from clearance but a route must not re-enter them.
    """
    _distance(minimum)

    def check(scene: SceneInspection) -> Iterator[Diagnostic]:
        for diagram, edge in _visible_edges(scene, graph, edges):
            path = edge.path
            if path is None:
                continue
            nearby = path.bounds.expanded(minimum + POINT_TOLERANCE)
            for key, member, anchor in _obstacles(diagram, edge):
                if nearby.intersection(anchor.bounds) is None:
                    continue
                hit = proximity(path, anchor.region)
                if not hit.overlaps and not exceeds(minimum, hit.distance):
                    continue
                target = _address(key, member)
                message = (
                    f"Crosses {target}"
                    if hit.overlaps
                    else f"Only {hit.distance.points:g} pt from {target}, requires {minimum.points:g} pt"
                )
                details = EdgeConflict(
                    diagram.node(key).identity, hit, minimum, key, member
                )
                yield Diagnostic(
                    DiagnosticCode.EDGE_CLEARANCE,
                    Severity.WARNING,
                    scene.at(edge.placement),
                    message,
                    details,
                    group_key=details,
                )
            start, end = _endpoint(edge.source), _endpoint(edge.target)
            if start is None or end is None:
                continue
            for role, port, other, points, endpoint in (
                (_SOURCE, start, end, path.points, edge.source),
                (_TARGET, end, start, path.points[::-1], edge.target),
            ):
                segment = endpoint_crossing(port, other, points)
                if segment is not None:
                    hit = proximity(PathGeometry(segment), port.region)
                    key, member = endpoint.port.node, endpoint.port.member
                    owner = diagram.node(key)
                    details = EdgeConflict(
                        owner.identity, hit, pt(0), key, member, role
                    )
                    yield Diagnostic(
                        DiagnosticCode.EDGE_CLEARANCE,
                        Severity.WARNING,
                        scene.at(edge.placement),
                        f"Route crosses its {role} on {_address(key, member)}",
                        details,
                        group_key=(endpoint.port, details),
                    )

    return SceneCheck(check)

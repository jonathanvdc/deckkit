"""Checks against actual graph attachments, independent of drawing styles."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
from typing import TYPE_CHECKING

from .._routing import Endpoint, endpoint_crossing
from ..geometry import PathGeometry, Point
from ..graphs import Boundary, Port
from ..layout import AnchorGeometry
from ..spatial import proximity
from ..units import POINT_TOLERANCE, Length, exceeds, matches, pt
from .checks import DiagnosticCode, SceneCheck
from .diagnostics import Diagnostic, Severity
from .graphs import GraphEdge, GraphEndpoint, GraphInspection
from .queries import Selection
from .snapshot import LayoutNode
from .spatial import SpatialConflict, _distance

if TYPE_CHECKING:
    from .report import SceneInspection


@dataclass(frozen=True)
class AttachmentFailure:
    port: Port
    actual: Point | None
    assigned: Point | None


def _attached(endpoint: GraphEndpoint) -> bool:
    point, anchor = endpoint.point, endpoint.anchor
    if point is None or anchor is None:
        return False
    if isinstance(endpoint.port.attachment, Boundary):
        region = anchor.region
        return region.contains(point, inset=-POINT_TOLERANCE) and not region.contains(
            point, inset=POINT_TOLERANCE
        )
    expected = endpoint.assigned
    return (
        expected is not None
        and matches(expected.x, point.x)
        and matches(expected.y, point.y)
    )


def valid_attachments(graph: Selection | None = None) -> SceneCheck:
    """Check visible contacts at the assigned slot or on the requested boundary."""

    def check(scene: SceneInspection) -> Iterator[Diagnostic]:
        for diagram in scene.layout.graphs(graph):
            for edge in diagram.edges.values():
                if edge.placement.hidden:
                    continue
                for end, contact in (("source", edge.source), ("target", edge.target)):
                    if _attached(contact):
                        continue
                    port = contact.port
                    target = f"node {port.node!r}"
                    if port.member is not None:
                        target += f" member {port.member!r}"
                    details = AttachmentFailure(port, contact.point, contact.assigned)
                    yield Diagnostic(
                        DiagnosticCode.INVALID_ATTACHMENT,
                        Severity.WARNING,
                        scene.at(edge.placement),
                        f"Edge {end} misses the requested port on {target}",
                        details,
                        group_key=(end, details),
                    )

    return SceneCheck(check)


def _obstacles(
    diagram: GraphInspection, edge: GraphEdge
) -> Iterator[tuple[LayoutNode, str | None, AnchorGeometry]]:
    for key, node in diagram.nodes.items():
        if node.hidden:
            continue
        endpoints = [
            p.port.member for p in (edge.source, edge.target) if p.port.node == key
        ]
        if not endpoints:
            region = node.anchor()
            if region and region.visible:
                yield node, None, region
        elif any(name is not None for name in endpoints):
            # A member port intentionally crosses the parent enclosure.
            for name, member in node.anchors.items():
                if name not in endpoints and member.obstacle and member.visible:
                    yield node, name, member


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
    minimum: Length = pt(0), *, graph: Selection | None = None
) -> SceneCheck:
    """Check visible routes against nodes, including siblings of member ports.

    Own endpoints are exempt from clearance but a route must not re-enter them.
    """
    _distance(minimum)

    def check(scene: SceneInspection) -> Iterator[Diagnostic]:
        for diagram in scene.layout.graphs(graph):
            for edge in diagram.edges.values():
                path = edge.path
                if edge.placement.hidden or path is None:
                    continue
                nearby = path.bounds.expanded(minimum + POINT_TOLERANCE)
                for node, member, anchor in _obstacles(diagram, edge):
                    if nearby.intersection(anchor.bounds) is None:
                        continue
                    hit = proximity(path, anchor.region)
                    if not hit.overlaps and not exceeds(minimum, hit.distance):
                        continue
                    target = f"node {node.key!r}"
                    if member is not None:
                        target += f" member {member!r}"
                    message = (
                        f"Crosses {target}"
                        if hit.overlaps
                        else f"Only {hit.distance.points:g} pt from {target}, requires {minimum.points:g} pt"
                    )
                    details = SpatialConflict(node.identity, hit, minimum)
                    yield Diagnostic(
                        DiagnosticCode.EDGE_CLEARANCE,
                        Severity.WARNING,
                        scene.at(edge.placement),
                        message,
                        details,
                        group_key=(member, details),
                    )
                start, end = _endpoint(edge.source), _endpoint(edge.target)
                if start is None or end is None:
                    continue
                for port, other, points, endpoint in (
                    (start, end, path.points, edge.source),
                    (end, start, path.points[::-1], edge.target),
                ):
                    segment = endpoint_crossing(port, other, points)
                    if segment is not None:
                        hit = proximity(PathGeometry(segment), port.region)
                        owner = diagram.node(endpoint.port.node)
                        details = SpatialConflict(owner.identity, hit, pt(0))
                        yield Diagnostic(
                            DiagnosticCode.EDGE_CLEARANCE,
                            Severity.WARNING,
                            scene.at(edge.placement),
                            f"Route crosses its own port on node {owner.key!r}",
                            details,
                            group_key=(endpoint.port, details),
                        )

    return SceneCheck(check)

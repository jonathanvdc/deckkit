"""Translate a set of placed nodes and edge occurrences into routing requests."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace

from ..geometry import Bounds, Point
from ..layout import AnchorGeometry, AnchorTarget, Placement
from ..layout.policies.annotations import (
    ResolvedAnchor,
    ResolvedConnector,
    ResolvedPathAnchor,
)
from ..units import POINT_TOLERANCE
from ._routing import Automatic, GraphRouter, Topology
from .layout import LayoutEdge, NodeGeometry


@dataclass(frozen=True)
class _Attachment:
    """Bundle at layout precision, leaving actual port geometry unrounded."""

    target: AnchorTarget
    x: int
    y: int
    direction: tuple[float, float] | None


def _topology(link: LayoutEdge) -> Topology:
    if link.source != link.target:
        return "link"
    source = link.source_port.member if link.source_port else None
    target = link.target_port.member if link.target_port else None
    if source == target:
        return "loop"
    if source is None:
        return "from_enclosure"
    if target is None:
        return "to_enclosure"
    return "link"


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


def route_connections(
    placements: Mapping[str, Placement],
    links: Sequence[LayoutEdge],
    connections: Mapping[str, ResolvedConnector],
    guides: Mapping[str, tuple[Point, ...]],
    bounds: Mapping[AnchorTarget, AnchorGeometry],
) -> dict[str, ResolvedConnector]:
    boxes = {}
    members = {}
    for key, p in placements.items():
        geometry = NodeGeometry.from_result(p.result)
        boxes[key] = p.transform.bounds(geometry.enclosure)
        members[key] = {
            name: p.transform.bounds(m.bounds)
            for name, m in geometry.members.items()
            if m.obstacle and m.bounds is not None
        }

    # Bundle equivalent attachments after resolution. Hidden edges with
    # measured endpoints still reserve their lane across builds.
    def attachment(
        anchor: ResolvedAnchor | ResolvedPathAnchor,
    ) -> _Attachment:
        port = anchor.endpoint(bounds[anchor.target])
        return _Attachment(
            anchor.target,
            round((port.point.x - port.bounds.x) / POINT_TOLERANCE),
            round((port.point.y - port.bounds.y) / POINT_TOLERANCE),
            port.departure,
        )

    bundles: dict[
        tuple[_Attachment, _Attachment],
        list[tuple[LayoutEdge, ResolvedConnector, Automatic]],
    ] = {}
    for link in links:
        edge = connections.get(link.key)
        if not link.automatic or edge is None:
            continue
        assert isinstance(edge.route, Automatic)
        pair = attachment(edge.start), attachment(edge.end)
        bundles.setdefault(pair, []).append((link, edge, edge.route))
    result = dict(connections)
    for bundle in bundles.values():
        # Use one envelope when planning tracks. The annotation layer
        # still trims each attached path by its own requested gap.
        gap = max(edge.gap for _, edge, _ in bundle)
        clearance = max(policy.clearance for _, _, policy in bundle)
        for index, (link, edge, policy) in enumerate(bundle):
            route = GraphRouter(
                _obstacles(boxes, members, link),
                topology=_topology(link),
                key=link.key,
                avoid_labels=policy.avoid_labels,
                gap=gap,
                clearance=clearance,
                index=index,
                count=len(bundle),
            )
            result[link.key] = replace(
                edge, route=route, waypoints=guides.get(link.key, ())
            )
    return result

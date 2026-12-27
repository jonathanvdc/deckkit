"""Translate a set of placed nodes and edge occurrences into routing requests."""

from __future__ import annotations

from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import replace

from ..geometry import Bounds, Point
from ..layout import AnchorGeometry, Placement
from ..layout.policies.annotations import (
    AnchorTarget,
    ResolvedAnchor,
    ResolvedConnector,
    ResolvedPathAnchor,
)
from ._routing import Automatic, GraphRouter, Topology
from .layout import LayoutEdge, NodeGeometry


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
    ) -> tuple[AnchorTarget, Point, tuple[float, float] | None]:
        port = anchor.endpoint(bounds[anchor.target])
        return anchor.target, port.point, port.departure

    lanes = {
        link.key: (attachment(edge.start), attachment(edge.end))
        for link in links
        if link.automatic and (edge := connections.get(link.key)) is not None
    }
    counts = Counter(lanes.values())
    seen = dict.fromkeys(lanes.values(), 0)
    result = dict(connections)
    for link in links:
        if link.key not in lanes:
            continue
        edge = connections[link.key]
        assert isinstance(edge.route, Automatic)
        pair = lanes[link.key]
        route = GraphRouter(
            _obstacles(boxes, members, link),
            edge.route,
            topology=_topology(link),
            key=link.key,
            index=seen[pair],
            count=counts[pair],
        )
        seen[pair] += 1
        result[link.key] = replace(
            edge, route=route, waypoints=guides.get(link.key, ())
        )
    return result

"""Assign side positions to edge occurrences after graph placement."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace

from ..geometry import Point
from ..layouts.annotations import (
    AnchorGeometry,
    AnchorTarget,
    ResolvedAnchor,
    ResolvedAnnotation,
    ResolvedConnector,
    _endpoint,
)
from ..units import Length
from .layout import LayoutEdge


@dataclass
class _Side:
    start: Length
    size: Length
    horizontal: bool
    fixed: set[Length] = field(default_factory=set)
    pending: list[tuple[Length, int, bool]] = field(default_factory=list)

    def positions(self) -> list[Length]:
        """Split the side at fixed ports and fill the widest remaining intervals."""
        end = self.start + self.size
        cuts = [self.start, *sorted(x for x in self.fixed if self.start < x < end), end]
        widths = [b - a for a, b in zip(cuts, cuts[1:])]
        counts = [0] * len(widths)
        for target, _, _ in self.pending:
            # Break equal capacity ties toward the opposite end of this link.
            index = max(
                range(len(widths)),
                key=lambda i: (
                    widths[i] / (counts[i] + 1),
                    -abs((cuts[i] + widths[i] / 2 - target).points),
                ),
            )
            counts[index] += 1
        return [
            cuts[i] + widths[i] * ((j + 0.5) / count)
            for i, count in enumerate(counts)
            for j in range(count)
        ]


def distribute_ports(
    links: Sequence[LayoutEdge],
    annotations: list[ResolvedAnnotation],
    bounds: Mapping[AnchorTarget, AnchorGeometry],
    guides: Mapping[str, tuple[Point, ...]],
) -> None:
    """Order incident links by their first guide or opposite attachment."""
    if not any(link.distributed for link in links):
        return
    sides: dict[tuple[AnchorTarget, str], _Side] = {}
    for i, link in enumerate(links):
        edge = annotations[i]
        if not isinstance(edge, ResolvedConnector):
            continue
        for source, port, anchor, other in (
            (True, link.source_port, edge.start, edge.end),
            (False, link.target_port, edge.end, edge.start),
        ):
            if not port or not port.side:
                continue
            horizontal = port.side in ("top", "bottom")
            box = bounds[anchor.target].bounds
            side = sides.setdefault(
                (anchor.target, port.side),
                _Side(box.x, box.width, True)
                if horizontal
                else _Side(box.y, box.height, False),
            )
            if not port.distribute:
                point = _endpoint(anchor, bounds).point
                side.fixed.add(point.x if horizontal else point.y)
                continue
            path = guides.get(link.key) or edge.waypoints
            toward = path[0 if source else -1] if path else other
            # A waypoint can depend on an annotation placed later.
            if not isinstance(toward, Point) and toward.target not in bounds:
                toward = other
            point = (
                toward if isinstance(toward, Point) else _endpoint(toward, bounds).point
            )
            side.pending.append((point.x if horizontal else point.y, i, source))

    for side in sides.values():
        side.pending.sort(key=lambda item: item[0])
        for (_, i, source), pos in zip(side.pending, side.positions()):
            edge = annotations[i]
            assert isinstance(edge, ResolvedConnector)
            anchor = edge.start if source else edge.end
            assert isinstance(anchor, ResolvedAnchor)
            shift = pos - (side.start + side.size / 2)
            moved = (
                replace(anchor, offset_x=shift)
                if side.horizontal
                else replace(anchor, offset_y=shift)
            )
            annotations[i] = (
                replace(edge, start=moved) if source else replace(edge, end=moved)
            )

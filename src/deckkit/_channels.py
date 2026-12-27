"""Joint right-angle routes in an open strip or along a perimeter."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from ._routing import Endpoint, GroupedRoute, RoutingContext
from .geometry import Bounds, PathGeometry, Point
from .spatial import interior_interval
from .units import POINT_TOLERANCE, Length, exceeds, matches, pt, require_length

_Axis = Literal["horizontal", "vertical"]


def _span(box: Bounds, axis: _Axis) -> tuple[Length, Length]:
    if axis == "horizontal":
        return box.y, box.y + box.height
    return box.x, box.x + box.width


def _extent(port: Endpoint, axis: _Axis) -> tuple[Length, Length]:
    # Offsets may move the actual connection outside the measured box.
    low, high = _span(port.bounds, axis)
    p = port.point.y if axis == "horizontal" else port.point.x
    return min(low, p), max(high, p)


def _crosses(port: Endpoint, other: Endpoint, points: tuple[Point, ...]) -> bool:
    if port.position is not None and port.region.contains(
        port.point, inset=POINT_TOLERANCE
    ):
        # An explicit interior anchor must exit its own box once.
        points = points[1:]
    if (
        points
        and port.region.contains(points[-1], inset=POINT_TOLERANCE)
        and port.region.encloses(other.region)
    ):
        # A member's leg also crosses its own enclosure once.
        points = points[:-1]
    return any(
        interior_interval(port.region, a, b) is not None
        for a, b in zip(points, points[1:])
    )


def _paths(
    group: str,
    requests: tuple[RoutingContext, ...],
    axis: _Axis,
    first: Length,
    step: Length,
    *,
    exterior: bool = False,
) -> tuple[PathGeometry, ...]:
    paths = []
    for i, r in enumerate(requests):
        position = first + step * i
        a, b = r.start.point, r.end.point
        if axis == "horizontal":
            p, q = Point(a.x, position), Point(b.x, position)
        else:
            p, q = Point(position, a.y), Point(position, b.y)
        if matches(p.x, q.x) and matches(p.y, q.y):
            if exterior:
                coordinate = "x" if axis == "horizontal" else "y"
                raise ValueError(
                    f"Channel {group!r} needs distinct entry and exit {coordinate} coordinates "
                    f"on connector {i + 1}. Offset the ports."
                )
            path = r.via()
        else:
            path = r.via(p, q)
        if _crosses(r.start, r.end, path.points) or _crosses(
            r.end, r.start, path.points[::-1]
        ):
            raise ValueError(
                f"Channel {group!r} would cross an endpoint on connector {i + 1}. "
                "Choose a different side or move the ports."
            )
        paths.append(path)
    return tuple(paths)


def _check_spacing(spacing: Length) -> None:
    require_length(spacing)
    if spacing < pt(0):
        raise ValueError("Channel spacing must be nonnegative")


@dataclass(frozen=True)
class Channel(GroupedRoute):
    """Route across the common gap between all participating endpoint pairs.

    The axis names the shared leg. Positive spacing separates the legs in
    declaration order from top to bottom or left to right.
    """

    axis: _Axis
    spacing: Length = pt(0)

    def __post_init__(self) -> None:
        super().__post_init__()
        if self.axis not in ("horizontal", "vertical"):
            raise ValueError("Channel axis must be horizontal or vertical")
        _check_spacing(self.spacing)

    def route_group(
        self, requests: tuple[RoutingContext, ...]
    ) -> tuple[PathGeometry, ...]:
        if not requests:
            return ()
        spans = []
        for r in requests:
            a, b = sorted((_extent(r.start, self.axis), _extent(r.end, self.axis)))
            spans.append((a[1] + r.gap, b[0] - r.gap))
        low = max(s[0] for s in spans)
        high = min(s[1] for s in spans)
        width = self.spacing * (len(requests) - 1)
        if not exceeds(high - low, width):
            raise ValueError(
                f"No common {self.axis} gap for channel {self.group!r}. "
                "Increase endpoint separation or choose an OuterChannel."
            )
        return _paths(
            self.group, requests, self.axis, (low + high - width) / 2, self.spacing
        )


@dataclass(frozen=True)
class OuterChannel(GroupedRoute):
    """Return along a fixed side of the container or the connected endpoints."""

    side: Literal["left", "right", "top", "bottom"]
    clearance: Length = pt(12)
    spacing: Length = pt(0)
    around: Literal["container", "endpoints"] = "container"

    def __post_init__(self) -> None:
        super().__post_init__()
        if self.side not in ("left", "right", "top", "bottom"):
            raise ValueError("Unknown outer channel side")
        if self.around not in ("container", "endpoints"):
            raise ValueError("Outer channel must go around container or endpoints")
        require_length(self.clearance)
        if self.clearance <= pt(0):
            raise ValueError("Outer channel clearance must be positive")
        _check_spacing(self.spacing)

    def route_group(
        self, requests: tuple[RoutingContext, ...]
    ) -> tuple[PathGeometry, ...]:
        if not requests:
            return ()
        axis: _Axis = "horizontal" if self.side in ("top", "bottom") else "vertical"
        before = self.side in ("left", "top")
        sign = -1 if before else 1
        sides: list[Length] = []
        for r in requests:
            bounds = [_extent(port, axis) for port in (r.start, r.end)]
            if self.around == "container":
                bounds.append(_span(r.container, axis))
            sides.extend((lo - r.gap if before else hi + r.gap) for lo, hi in bounds)
        near = min(sides) if before else max(sides)
        return _paths(
            self.group,
            requests,
            axis,
            near + self.clearance * sign,
            self.spacing * sign,
            exterior=True,
        )


@dataclass(frozen=True)
class Bracket:
    """Compare two positions using a straight span and equal-length tips.

    Automatic endpoints use the outside of both measured boxes. Explicit
    anchors use their actual points. Connector.gap moves the whole bracket
    outward without changing the length of either tip.
    """

    side: Literal["top", "bottom", "left", "right"] = "top"
    depth: Length = pt(8)

    def __post_init__(self) -> None:
        if self.side not in ("top", "bottom", "left", "right"):
            raise ValueError("Unknown bracket side")
        require_length(self.depth)
        if self.depth <= pt(0):
            raise ValueError("Bracket depth must be positive")

    def route(self, context: RoutingContext) -> PathGeometry:
        horizontal = self.side in ("top", "bottom")
        axis: _Axis = "horizontal" if horizontal else "vertical"
        before = self.side in ("top", "left")

        def edge(port: Endpoint) -> Length:
            if port.position is not None:
                return port.point.y if horizontal else port.point.x
            low, high = _span(port.bounds, axis)
            return low if before else high

        start, end = context.start, context.end
        a, b = (
            (start.point.x, end.point.x) if horizontal else (start.point.y, end.point.y)
        )
        if matches(a, b):
            coordinate = "x" if horizontal else "y"
            raise ValueError(
                f"A {self.side} bracket needs distinct {coordinate} coordinates"
            )
        near = (min if before else max)(edge(start), edge(end))
        # ResolvedConnector trims the gap at both ends after routing.
        far = near + (self.depth + context.gap) * (-1 if before else 1)

        def point(along: Length, across: Length) -> Point:
            return Point(along, across) if horizontal else Point(across, along)

        return PathGeometry(
            (point(a, near), point(a, far), point(b, far), point(b, near))
        )

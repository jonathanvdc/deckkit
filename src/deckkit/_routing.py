"""Connector geometry in the coordinate system of the annotated content."""

from __future__ import annotations

from dataclasses import dataclass
from itertools import groupby
from math import hypot
from typing import Literal, Union

from .drawables import Bounds
from .geometry import Point, RelativePoint
from .units import Length, pt, require_length


@dataclass(frozen=True, init=False)
class Polyline:
    """Travel through fixed waypoints measured from the content's top left."""

    waypoints: tuple[Point, ...]

    def __init__(self, *waypoints: Point) -> None:
        if not waypoints:
            raise ValueError("Polyline requires at least one waypoint")
        if not all(isinstance(point, Point) for point in waypoints):
            raise TypeError("Polyline waypoints must be Points")
        object.__setattr__(self, "waypoints", waypoints)


@dataclass(frozen=True)
class Orthogonal:
    """Route at right angles, leaving clearance around the outside of turns."""

    clearance: Length = pt(12)

    def __post_init__(self) -> None:
        require_length(self.clearance)
        if self.clearance <= pt(0):
            raise ValueError("Orthogonal clearance must be positive")


Route = Union[Literal["straight", "orthogonal"], Polyline, Orthogonal]


@dataclass(frozen=True)
class Endpoint:
    point: Point
    bounds: Bounds
    # None selects automatic boundary attachment. Explicit centers stay fixed.
    position: RelativePoint | None


def _inset(endpoint: Endpoint, toward: Point, gap: Length) -> float:
    """Fraction of a segment to remove from this end."""
    dx, dy = toward.x - endpoint.point.x, toward.y - endpoint.point.y
    distance = hypot(dx.points, dy.points)
    if not distance:
        return 0
    inset = gap.points / distance
    if endpoint.position is None:
        # The first side the ray from the center hits limits its travel.
        bounds = endpoint.bounds
        inset += min(
            bounds.width.points / (2 * abs(dx.points)) if dx.points else float("inf"),
            bounds.height.points / (2 * abs(dy.points)) if dy.points else float("inf"),
        )
    return inset


def _toward(start: Point, end: Point, fraction: float) -> Point:
    return Point(
        start.x + (end.x - start.x) * fraction,
        start.y + (end.y - start.y) * fraction,
    )


def route_points(
    start: Endpoint, end: Endpoint, route: Route, gap: Length
) -> tuple[Point, ...]:
    if route == "orthogonal":
        route = Orthogonal()
    if isinstance(route, Orthogonal):
        start, end, via = _orthogonal(start, end, route.clearance + gap)
    else:
        via = route.waypoints if isinstance(route, Polyline) else ()
    a, b = start.point, end.point
    first, last = (via[0], via[-1]) if via else (b, a)
    left = _inset(start, first, gap)
    right = _inset(end, last, gap)
    if not via and left + right >= 1:
        # Overlapping bounds or an oversized gap must never reverse an arrow.
        meeting = _toward(a, b, left / (left + right))
        return meeting, meeting
    points = (_toward(a, first, min(left, 1)), *via, _toward(b, last, min(right, 1)))
    # A gap can consume a whole leg. Keep arrowheads on nonempty segments.
    unique = tuple(p for p, _ in groupby(points))
    return unique if len(unique) > 1 else unique * 2


def _port(endpoint: Endpoint, fallback: RelativePoint) -> Endpoint:
    """Use the normal of an explicit edge or the preferred axis for an interior point."""
    pos = endpoint.position
    if pos is None:
        box = endpoint.bounds
        return Endpoint(
            Point(box.x + box.width * fallback.x, box.y + box.height * fallback.y),
            box,
            fallback,
        )
    if pos.x in (0, 1) and pos.y not in (0, 1):
        side = RelativePoint(pos.x, 0.5)
    elif pos.y in (0, 1):
        side = RelativePoint(0.5, pos.y)
    else:
        side = fallback
    return Endpoint(endpoint.point, endpoint.bounds, side)


def _orthogonal(
    start: Endpoint, end: Endpoint, clearance: Length
) -> tuple[Endpoint, Endpoint, tuple[Point, ...]]:
    # Prefer the axis with more open space between the boxes.
    if start.point == end.point and start.position is end.position is None:
        return start, end, ()
    dx = (end.point.x - start.point.x).points
    dy = (end.point.y - start.point.y).points
    horizontal = abs(dx) - (start.bounds.width + end.bounds.width).points / 2
    vertical = abs(dy) - (start.bounds.height + end.bounds.height).points / 2
    if horizontal >= vertical:
        first, last = RelativePoint.right, RelativePoint.left
        reverse = dx < 0
    else:
        first, last = RelativePoint.bottom, RelativePoint.top
        reverse = dy < 0
    a = _port(start, last if reverse else first)
    b = _port(end, first if reverse else last)
    if a.point == b.point:
        return a, b, ()
    return a, b, _bends(a, b, clearance)


def _transpose(port: Endpoint) -> Endpoint:
    assert port.position is not None
    box = port.bounds
    return Endpoint(
        Point(port.point.y, port.point.x),
        Bounds(box.y, box.x, box.height, box.width),
        RelativePoint(port.position.y, port.position.x),
    )


def _outside(
    origin: Length, direction: float, near: Length, far: Length, clearance: Length
) -> Length:
    """Turn before entering a box ahead, or after the requested clearance."""
    space = near - origin if direction > 0 else origin - far
    step = min(clearance, space / 2) if space > pt(0) else clearance
    return origin + step * direction


def _bends(a: Endpoint, b: Endpoint, clearance: Length) -> tuple[Point, ...]:
    assert a.position is not None and b.position is not None
    # Handle vertical departures with the same rules as horizontal ones.
    if a.position.x == 0.5:
        bends = _bends(_transpose(a), _transpose(b), clearance)
        return tuple(Point(p.y, p.x) for p in bends)
    start, end = a.point, b.point
    sx = a.position.x * 2 - 1
    ex = b.position.x * 2 - 1
    ey = b.position.y * 2 - 1

    if ey:
        # Perpendicular ports share a single corner when it is in front of both.
        if (end.x - start.x) * sx > pt(0) and (start.y - end.y) * ey > pt(0):
            return (Point(end.x, start.y),)
        x = _outside(start.x, sx, b.bounds.x, b.bounds.x + b.bounds.width, clearance)
        y = _outside(end.y, ey, a.bounds.y, a.bounds.y + a.bounds.height, clearance)
        return Point(x, start.y), Point(x, y), Point(end.x, y)

    if sx == ex and start.y != end.y:
        # Parallel ports on the same side make a feedback loop.
        x = (max(start.x, end.x) if sx > 0 else min(start.x, end.x)) + clearance * sx
    elif sx != ex and (end.x - start.x) * sx > pt(0):
        if start.y == end.y:
            return ()
        x = (start.x + end.x) / 2
    else:
        # Pass around the nearer outside edge of both boxes.
        low = min(a.bounds.y, b.bounds.y) - clearance
        high = (
            max(a.bounds.y + a.bounds.height, b.bounds.y + b.bounds.height) + clearance
        )
        y = min(
            (low, high),
            key=lambda v: abs((v - start.y).points) + abs((v - end.y).points),
        )
        x1 = _outside(start.x, sx, b.bounds.x, b.bounds.x + b.bounds.width, clearance)
        x2 = _outside(end.x, ex, a.bounds.x, a.bounds.x + a.bounds.width, clearance)
        return Point(x1, start.y), Point(x1, y), Point(x2, y), Point(x2, end.y)
    return Point(x, start.y), Point(x, end.y)

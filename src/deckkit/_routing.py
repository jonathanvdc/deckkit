"""Connector geometry in the coordinate system of the annotated content."""

from __future__ import annotations

from dataclasses import dataclass
from math import hypot
from typing import Literal, Union

from .drawables import Bounds
from .geometry import Point, RelativePoint
from .units import Length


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


Route = Union[Literal["straight"], Polyline]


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
    via = route.waypoints if isinstance(route, Polyline) else ()
    a, b = start.point, end.point
    first, last = (via[0], via[-1]) if via else (b, a)
    left = _inset(start, first, gap)
    right = _inset(end, last, gap)
    if not via and left + right >= 1:
        # Overlapping bounds or an oversized gap must never reverse an arrow.
        meeting = _toward(a, b, left / (left + right))
        return meeting, meeting
    return (_toward(a, first, min(left, 1)), *via, _toward(b, last, min(right, 1)))

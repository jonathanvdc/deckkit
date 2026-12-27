"""Spatial relationships in a common coordinate space.

Rectangles occupy their interiors. Paths occupy their centerlines. Touching
boundaries have zero clearance but do not by themselves count as overlaps.
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
from math import hypot
from typing import NamedTuple, Union

from .geometry import Bounds, OrientedBounds, PathGeometry, Point
from .units import POINT_TOLERANCE, Length, pt

Region = Union[OrientedBounds, PathGeometry]
Shape = Union[Bounds, Region]


@dataclass(frozen=True)
class Proximity:
    """Closest points in argument order and the geometry of any overlap."""

    first: Point
    second: Point
    intersection: tuple[Point, ...] = ()

    @property
    def distance(self) -> Length:
        return pt(
            hypot(
                (self.first.x - self.second.x).points,
                (self.first.y - self.second.y).points,
            )
        )

    @property
    def overlaps(self) -> bool:
        return bool(self.intersection)


def _nearest(p: Point, a: Point, b: Point) -> Point:
    dx, dy = (b.x - a.x).points, (b.y - a.y).points
    squared = dx * dx + dy * dy
    if not squared:
        return a
    t = ((p.x - a.x).points * dx + (p.y - a.y).points * dy) / squared
    return a.interpolate(b, min(1.0, max(t, 0.0)))


def _segments(region: Region) -> Iterator[tuple[Point, Point]]:
    if isinstance(region, PathGeometry):
        yield from zip(region.points, region.points[1:])
    else:
        corners = region.corners
        yield from zip(corners, (*corners[1:], corners[0]))


def _crossing(a: Point, b: Point, c: Point, d: Point) -> tuple[Point, ...]:
    """A shared point or positive-length shared segment."""
    dx, dy = (b.x - a.x).points, (b.y - a.y).points
    ux, uy = (d.x - c.x).points, (d.y - c.y).points
    x, y = (c.x - a.x).points, (c.y - a.y).points
    determinant = dx * uy - ux * dy
    if determinant:
        t, s = (x * uy - y * ux) / determinant, (x * dy - y * dx) / determinant
        return (a.interpolate(b, t),) if 0 <= t <= 1 and 0 <= s <= 1 else ()
    if x * dy != y * dx or not (dx or dy):
        return ()
    start, end = sorted(
        (x / dx, (x + ux) / dx) if abs(dx) > abs(dy) else (y / dy, (y + uy) / dy)
    )
    lo, hi = max(0.0, start), min(1.0, end)
    if lo >= hi:
        return ()
    return (a.interpolate(b, lo), a.interpolate(b, hi))


def _path_overlap(path: PathGeometry, box: OrientedBounds) -> tuple[Point, ...]:
    for a, b in _segments(path):
        interval = box.interval(a, b)
        if interval is None:
            continue
        start, end = interval
        # A segment following an edge only touches the rectangle.
        mid = a.interpolate(b, (start + end) / 2)
        if box.contains(mid, inset=POINT_TOLERANCE):
            return (a.interpolate(b, start), a.interpolate(b, end))
    return ()


def _overlap(first: Region, second: Region) -> tuple[Point, ...]:
    if isinstance(first, OrientedBounds):
        if isinstance(second, OrientedBounds):
            return first.intersection_polygon(second)
        return _path_overlap(second, first)
    if isinstance(second, OrientedBounds):
        return _path_overlap(first, second)
    for a, b in _segments(first):
        for c, d in _segments(second):
            hit = _crossing(a, b, c, d)
            if not hit:
                continue
            if len(hit) > 1 or all(
                hit[0] not in (p.points[0], p.points[-1]) for p in (first, second)
            ):
                return hit
    return ()


def proximity(first: Shape, second: Shape) -> Proximity:
    """Find clearance and one intersection witness for rectangles and polylines."""
    left = OrientedBounds(first) if isinstance(first, Bounds) else first
    right = OrientedBounds(second) if isinstance(second, Bounds) else second
    overlap = _overlap(left, right)
    if overlap:
        return Proximity(overlap[0], overlap[0], overlap)

    def pairs() -> Iterator[Proximity]:
        for a, b in _segments(left):
            for c, d in _segments(right):
                yield Proximity(a, _nearest(a, c, d))
                yield Proximity(b, _nearest(b, c, d))
                yield Proximity(_nearest(c, a, b), c)
                yield Proximity(_nearest(d, a, b), d)

    return min(pairs(), key=lambda pair: pair.distance)


class Interference(NamedTuple):
    """Smaller is better, with actual intersections dominating proximity."""

    area: float
    crossings: int
    vertex_area: float

    @property
    def clear(self) -> bool:
        return not any(self)

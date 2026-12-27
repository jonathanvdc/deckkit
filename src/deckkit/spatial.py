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
    ab, cd = hypot(dx, dy), hypot(ux, uy)
    epsilon = POINT_TOLERANCE.points
    if min(ab, cd) <= epsilon:
        return ()
    # Compare lengths (points), never a raw determinant (square points).
    if abs(determinant) > epsilon * min(ab, cd):
        t, s = (x * uy - y * ux) / determinant, (x * dy - y * dx) / determinant
        if (
            -epsilon / ab <= t <= 1 + epsilon / ab
            and -epsilon / cd <= s <= 1 + epsilon / cd
        ):
            return (a.interpolate(b, min(1, max(0, t))),)
        return ()
    if abs(x * dy - y * dx) > epsilon * ab or abs(x * uy - y * ux) > epsilon * cd:
        return ()
    start = (x * dx + y * dy) / (ab * ab)
    end = start + (ux * dx + uy * dy) / (ab * ab)
    lo, hi = max(0.0, min(start, end)), min(1.0, max(start, end))
    if (hi - lo) * ab <= epsilon:
        return ()
    return (a.interpolate(b, lo), a.interpolate(b, hi))


def interior_interval(
    box: OrientedBounds, a: Point, b: Point
) -> tuple[float, float] | None:
    """Fractions inside a rectangle, excluding runs along its boundary."""
    interval = box.interval(a, b)
    if interval is not None:
        lo, hi = interval
        if box.contains(a.interpolate(b, (lo + hi) / 2), inset=POINT_TOLERANCE):
            return interval
    return None


def _path_overlap(path: PathGeometry, box: OrientedBounds) -> tuple[Point, ...]:
    for a, b in _segments(path):
        interval = interior_interval(box, a, b)
        if interval is not None:
            start, end = interval
            return (a.interpolate(b, start), a.interpolate(b, end))
    return ()


def _contact(first: Region, second: Region) -> Point | None:
    """An empty frame has no interior, but can still touch another region."""
    if not isinstance(first, OrientedBounds) or (
        first.box.width.points and first.box.height.points
    ):
        return None
    a, b = first.corners[0], first.corners[2]
    if isinstance(second, OrientedBounds):
        interval = second.interval(a, b, include_touch=True)
        return a.interpolate(b, interval[0]) if interval else None
    for c, d in _segments(second):
        hit = _crossing(a, b, c, d)
        if hit:
            return hit[0]
    return None


def intersection(first: Region, second: Region) -> tuple[Point, ...]:
    """One overlap witness, without a nearest-point search for disjoint shapes."""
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
                hypot((hit[0].x - end.x).points, (hit[0].y - end.y).points)
                > POINT_TOLERANCE.points
                for p in (first, second)
                for end in (p.points[0], p.points[-1])
            ):
                return hit
    return ()


def proximity(first: Shape, second: Shape) -> Proximity:
    """Find clearance and one intersection witness for rectangles and polylines."""
    left = OrientedBounds(first) if isinstance(first, Bounds) else first
    right = OrientedBounds(second) if isinstance(second, Bounds) else second
    overlap = intersection(left, right)
    if overlap:
        return Proximity(overlap[0], overlap[0], overlap)

    contact = _contact(left, right) or _contact(right, left)
    if contact is not None:
        return Proximity(contact, contact)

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

"""Flatten and clip local canvas contours for painting and attachments."""

from __future__ import annotations

from collections import deque
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from fractions import Fraction
from math import cos, pi, sin, ulp

from ..drawables import (
    DrawablePathCommand,
    PathClose,
    PathCubic,
    PathLine,
    PathMove,
    PathQuadratic,
)
from ..geometry import Bounds, Point
from ..units import POINT_TOLERANCE, Length


def encloses(clip: Bounds, bounds: Bounds) -> bool:
    """A translation can change the last bit of a coincident edge."""
    return clip.contains(bounds) or clip.expanded(POINT_TOLERANCE).contains(bounds)


def area_overlap(clip: Bounds, box: Bounds) -> Bounds | None:
    """Reject roundoff-sized slivers at an otherwise tangent edge."""
    overlap = clip.intersection(box)
    if overlap is None or min(overlap.width, overlap.height) <= POINT_TOLERANCE:
        return None
    return overlap


def _same_point(a: Point, b: Point) -> bool:
    return (
        max(abs((a.x - b.x).points), abs((a.y - b.y).points)) <= POINT_TOLERANCE.points
    )


def _clip_outliers(
    start: Point, end: Point, clip: Bounds
) -> tuple[Point, Point] | None:
    """Keep exact interval endpoints until both coordinates fit on the slide.

    When an outlier is many orders of magnitude wider than the viewport,
    the two visible fractions can round to the same float, even at t=1.
    """
    lo, hi = Fraction(0), Fraction(1)
    axes = []
    for a, b, origin, size in (
        (start.x, end.x, clip.x, clip.width),
        (start.y, end.y, clip.y, clip.height),
    ):
        x = Fraction(a.points)
        dx = Fraction(b.points) - x
        axes.append((x, dx))
        near = Fraction(origin.points)
        far = near + Fraction(size.points)
        if not dx:
            if not near <= x <= far:
                return None
            continue
        t0, t1 = (near - x) / dx, (far - x) / dx
        lo, hi = max(lo, min(t0, t1)), min(hi, max(t0, t1))
        if lo >= hi:
            return None

    def at(t: Fraction) -> Point:
        x, y = (Length(float(a + t * d)) for a, d in axes)
        return Point(x, y)

    return at(lo), at(hi)


def clip_segment(start: Point, end: Point, clip: Bounds) -> tuple[Point, Point] | None:
    if (
        max(ulp(v.points) for v in (start.x, start.y, end.x, end.y))
        > POINT_TOLERANCE.points
    ):
        segment = _clip_outliers(start, end, clip)
        if segment is None:
            return None
        a, b = segment
    else:
        interval = clip.clip_interval(start, end, include_touch=True)
        if interval is None:
            return None
        lo, hi = interval
        a, b = start.interpolate(end, lo), start.interpolate(end, hi)
    if _same_point(a, b):
        return None
    return a, b


def clipped_runs(
    points: tuple[Point, ...], clip: Bounds
) -> Iterable[tuple[Point, ...]]:
    """Yield connected visible runs without bridging a trip outside the frame."""
    run: list[Point] = []
    for start, end in zip(points, points[1:]):
        if _same_point(start, end):
            continue
        segment = clip_segment(start, end, clip)
        if run and (segment is None or not _same_point(run[-1], segment[0])):
            yield tuple(run)
            run = []
        if segment is not None:
            if not run:
                run.append(segment[0])
            run.append(segment[1])
    if run:
        yield tuple(run)


@dataclass(frozen=True)
class Contour:
    points: tuple[Point, ...]
    closed: bool = False

    @property
    def outline(self) -> tuple[Point, ...]:
        return (*self.points, self.points[0]) if self.closed else self.points

    def segments(self, width: Length) -> Iterable[tuple[Point, Point, Length]]:
        points = self.outline
        for start, end in zip(points, points[1:]):
            yield start, end, width

    def strokes(self, clip: Bounds) -> Iterable[Contour]:
        if self.closed and encloses(clip, Bounds.enclosing(self.points)):
            yield self
            return
        runs = list(clipped_runs(self.outline, clip))
        # A closed shape has no cap or dash restart at its first vertex.
        if self.closed and len(runs) > 1 and _same_point(runs[0][0], runs[-1][-1]):
            runs[0] = runs.pop() + runs[0][1:]
        for run in runs:
            yield Contour(run)


def flatten_path(
    commands: Iterable[DrawablePathCommand],
) -> Iterable[Contour]:
    """Iterate the separate contours of a path as polylines."""
    result: list[Point] = []
    current = None
    start = None
    for command in commands:
        if isinstance(command, PathMove):
            if len(result) > 1:
                yield Contour(tuple(result))
            current = start = command.point
            result = [current]
        elif isinstance(command, PathLine) and current is not None:
            current = command.point
            result.append(current)
        elif isinstance(command, PathQuadratic) and current is not None:
            origin = current
            for index in range(1, 17):
                amount = index / 16
                inverse = 1 - amount
                result.append(
                    Point(
                        origin.x * (inverse * inverse)
                        + command.control.x * (2 * inverse * amount)
                        + command.end.x * (amount * amount),
                        origin.y * (inverse * inverse)
                        + command.control.y * (2 * inverse * amount)
                        + command.end.y * (amount * amount),
                    )
                )
            current = command.end
        elif isinstance(command, PathCubic) and current is not None:
            origin = current
            for index in range(1, 17):
                amount = index / 16
                inverse = 1 - amount
                result.append(
                    Point(
                        origin.x * (inverse**3)
                        + command.control1.x * (3 * inverse * inverse * amount)
                        + command.control2.x * (3 * inverse * amount * amount)
                        + command.end.x * (amount**3),
                        origin.y * (inverse**3)
                        + command.control1.y * (3 * inverse * inverse * amount)
                        + command.control2.y * (3 * inverse * amount * amount)
                        + command.end.y * (amount**3),
                    )
                )
            current = command.end
        elif isinstance(command, PathClose) and start is not None:
            if len(result) > 1:
                yield Contour(tuple(result), closed=True)
            result = [start]
            current = start
    if len(result) > 1:
        yield Contour(tuple(result))


def ellipse_contour(bounds: Bounds) -> Contour:
    """Approximate an ellipse as a closed contour when it needs clipping."""
    return _rounded_outline(bounds, bounds.width / 2, bounds.height / 2)


def rectangle_contour(bounds: Bounds, radius: Length) -> Contour:
    r = min(radius, bounds.width / 2, bounds.height / 2)
    return _rounded_outline(bounds, r, r)


def _rounded_outline(bounds: Bounds, rx: Length, ry: Length) -> Contour:
    left, right = bounds.x + rx, bounds.x + bounds.width - rx
    top, bottom = bounds.y + ry, bounds.y + bounds.height - ry
    centers = ((right, bottom), (left, bottom), (left, top), (right, top))
    points: list[Point] = []
    intervals = 12 if rx.points and ry.points else 1
    for corner, (x, y) in enumerate(centers):
        for index in range(intervals + 1):
            angle = (corner + index / intervals) * pi / 2
            point = Point(
                x + rx * round(cos(angle), 15), y + ry * round(sin(angle), 15)
            )
            if not points or points[-1] != point:
                points.append(point)
    if len(points) > 1 and _same_point(points[-1], points[0]):
        points.pop()
    return Contour(tuple(points), closed=True)


@dataclass(frozen=True)
class ClippedContours:
    """Open strokes and closed fills have different behavior at the crop edge."""

    fills: tuple[Contour, ...]
    strokes: tuple[Contour, ...]

    @property
    def bounds(self) -> Bounds | None:
        points = tuple(p for run in (*self.fills, *self.strokes) for p in run.points)
        return Bounds.enclosing(points) if points else None


def clip_contours(
    contours: Iterable[Contour], clip: Bounds, *, filled: bool, stroked: bool
) -> ClippedContours:
    fills = []
    strokes: list[Contour] = []
    for contour in contours:
        if filled:
            polygon = _clip_polygon(contour.points, clip)
            if polygon:
                fills.append(Contour(polygon, closed=True))
        if stroked:
            strokes.extend(contour.strokes(clip))
    return ClippedContours(tuple(fills), tuple(strokes))


def _clip_polygon(points: tuple[Point, ...], clip: Bounds) -> tuple[Point, ...]:
    result = list(points)
    edges: tuple[
        tuple[Callable[[Point], bool], Callable[[Point, Point], Point]], ...
    ] = (
        (lambda p: p.x >= clip.x, lambda a, b: _vertical(a, b, clip.x)),
        (
            lambda p: p.x <= clip.x + clip.width,
            lambda a, b: _vertical(a, b, clip.x + clip.width),
        ),
        (lambda p: p.y >= clip.y, lambda a, b: _horizontal(a, b, clip.y)),
        (
            lambda p: p.y <= clip.y + clip.height,
            lambda a, b: _horizontal(a, b, clip.y + clip.height),
        ),
    )
    for inside, intersection in edges:
        source, result = result, []
        if not source:
            break
        previous = source[-1]
        for current in source:
            if inside(current):
                if not inside(previous):
                    result.append(intersection(previous, current))
                result.append(current)
            elif inside(previous):
                result.append(intersection(previous, current))
            previous = current
    return _simplify_fill(result)


def _straight(a: Point, b: Point, c: Point) -> bool:
    # Discard vertices when the triangle is thinner than the coordinate
    # tolerance. Includes duplicates and cut edges traversed in reverse.
    dx, dy = (b.x - a.x).points, (b.y - a.y).points
    ex, ey = (c.x - a.x).points, (c.y - a.y).points
    return abs(dx * ey - dy * ex) <= POINT_TOLERANCE.points * max(
        abs(dx), abs(dy), abs(ex), abs(ey)
    )


def _simplify_fill(points: Iterable[Point]) -> tuple[Point, ...]:
    """Clean clipped spikes without cancelling self-intersecting lobes."""
    ring: deque[Point] = deque()
    for point in points:
        while len(ring) > 1 and _straight(ring[-2], ring[-1], point):
            ring.pop()
        ring.append(point)
    # Close the cycle. Removing an endpoint can expose another spike.
    while len(ring) >= 3:
        if _straight(ring[-2], ring[-1], ring[0]):
            ring.pop()
        elif _straight(ring[-1], ring[0], ring[1]):
            ring.popleft()
        else:
            return tuple(ring)
    return ()


def _vertical(start: Point, end: Point, x: Length) -> Point:
    amount = (x - start.x) / (end.x - start.x)
    return Point(x, start.y + (end.y - start.y) * amount)


def _horizontal(start: Point, end: Point, y: Length) -> Point:
    amount = (y - start.y) / (end.y - start.y)
    return Point(start.x + (end.x - start.x) * amount, y)

from __future__ import annotations

from dataclasses import dataclass
from math import hypot, isfinite
from typing import ClassVar, Literal, Union

from .units import Length, pt, require_length


@dataclass(frozen=True)
class Point:
    x: Length
    y: Length

    def __post_init__(self) -> None:
        require_length(self.x)
        require_length(self.y)


@dataclass(frozen=True)
class RelativePoint:
    x: float
    y: float

    center: ClassVar[RelativePoint]
    top: ClassVar[RelativePoint]
    bottom: ClassVar[RelativePoint]
    left: ClassVar[RelativePoint]
    right: ClassVar[RelativePoint]
    top_left: ClassVar[RelativePoint]
    top_right: ClassVar[RelativePoint]
    bottom_left: ClassVar[RelativePoint]
    bottom_right: ClassVar[RelativePoint]

    def __post_init__(self) -> None:
        if not isfinite(self.x) or not isfinite(self.y):
            raise ValueError("RelativePoint coordinates must be finite")


RelativePoint.center = RelativePoint(0.5, 0.5)
RelativePoint.top = RelativePoint(0.5, 0)
RelativePoint.bottom = RelativePoint(0.5, 1)
RelativePoint.left = RelativePoint(0, 0.5)
RelativePoint.right = RelativePoint(1, 0.5)
RelativePoint.top_left = RelativePoint(0, 0)
RelativePoint.top_right = RelativePoint(1, 0)
RelativePoint.bottom_left = RelativePoint(0, 1)
RelativePoint.bottom_right = RelativePoint(1, 1)


@dataclass(frozen=True)
class Vector:
    """A dimensionless direction in slide coordinates."""

    x: float
    y: float


@dataclass(frozen=True)
class PathSample:
    point: Point
    tangent: Vector
    segment: int
    distance: Length

    @property
    def normal(self) -> Vector:
        """Rotate the forward tangent clockwise in slide coordinates."""
        return Vector(-self.tangent.y, self.tangent.x)


SegmentSelector = Union[int, Literal["longest"]]


def _validate_position(at: float | Length, segment: SegmentSelector | None) -> None:
    if (
        segment is not None
        and segment != "longest"
        and (not isinstance(segment, int) or isinstance(segment, bool))
    ):
        raise ValueError("Path segment must be an index or 'longest'")
    if isinstance(at, Length):
        return
    if isinstance(at, bool) or not isinstance(at, (int, float)):
        raise TypeError("Path position must be a fraction or Length")
    if not 0 <= at <= 1:
        raise ValueError("Path fraction must be between 0 and 1")


@dataclass(frozen=True)
class PathGeometry:
    """A directed polyline parameterized by distance along its nonempty legs."""

    points: tuple[Point, ...]

    def __post_init__(self) -> None:
        if len(self.points) < 2:
            raise ValueError("A path needs at least two points")
        if not all(isinstance(point, Point) for point in self.points):
            raise TypeError("Path vertices must be Points")
        # Collapse duplicates, retaining two endpoints for a fully collapsed path.
        points = tuple(
            p for i, p in enumerate(self.points) if not i or p != self.points[i - 1]
        )
        object.__setattr__(self, "points", points if len(points) > 1 else points * 2)

    @property
    def lengths(self) -> tuple[Length, ...]:
        return tuple(
            pt(hypot((b.x - a.x).points, (b.y - a.y).points))
            for a, b in zip(self.points, self.points[1:])
        )

    @property
    def length(self) -> Length:
        return sum(self.lengths, pt(0))

    def translated(self, x: Length, y: Length) -> PathGeometry:
        return PathGeometry(tuple(Point(p.x + x, p.y + y) for p in self.points))

    def sample(
        self, at: float | Length = 0.5, *, segment: SegmentSelector | None = None
    ) -> PathSample:
        """Sample the whole path or one leg. Negative lengths count from the end."""
        _validate_position(at, segment)
        lengths = self.lengths
        if segment is None:
            span = sum(lengths, pt(0))
            start = pt(0)
        else:
            i = lengths.index(max(lengths)) if segment == "longest" else segment
            if not -len(lengths) <= i < len(lengths):
                raise ValueError(
                    f"Path segment {i} out of range for {len(lengths)} segments"
                )
            i %= len(lengths)
            span = lengths[i]
            start = sum(lengths[:i], pt(0))
        if isinstance(at, Length):
            offset = min(span, at) if at >= pt(0) else max(pt(0), span + at)
        else:
            offset = span * at
        distance = start + offset
        if segment is None:
            # Select the outgoing tangent at an interior bend.
            for i, length in enumerate(lengths):
                if distance < start + length or i == len(lengths) - 1:
                    break
                start += length
        length = lengths[i]
        a, b = self.points[i : i + 2]
        if length == pt(0):
            return PathSample(a, Vector(1, 0), i, distance)
        dx, dy = b.x - a.x, b.y - a.y
        t = (distance - start) / length
        point = b if distance == start + length else Point(a.x + dx * t, a.y + dy * t)
        return PathSample(point, Vector(dx / length, dy / length), i, distance)

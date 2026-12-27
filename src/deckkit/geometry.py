from __future__ import annotations

from bisect import bisect_right
from collections.abc import Iterable
from copy import copy
from dataclasses import dataclass, field
from functools import cached_property
from itertools import accumulate
from math import cos, fsum, hypot, isfinite, radians, sin, ulp
from typing import ClassVar, Literal, Union

from .units import POINT_TOLERANCE, Length, pt, require_length


@dataclass(frozen=True)
class Point:
    x: Length
    y: Length

    def __post_init__(self) -> None:
        require_length(self.x)
        require_length(self.y)

    def interpolate(self, b: Point, t: float) -> Point:
        if t == 0:
            return self
        if t == 1:
            return b
        return Point(self.x.interpolate(b.x, t), self.y.interpolate(b.y, t))


@dataclass(frozen=True)
class Bounds:
    x: Length
    y: Length
    width: Length
    height: Length

    def __post_init__(self) -> None:
        require_length(self.x)
        require_length(self.y)
        require_length(self.width)
        require_length(self.height)

    @property
    def center(self) -> Point:
        return Point(self.x + self.width / 2, self.y + self.height / 2)

    def point_at(self, anchor: RelativePoint) -> Point:
        return Point(self.x + self.width * anchor.x, self.y + self.height * anchor.y)

    def expanded(self, distance: Length) -> Bounds:
        """Extend all four sides outward by the same distance."""
        return Bounds(
            self.x - distance,
            self.y - distance,
            self.width + distance * 2,
            self.height + distance * 2,
        )

    def translated(self, x: Length, y: Length) -> Bounds:
        return Bounds(self.x + x, self.y + y, self.width, self.height)

    @classmethod
    def enclosing(cls, points: tuple[Point, ...]) -> Bounds:
        if not points:
            return cls(pt(0), pt(0), pt(0), pt(0))
        left = min(point.x for point in points)
        top = min(point.y for point in points)
        right = max(point.x for point in points)
        bottom = max(point.y for point in points)
        return cls(left, top, right - left, bottom - top)

    @classmethod
    def union(cls, boxes: Iterable[Bounds]) -> Bounds:
        """Smallest box containing all boxes. Empty input yields zero at the origin."""
        return cls.enclosing(
            tuple(
                point
                for b in boxes
                for point in (Point(b.x, b.y), Point(b.x + b.width, b.y + b.height))
            )
        )

    def intersection(self, second: Bounds) -> Bounds | None:
        left = max(self.x, second.x)
        top = max(self.y, second.y)
        right = min(self.x + self.width, second.x + second.width)
        bottom = min(self.y + self.height, second.y + second.height)
        if right <= left or bottom <= top:
            return None
        return Bounds(left, top, right - left, bottom - top)

    def contains(self, inner: Bounds) -> bool:
        return (
            inner.x >= self.x
            and inner.y >= self.y
            and inner.x + inner.width <= self.x + self.width
            and inner.y + inner.height <= self.y + self.height
        )

    def clip_interval(
        self, a: Point, b: Point, *, include_touch: bool = False
    ) -> tuple[float, float] | None:
        """Fractions of segment AB inside the box, clipped on both axes."""
        return self._clip(a, b, 1.0, include_touch)

    def ray_interval(self, origin: Point, toward: Point) -> tuple[float, float] | None:
        """Entry and exit parameters on the ray through toward, including tangency."""
        return self._clip(origin, toward, float("inf"), True)

    def _clip(
        self, a: Point, b: Point, hi: float, include_touch: bool
    ) -> tuple[float, float] | None:
        # Clip the parameter interval for a + t(b-a) against both slabs.
        lo = 0.0
        for start, end, near, size in (
            (a.x.points, b.x.points, self.x.points, self.width.points),
            (a.y.points, b.y.points, self.y.points, self.height.points),
        ):
            delta = end - start
            far = near + size
            if not delta:
                if not near <= start <= far:
                    # Reconstructing the far edge from a translated origin and
                    # extent can move a coincident line a few ulps outside.
                    distance = max(near - start, start - far)
                    if not include_touch or distance > 4 * max(
                        ulp(near), ulp(far), ulp(size)
                    ):
                        return None
                continue
            t0, t1 = (near - start) / delta, (far - start) / delta
            if t0 > t1:
                t0, t1 = t1, t0
            lo, hi = max(lo, t0), min(hi, t1)
            if lo > hi or (not include_touch and lo == hi):
                return None
        return lo, hi

    def overlap_area(self, b: Bounds) -> float:
        w = min(self.x + self.width, b.x + b.width) - max(self.x, b.x)
        h = min(self.y + self.height, b.y + b.height) - max(self.y, b.y)
        return max(0.0, w.points) * max(0.0, h.points)


def _components(angle: float) -> tuple[float, float]:
    if angle % 90 == 0:
        return ((1.0, 0.0), (0.0, 1.0), (-1.0, 0.0), (0.0, -1.0))[int(angle / 90) % 4]
    return cos(radians(angle)), sin(radians(angle))


def rotated_size(width: Length, height: Length, angle: float) -> tuple[Length, Length]:
    if angle % 180 == 0:
        return width, height
    if angle % 180 == 90:
        return height, width
    c, s = abs(cos(radians(angle))), abs(sin(radians(angle)))
    return width * c + height * s, height * c + width * s


def projected_extent(
    width: Length, height: Length, direction: Vector, angle: float
) -> Length:
    c, s = _components(angle)
    return (
        width * abs(direction.x * c + direction.y * s)
        + height * abs(direction.y * c - direction.x * s)
    ) / 2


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
    lengths: tuple[Length, ...] = field(init=False, repr=False, compare=False)
    distances: tuple[Length, ...] = field(init=False, repr=False, compare=False)
    longest: int = field(init=False, repr=False, compare=False)
    bounds: Bounds = field(init=False, repr=False, compare=False)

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

        lengths = tuple(
            pt(hypot((b.x - a.x).points, (b.y - a.y).points))
            for a, b in zip(self.points, self.points[1:])
        )
        object.__setattr__(self, "lengths", lengths)
        object.__setattr__(self, "distances", tuple(accumulate(lengths, initial=pt(0))))
        object.__setattr__(self, "longest", lengths.index(max(lengths)))
        object.__setattr__(self, "bounds", Bounds.enclosing(self.points))

    @property
    def length(self) -> Length:
        return self.distances[-1]

    def trimmed(self, start: Length, end: Length) -> PathGeometry:
        """Remove arc lengths at the two ends, collapsing exhausted paths in place."""
        require_length(start)
        require_length(end)
        if start.points < 0 or end.points < 0:
            raise ValueError("Path trim distances must be nonnegative")
        if not start.points and not end.points:
            return self
        if start + end >= self.length:
            meeting = self.sample(start / (start + end)).point
            return PathGeometry((meeting, meeting))
        # Interpolate from the adjacent endpoint on both ends. Subtracting
        # a short trim from the full path length loses precision on long paths.
        i, j = 0, len(self.points) - 1
        while start > self.lengths[i]:
            start -= self.lengths[i]
            i += 1
        while end > self.lengths[j - 1]:
            end -= self.lengths[j - 1]
            j -= 1
        first = self.points[i].interpolate(self.points[i + 1], start / self.lengths[i])
        last = self.points[j].interpolate(self.points[j - 1], end / self.lengths[j - 1])
        return PathGeometry((first, *self.points[i + 1 : j], last))

    def transformed(self, transform: Transform) -> PathGeometry:
        """Rigid motions preserve arc lengths, segment boundaries and ties."""
        points = tuple(transform.point(p) for p in self.points)
        # Recomputing distances from transformed vertices would let roundoff
        # change the selected segment at a bend or between equally long legs.
        path = copy(self)
        object.__setattr__(path, "points", points)
        object.__setattr__(path, "bounds", Bounds.enclosing(points))
        return path

    def translated(self, x: Length, y: Length) -> PathGeometry:
        return self.transformed(Transform(x, y))

    def excluding(
        self, cutouts: tuple[OrientedBounds, ...]
    ) -> tuple[PathGeometry, ...]:
        """Subtract the union of label rectangles and join uninterrupted bends."""
        runs: list[list[Point]] = []
        for a, b in zip(self.points, self.points[1:]):
            holes = sorted(
                interval
                for box in cutouts
                if (interval := box.interval(a, b)) is not None
            )
            cursor = 0.0
            for start, end in [*holes, (1.0, 1.0)]:
                if start > cursor:
                    first = a.interpolate(b, cursor)
                    last = a.interpolate(b, start)
                    if runs and runs[-1][-1] == first:
                        runs[-1].append(last)
                    else:
                        runs.append([first, last])
                cursor = max(cursor, end)
        return tuple(PathGeometry(tuple(run)) for run in runs)

    def sample(
        self, at: float | Length = 0.5, *, segment: SegmentSelector | None = None
    ) -> PathSample:
        """Sample the whole path or one leg. Negative lengths count from the end."""
        _validate_position(at, segment)
        lengths = self.lengths
        if segment is None:
            span = self.length
            start = pt(0)
        else:
            i = self.longest if segment == "longest" else segment
            if not -len(lengths) <= i < len(lengths):
                raise ValueError(
                    f"Path segment {i} out of range for {len(lengths)} segments"
                )
            i %= len(lengths)
            span = lengths[i]
            start = self.distances[i]
        if isinstance(at, Length):
            offset = min(span, at) if at >= pt(0) else max(pt(0), span + at)
        else:
            offset = span * at
        distance = start + offset
        if segment is None:
            # Select the outgoing tangent at an interior bend.
            i = min(bisect_right(self.distances, distance) - 1, len(lengths) - 1)
            start = self.distances[i]
        length = lengths[i]
        a, b = self.points[i : i + 2]
        if length == pt(0):
            return PathSample(a, Vector(1, 0), i, distance)
        dx, dy = b.x - a.x, b.y - a.y
        t = (distance - start) / length
        point = b if distance == start + length else Point(a.x + dx * t, a.y + dy * t)
        return PathSample(point, Vector(dx / length, dy / length), i, distance)


@dataclass(frozen=True)
class Transform:
    """Rigid map from local to parent coordinates, clockwise in degrees."""

    x: Length = pt(0)
    y: Length = pt(0)
    angle: float = 0

    def __post_init__(self) -> None:
        require_length(self.x)
        require_length(self.y)
        if not isfinite(self.angle):
            raise ValueError("Rotation must be finite")

    @classmethod
    def rotation(cls, degrees: float, center: Point) -> Transform:
        offset = cls(angle=degrees).point(center)
        return cls(center.x - offset.x, center.y - offset.y, degrees)

    def then(self, parent: Transform) -> Transform:
        origin = parent.point(Point(self.x, self.y))
        return Transform(origin.x, origin.y, self.angle + parent.angle)

    def inverse(self) -> Transform:
        return Transform(-self.x, -self.y).then(Transform(angle=-self.angle))

    def vector(self, direction: Vector) -> Vector:
        c, s = _components(self.angle)
        return Vector(
            direction.x * c - direction.y * s, direction.x * s + direction.y * c
        )

    def point(self, point: Point) -> Point:
        if not self.angle:
            return Point(point.x + self.x, point.y + self.y)
        c, s = _components(self.angle)
        return Point(
            point.x * c - point.y * s + self.x, point.x * s + point.y * c + self.y
        )

    def bounds(self, box: Bounds) -> Bounds:
        if not self.angle:
            return box.translated(self.x, self.y)
        center = self.point(box.center)
        w, h = rotated_size(box.width, box.height, self.angle)
        return Bounds(center.x - w / 2, center.y - h / 2, w, h)

    def path(self, path: PathGeometry) -> PathGeometry:
        return path.transformed(self)


def _clip_polygon(
    vertices: list[tuple[float, float]], axis: int, bound: float, sign: int
) -> list[tuple[float, float]]:
    """Clip a convex polygon to one side of an axis-aligned boundary."""
    if not vertices:
        return []
    result = []
    a = vertices[-1]
    for b in vertices:
        start = sign * a[axis] - bound
        end = sign * b[axis] - bound
        if (start > 0) != (end > 0):
            t = start / (start - end)
            result.append((a[0] + t * (b[0] - a[0]), a[1] + t * (b[1] - a[1])))
        if end <= 0:
            result.append(b)
        a = b
    return result


@dataclass(frozen=True)
class OrientedBounds:
    """A rectangle with a clockwise rotation about its center."""

    box: Bounds
    angle: float = 0.0

    @classmethod
    def from_local(cls, box: Bounds, transform: Transform) -> OrientedBounds:
        if not transform.angle:
            return cls(transform.bounds(box))
        c = transform.point(box.center)
        return cls(
            Bounds(c.x - box.width / 2, c.y - box.height / 2, box.width, box.height),
            transform.angle,
        )

    @cached_property
    def bounds(self) -> Bounds:
        """Axis-aligned enclosure for quick rejection and layout."""
        if not self.angle:
            return self.box
        center = self.box.center
        w, h = rotated_size(self.box.width, self.box.height, self.angle)
        return Bounds(center.x - w / 2, center.y - h / 2, w, h)

    @cached_property
    def _inverse(self) -> Transform:
        return Transform.rotation(-self.angle, self.box.center)

    def overlap_area(self, other: OrientedBounds) -> float:
        """Intersection area in square points, without counting empty rotated corners."""
        if self.angle % 90 == 0 and other.angle % 90 == 0:
            shared = self._shared_bounds(other)
            return 0.0 if shared is None else shared.width.points * shared.height.points
        return self._area(self._intersection(other))

    def _shared_bounds(self, other: OrientedBounds) -> Bounds | None:
        shared = self.bounds.intersection(other.bounds)
        return (
            shared
            if shared is not None and min(shared.width, shared.height) > POINT_TOLERANCE
            else None
        )

    @staticmethod
    def _area(vertices: list[tuple[float, float]]) -> float:
        area = (
            abs(
                fsum(
                    x * v - y * u
                    for (x, y), (u, v) in zip(vertices, vertices[1:] + vertices[:1])
                )
            )
            / 2
        )
        return 0.0 if area < 1e-10 else area

    def _separated_from(self, other: OrientedBounds) -> bool:
        """Test both face normals in this box's frame before polygon clipping."""
        a, b = self.box.center, other.box.center
        c, s = _components(self.angle)
        x, y = (b.x - a.x).points, (b.y - a.y).points
        width, height = rotated_size(
            other.box.width, other.box.height, other.angle - self.angle
        )
        return (
            abs(c * x + s * y) + POINT_TOLERANCE.points
            >= (self.box.width + width).points / 2
            or abs(c * y - s * x) + POINT_TOLERANCE.points
            >= (self.box.height + height).points / 2
        )

    def _intersection(self, other: OrientedBounds) -> list[tuple[float, float]]:
        if (
            self._shared_bounds(other) is None
            or self._separated_from(other)
            or other._separated_from(self)
        ):
            return []
        # Work about this box's center to keep the numbers small.
        c, s = _components(other.angle - self.angle)
        center = self._inverse.point(other.box.center)
        origin = self.box.center
        dx, dy = (center.x - origin.x).points, (center.y - origin.y).points
        w, h = other.box.width.points / 2, other.box.height.points / 2
        vertices = [
            (dx + c * x - s * y, dy + s * x + c * y)
            for x, y in ((-w, -h), (w, -h), (w, h), (-w, h))
        ]
        for axis, size in enumerate((self.box.width, self.box.height)):
            for sign in (-1, 1):
                vertices = _clip_polygon(vertices, axis, size.points / 2, sign)
        return vertices

    @cached_property
    def corners(self) -> tuple[Point, ...]:
        """Clockwise vertices, starting at the original top left."""
        return self._project(
            [
                (x * self.box.width.points / 2, y * self.box.height.points / 2)
                for x, y in ((-1, -1), (1, -1), (1, 1), (-1, 1))
            ]
        )

    def _project(self, vertices: list[tuple[float, float]]) -> tuple[Point, ...]:
        center = self.box.center
        transform = Transform(center.x, center.y, self.angle)
        return tuple(transform.point(Point(pt(x), pt(y))) for x, y in vertices)

    def intersection_polygon(self, other: OrientedBounds) -> tuple[Point, ...]:
        """Vertices of the shared area in enclosing coordinates."""
        vertices = self._intersection(other)
        return self._project(vertices) if self._area(vertices) else ()

    def encloses(self, other: OrientedBounds) -> bool:
        """Whether the whole rotated rectangle lies inside, allowing flush edges."""
        return all(
            self.contains(corner, inset=-POINT_TOLERANCE) for corner in other.corners
        )

    def contains(self, point: Point, *, inset: Length = pt(0)) -> bool:
        """Include boundary points. A positive inset requires interior clearance."""
        local = self._inverse.point(point) if self.angle else point
        box = self.box
        return (
            box.x + inset <= local.x <= box.x + box.width - inset
            and box.y + inset <= local.y <= box.y + box.height - inset
        )

    def ray_interval(self, origin: Point, toward: Point) -> tuple[float, float] | None:
        if self.angle:
            origin, toward = self._inverse.point(origin), self._inverse.point(toward)
        return self.box.ray_interval(origin, toward)

    def interval(
        self, a: Point, b: Point, *, include_touch: bool = False
    ) -> tuple[float, float] | None:
        if self.angle:
            if self.bounds.clip_interval(a, b, include_touch=include_touch) is None:
                return None
            a, b = self._inverse.point(a), self._inverse.point(b)
        return self.box.clip_interval(a, b, include_touch=include_touch)


@dataclass(frozen=True)
class ConnectorGeometry:
    """Complete route and painted paths, all relative to the drawable origin."""

    route: PathGeometry
    visible_paths: tuple[PathGeometry, ...]

    @classmethod
    def from_route(
        cls, route: PathGeometry, cutouts: tuple[OrientedBounds, ...] = ()
    ) -> ConnectorGeometry:
        return cls(route, route.excluding(cutouts) if cutouts else (route,))

    @property
    def interrupted(self) -> bool:
        return self.visible_paths != (self.route,)

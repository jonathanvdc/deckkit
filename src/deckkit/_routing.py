"""Connector geometry in the coordinate system of the annotated content."""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal, Protocol, Union, runtime_checkable

from .geometry import Bounds, OrientedBounds, PathGeometry, Point, RelativePoint
from .spatial import interior_interval
from .units import POINT_TOLERANCE, Length, pt, require_length


@dataclass(frozen=True)
class RoutingContext:
    """Measured endpoints and content bounds in the same coordinate system."""

    start: Endpoint
    end: Endpoint
    gap: Length
    container: Bounds
    waypoints: tuple[Point, ...] = ()
    label_obstacles: tuple[OrientedBounds, ...] = ()

    def via(self, *points: Point) -> PathGeometry:
        """Attach a route to the requested ports before the shared gap trim."""
        return _attach(self.start, self.end, points)


@runtime_checkable
class ConnectorRoute(Protocol):
    """Return an attached path. DeckKit trims the gap at both ends afterward."""

    def route(self, context: RoutingContext) -> PathGeometry: ...


@runtime_checkable
class LabelAwareRoute(ConnectorRoute, Protocol):
    """Opt in to receiving measured label regions before routing."""

    @property
    def avoid_labels(self) -> bool: ...


@dataclass(frozen=True)
class GroupedRoute(ABC):
    """Plan a named group of connectors together within an annotation scope."""

    group: str

    def __post_init__(self) -> None:
        if not isinstance(self.group, str) or not self.group.strip():
            raise ValueError("A route group needs a nonempty name")

    @abstractmethod
    def route_group(
        self, requests: tuple[RoutingContext, ...]
    ) -> Sequence[PathGeometry]:
        """Return one attached path per request in declaration order."""
        raise NotImplementedError

    def route(self, context: RoutingContext) -> PathGeometry:
        return group_paths(self, (context,))[0]


def group_paths(
    route: GroupedRoute, requests: tuple[RoutingContext, ...]
) -> tuple[PathGeometry, ...]:
    result = route.route_group(requests)
    if not isinstance(result, Sequence):
        raise TypeError(
            f"Route group {route.group!r} must return an ordered sequence of paths"
        )
    paths = tuple(result)
    if len(paths) != len(requests):
        raise ValueError(
            f"Route group {route.group!r} returned {len(paths)} paths for {len(requests)} connectors"
        )
    if any(not isinstance(p, PathGeometry) for p in paths):
        raise TypeError(f"Route group {route.group!r} must return PathGeometry values")
    return paths


@dataclass(frozen=True)
class Straight:
    def route(self, context: RoutingContext) -> PathGeometry:
        return context.via()


@dataclass(frozen=True)
class Orthogonal:
    """Route at right angles, leaving clearance around the outside of turns."""

    clearance: Length = pt(12)

    def __post_init__(self) -> None:
        require_length(self.clearance)
        if self.clearance <= pt(0):
            raise ValueError("Orthogonal clearance must be positive")

    def route(self, context: RoutingContext) -> PathGeometry:
        start, end, bends = _orthogonal(
            context.start, context.end, self.clearance + context.gap
        )
        return _attach(start, end, bends)


Route = Union[Literal["straight", "orthogonal"], ConnectorRoute]


def router(value: Route) -> ConnectorRoute:
    if isinstance(value, str):
        if value == "straight":
            return Straight()
        if value == "orthogonal":
            return Orthogonal()
        raise ValueError("Unknown connector route")
    if not isinstance(value, ConnectorRoute):
        raise TypeError("Expected 'straight', 'orthogonal' or a connector route")
    return value


@dataclass(frozen=True)
class Endpoint:
    point: Point
    region: OrientedBounds
    # None selects automatic boundary attachment. Explicit centers stay fixed.
    position: RelativePoint | None

    def __init__(
        self,
        point: Point,
        region: Bounds | OrientedBounds,
        position: RelativePoint | None,
    ):
        object.__setattr__(self, "point", point)
        object.__setattr__(
            self,
            "region",
            OrientedBounds(region) if isinstance(region, Bounds) else region,
        )
        object.__setattr__(self, "position", position)

    @property
    def bounds(self) -> Bounds:
        return self.region.bounds

    @property
    def departure(self) -> tuple[float, float] | None:
        """Outward direction for a fixed port, or None for boundary attachment."""
        pos = self.position
        if pos is None:
            return None
        return (
            2 * pos.x - 1 if pos.x in (0, 1) else 0,
            2 * pos.y - 1 if pos.y in (0, 1) else 0,
        )

    @property
    def extent(self) -> Bounds:
        """Space up to and including a port offset outside its owner."""
        return Bounds.union((self.bounds, Bounds.enclosing((self.point,))))


def crosses_endpoint(
    port: Endpoint, other: Endpoint, points: tuple[Point, ...]
) -> bool:
    """Does the attached route re-enter the endpoint it starts from?"""
    return endpoint_crossing(port, other, points) is not None


def endpoint_crossing(
    port: Endpoint, other: Endpoint, points: tuple[Point, ...]
) -> tuple[Point, Point] | None:
    """First segment crossing the owner after a legitimate departure."""
    if port.position is not None and port.region.contains(
        port.point, inset=POINT_TOLERANCE
    ):
        # An interior anchor can take several bends around labels
        # before its first exit. Only later re-entry is a crossing.
        first = next(
            (
                i
                for i, p in enumerate(points)
                if not port.region.contains(p, inset=POINT_TOLERANCE)
            ),
            len(points),
        )
        points = points[first:]
    if (
        points
        and port.region.contains(points[-1], inset=POINT_TOLERANCE)
        and port.region.encloses(other.region)
    ):
        # A member's leg also crosses its own enclosure once.
        points = points[:-1]
    for a, b in zip(points, points[1:]):
        if interior_interval(port.region, a, b) is not None:
            return a, b
    return None


def _boundary_distance(
    endpoint: Endpoint, path: PathGeometry, *, reverse: bool = False
) -> Length:
    """Follow interior bends to the actual exit from an automatic endpoint."""
    if endpoint.position is not None:
        return pt(0)
    distance = pt(0)
    points = path.points[::-1] if reverse else path.points
    lengths = path.lengths[::-1] if reverse else path.lengths
    for a, b, length in zip(points, points[1:], lengths):
        if not length.points:
            break
        interval = endpoint.region.ray_interval(a, b)
        if interval is None:
            raise ValueError("Boundary attachment ray misses its bounds")
        if interval[1] <= 1:
            return distance + length * interval[1]
        distance += length
    return distance


def _attach(start: Endpoint, end: Endpoint, via: tuple[Point, ...]) -> PathGeometry:
    path = PathGeometry((start.point, *via, end.point))
    return path.trimmed(
        _boundary_distance(start, path),
        _boundary_distance(end, path, reverse=True),
    )


def _port(endpoint: Endpoint, fallback: RelativePoint) -> Endpoint:
    """Use the normal of an explicit edge or the preferred axis for an interior point."""
    pos = endpoint.position
    if pos is None:
        box = endpoint.bounds
        return Endpoint(
            Point(
                box.x + box.width * fallback.x
                if fallback.x != 0.5
                else max(box.x, min(endpoint.point.x, box.x + box.width)),
                box.y + box.height * fallback.y
                if fallback.y != 0.5
                else max(box.y, min(endpoint.point.y, box.y + box.height)),
            ),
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
    candidates = _candidates(a, b, clearance)
    valid = [route for route in candidates if _clear(a, b, route)]
    # Overlapping boxes may make an exterior route impossible.
    return (
        a,
        b,
        min(valid, key=lambda route: _cost((a.point, *route, b.point)))
        if valid
        else candidates[0],
    )


def _cost(points: tuple[Point, ...]) -> tuple[float, int]:
    return sum(
        abs((q.x - p.x).points) + abs((q.y - p.y).points)
        for p, q in zip(points, points[1:])
    ), len(points)


def _clear(a: Endpoint, b: Endpoint, bends: tuple[Point, ...]) -> bool:
    points = (a.point, *bends, b.point)
    for i, (p, q) in enumerate(zip(points, points[1:])):
        for port in (a, b):
            box = port.bounds
            # Explicit interior anchors must traverse their own box once.
            if (port is a and i == 0 or port is b and i == len(bends)) and (
                box.x < port.point.x < box.x + box.width
                and box.y < port.point.y < box.y + box.height
            ):
                continue
            if p != q and box.clip_interval(p, q) is not None:
                return False
    return True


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


def corridor(a: Length, size_a: Length, b: Length, size_b: Length) -> Length | None:
    """Midline of the open interval separating two projections, if any."""
    low, high = min(a + size_a, b + size_b), max(a, b)
    return (low + high) / 2 if low < high else None


def _candidates(a: Endpoint, b: Endpoint, clearance: Length) -> list[tuple[Point, ...]]:
    assert a.position is not None and b.position is not None
    # Handle vertical departures with the same rules as horizontal ones.
    if a.position.x == 0.5:
        routes = _candidates(_transpose(a), _transpose(b), clearance)
        return [tuple(Point(p.y, p.x) for p in bends) for bends in routes]
    start, end = a.point, b.point
    sx = a.position.x * 2 - 1
    ex = b.position.x * 2 - 1
    ey = b.position.y * 2 - 1

    candidates: list[tuple[Point, ...]] = []
    x1 = _outside(start.x, sx, b.bounds.x, b.bounds.x + b.bounds.width, clearance)
    low = min(a.bounds.y, b.bounds.y) - clearance
    high = max(a.bounds.y + a.bounds.height, b.bounds.y + b.bounds.height) + clearance
    if ey:
        if (end.x - start.x) * sx > pt(0) and (start.y - end.y) * ey > pt(0):
            candidates.append((Point(end.x, start.y),))
        y2 = _outside(end.y, ey, a.bounds.y, a.bounds.y + a.bounds.height, clearance)
        candidates.append((Point(x1, start.y), Point(x1, y2), Point(end.x, y2)))
        for x in (
            min(a.bounds.x, b.bounds.x) - clearance,
            max(a.bounds.x + a.bounds.width, b.bounds.x + b.bounds.width) + clearance,
        ):
            for y in (low, high):
                candidates.append(
                    (
                        Point(x1, start.y),
                        Point(x1, y),
                        Point(x, y),
                        Point(x, y2),
                        Point(end.x, y2),
                    )
                )
    else:
        if sx == ex and start.y != end.y:
            x = (
                max(start.x, end.x) if sx > 0 else min(start.x, end.x)
            ) + clearance * sx
            candidates.append((Point(x, start.y), Point(x, end.y)))
        elif sx != ex and (end.x - start.x) * sx > pt(0):
            if start.y == end.y:
                return [()]
            x = (start.x + end.x) / 2
            candidates.append((Point(x, start.y), Point(x, end.y)))
        x2 = _outside(end.x, ex, a.bounds.x, a.bounds.x + a.bounds.width, clearance)
        middle = corridor(a.bounds.y, a.bounds.height, b.bounds.y, b.bounds.height)
        for track in (middle, low, high):
            if track is not None:
                candidates.append(
                    (
                        Point(x1, start.y),
                        Point(x1, track),
                        Point(x2, track),
                        Point(x2, end.y),
                    )
                )
    return candidates

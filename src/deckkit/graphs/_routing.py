"""Automatic graph routes through measured node geometry."""

from __future__ import annotations

from dataclasses import dataclass
from heapq import heappop, heappush
from math import hypot, inf

from .._routing import Endpoint, RoutingContext
from ..geometry import Bounds, PathGeometry, Point
from ..units import Length, pt, require_length


@dataclass(frozen=True)
class Automatic:
    """Follow layout guides and detour around other graph nodes."""

    clearance: Length = pt(6)

    def __post_init__(self) -> None:
        require_length(self.clearance)
        if self.clearance < pt(0):
            raise ValueError("Automatic clearance must be nonnegative")

    def route(self, context: RoutingContext) -> PathGeometry:
        # Outside a graph there are no measured obstacles.
        return context.via(*context.waypoints)


def _inflate(box: Bounds, distance: Length) -> Bounds:
    return Bounds(
        box.x - distance,
        box.y - distance,
        box.width + 2 * distance,
        box.height + 2 * distance,
    )


def _distance(a: Point, b: Point) -> float:
    return hypot(a.x.points - b.x.points, a.y.points - b.y.points)


def _detour(a: Point, b: Point, obstacles: list[Bounds]) -> list[Point] | None:
    """Find a short visible path through corners only when a leg is blocked."""

    def clear(start: Point, end: Point) -> bool:
        return all(box.clip_interval(start, end) is None for box in obstacles)

    if clear(a, b):
        return []

    if not clear(a, a) or not clear(b, b):
        return None

    # A* with Euclidean lower bound and a small cost for each extra bend.
    # Nudge corners outside the closed rectangles so boundary runs are legal.
    vertices = [a, b]
    for box in obstacles:
        outer = _inflate(box, pt(1e-5))
        vertices.extend(
            Point(x, y)
            for x in (outer.x, outer.x + outer.width)
            for y in (outer.y, outer.y + outer.height)
        )
    costs = [inf] * len(vertices)
    costs[0] = 0
    previous = [0] * len(vertices)
    queue = [(_distance(a, b), 0.0, 0)]
    while queue:
        _, cost, i = heappop(queue)
        if cost > costs[i]:
            continue
        if i == 1:
            path = []
            while previous[i]:
                i = previous[i]
                path.append(vertices[i])
            return path[::-1]
        for j, end in enumerate(vertices):
            if costs[j] <= cost:
                continue
            candidate = cost + _distance(vertices[i], end) + (4 if j != 1 else 0)
            if candidate < costs[j] and clear(vertices[i], end):
                costs[j] = candidate
                previous[j] = i
                heappush(queue, (candidate + _distance(end, b), candidate, j))
    return None


def _exit(endpoint: Endpoint, distance: Length) -> Point:
    """Leave an explicit side anchor along its outward normal."""
    p, pos = endpoint.point, endpoint.position
    if pos is None:
        return p
    dx = 2 * pos.x - 1 if pos.x in (0, 1) else 0
    dy = 2 * pos.y - 1 if pos.y in (0, 1) else 0
    return Point(p.x + distance * dx, p.y + distance * dy)


@dataclass(frozen=True)
class GraphRouter:
    obstacles: tuple[Bounds, ...]
    clearance: Length

    def route(self, context: RoutingContext) -> PathGeometry:
        # Keep layout guides where possible. A narrow corridor may require
        # less clearance, or a custom guide may itself lie inside a node.
        for guides in (context.waypoints, ()) if context.waypoints else ((),):
            for margin in dict.fromkeys((self.clearance, pt(0))):
                bends = self._route(context, guides, margin)
                if bends is not None:
                    return context.via(*bends)
        # Explicit placements can overlap or enclose an endpoint completely.
        return context.via(*context.waypoints)

    def _route(
        self, context: RoutingContext, guides: tuple[Point, ...], margin: Length
    ) -> list[Point] | None:
        obstacles = [_inflate(box, margin) for box in self.obstacles]
        start, end = context.start, context.end
        distance = margin + context.gap + pt(1)
        a, b = _exit(start, distance), _exit(end, distance)
        # A side that already faces the other endpoint needs no extra bend.
        if (
            not guides
            and not any(box.clip_interval(start.point, end.point) for box in obstacles)
            and all(
                p == port.point
                or port.bounds.clip_interval(start.point, end.point) is None
                for p, port in ((a, start), (b, end))
            )
        ):
            return []
        if any(
            box.clip_interval(port.point, p)
            for box in obstacles
            for p, port in ((a, start), (b, end))
            if p != port.point
        ):
            return None
        for p, port in ((a, start), (b, end)):
            if p != port.point:
                obstacles.append(_inflate(port.bounds, margin))
        points = [a, *guides, b]
        result = [a] if a != start.point else []
        for i, (left, right) in enumerate(zip(points, points[1:])):
            extra = _detour(left, right, obstacles)
            if extra is None:
                return None
            result.extend(extra)
            if i < len(guides) or b != end.point:
                result.append(right)
        return result

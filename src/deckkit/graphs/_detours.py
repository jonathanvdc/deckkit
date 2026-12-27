"""Visibility search and simplification for paths between obstacles."""

from __future__ import annotations

from collections.abc import Sequence
from heapq import heappop, heappush
from math import hypot, inf

from .._routing import Endpoint
from ..geometry import Bounds, OrientedBounds, PathGeometry, Point
from ..spatial import interior_interval
from ..units import POINT_TOLERANCE, Length, pt

NUDGE = POINT_TOLERANCE * 10


def distance(a: Point, b: Point) -> float:
    return hypot(a.x.points - b.x.points, a.y.points - b.y.points)


def blocked(path: Sequence[Point], obstacles: Sequence[Bounds]) -> bool:
    return any(
        box.clip_interval(p, q) is not None
        for p, q in zip(path, path[1:])
        for box in obstacles
    )


def _exposed(origin: Point, toward: Point, region: OrientedBounds) -> Point | None:
    """The visible leg begins only where it leaves the attachment region."""
    interval = region.ray_interval(origin, toward)
    if interval is None or interval[1] >= 1:
        return None
    return origin.interpolate(toward, interval[1])


def detour(
    a: Point,
    b: Point,
    obstacles: list[Bounds],
    *,
    start_region: OrientedBounds | None = None,
    end_region: OrientedBounds | None = None,
) -> list[Point] | None:
    """Find a short visible path through corners only when a leg is blocked."""

    # Nearby candidate legs tend to hit the same blocker. Test it first
    # without changing vertex order, which breaks ties in the search.
    checks = obstacles.copy()
    endpoints = tuple(r for r in (start_region, end_region) if r is not None)

    def clear(start: Point, end: Point) -> bool:
        if start_region is not None and start == a:
            exit_point = _exposed(a, end, start_region)
            if exit_point is None:
                return False
            start = exit_point
        if end_region is not None and end == b:
            entry = _exposed(b, start, end_region)
            if entry is None:
                return False
            end = entry
        for i, box in enumerate(checks):
            if box.clip_interval(start, end) is not None:
                checks[0], checks[i] = box, checks[0]
                return False
        return not any(
            interior_interval(region, start, end) is not None for region in endpoints
        )

    if clear(a, b):
        return []

    if (start_region is None and not clear(a, a)) or (
        end_region is None and not clear(b, b)
    ):
        return None

    # A* with Euclidean lower bound and a small cost for each extra bend.
    # Nudge corners outside the closed rectangles so boundary runs are legal.
    vertices = [a, b]
    for box in obstacles:
        outer = box.expanded(NUDGE)
        vertices.extend(
            Point(x, y)
            for x in (outer.x, outer.x + outer.width)
            for y in (outer.y, outer.y + outer.height)
        )
    # A caption can overhang an endpoint, hiding all its own corners
    # from the center. Offer bends just outside the attachment boundary.
    for region in endpoints:
        if any(region.bounds.intersection(box) is not None for box in obstacles):
            vertices.extend(
                OrientedBounds(region.box.expanded(NUDGE), region.angle).corners
            )
    remaining = [distance(v, b) for v in vertices]
    costs = [inf] * len(vertices)
    costs[0] = 0
    previous = [0] * len(vertices)
    queue = [(remaining[0], 0.0, 0)]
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
            candidate = cost + distance(vertices[i], end) + (4 if j != 1 else 0)
            estimate = candidate + remaining[j]
            if (
                candidate < costs[j]
                and estimate <= costs[1]
                and clear(vertices[i], end)
            ):
                costs[j] = candidate
                previous[j] = i
                heappush(queue, (estimate, candidate, j))
    return None


def on_axis_segment(u: Point, v: Point, w: Point) -> bool:
    return (u.x == v.x == w.x and min(u.y, w.y) <= v.y <= max(u.y, w.y)) or (
        u.y == v.y == w.y and min(u.x, w.x) <= v.x <= max(u.x, w.x)
    )


def square_detour(path: list[Point], obstacles: list[Bounds]) -> list[Point]:
    """Try the outer tracks of an existing detour between two side anchors."""
    start, *inner, end = path
    a, b = inner[0], inner[-1]
    bounds = Bounds.enclosing(tuple(inner))
    candidates = [
        [a, Point(x, a.y), Point(x, b.y), b]
        for x in (bounds.x, bounds.x + bounds.width)
    ] + [
        [a, Point(a.x, y), Point(b.x, y), b]
        for y in (bounds.y, bounds.y + bounds.height)
    ]
    best = inner
    limit = PathGeometry(tuple(path)).length * 1.1
    for option in candidates:
        if blocked(option, obstacles):
            continue
        # Only merge collinear runs when the direction stays the same.
        simplified = [start]
        for p in (*option, end):
            if simplified[-1] == p:
                continue
            if len(simplified) > 1:
                u, v = simplified[-2:]
                if on_axis_segment(u, v, p):
                    simplified.pop()
            simplified.append(p)
        if len(simplified) - 2 >= len(best):
            continue
        if PathGeometry(tuple(simplified)).length <= limit:
            best = simplified[1:-1]
    return best


def retraces(points: Sequence[Point]) -> bool:
    """Detect a bend that immediately doubles back over the previous leg."""
    for a, b, c in zip(points, points[1:], points[2:]):
        x, y = (b.x - a.x).points, (b.y - a.y).points
        u, v = (c.x - b.x).points, (c.y - b.y).points
        if x * u + y * v < 0 and abs(x * v - y * u) <= POINT_TOLERANCE.points * min(
            hypot(x, y), hypot(u, v)
        ):
            return True
    return False


def exit_point(
    endpoint: Endpoint,
    distance: Length,
    blockers: Sequence[Bounds],
    *,
    guide: Point | None = None,
) -> Point:
    """Leave an explicit side anchor along its outward normal."""
    p, pos = endpoint.point, endpoint.position
    direction = endpoint.departure
    if direction is None:
        return p
    assert pos is not None
    dx, dy = direction
    if not dx and not dy:
        return p
    # An offset anchor may be inside its box. Allow the stub to reach
    # the requested side before counting clearance from that boundary.
    boundary = endpoint.bounds.point_at(pos)
    inset = max(pt(0), (boundary.x - p.x) * dx, (boundary.y - p.y) * dy)
    origin = Point(p.x + inset * dx, p.y + inset * dy)
    if guide is not None:
        # Leave room to reach the guide without overshooting it. Two
        # facing ports can otherwise share one stub tip and retrace a leg.
        advance = ((guide.x - origin.x) * dx + (guide.y - origin.y) * dy) / (
            dx * dx + dy * dy
        )
        if advance > pt(0):
            distance = min(distance, advance / 2)
    target = Point(origin.x + distance * dx, origin.y + distance * dy)
    # Preserve the departure normal even if the full stub would end
    # on or inside a neighbor. Trimming the gap can cross this bend.
    hits = (box.clip_interval(origin, target, include_touch=True) for box in blockers)
    first = min((hit[0] for hit in hits if hit and hit[0] > 0), default=None)
    return target if first is None else origin.interpolate(target, first / 2)

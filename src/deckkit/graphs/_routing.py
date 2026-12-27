"""Automatic graph routes through measured node geometry."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, replace
from heapq import heappop, heappush
from math import copysign, hypot, inf
from typing import Literal

from .._routing import Endpoint, RoutingContext, corridor
from ..geometry import Bounds, PathGeometry, Point
from ..spatial import interior_interval
from ..units import POINT_TOLERANCE, Length, pt, require_length

_NUDGE = POINT_TOLERANCE * 10


@dataclass(frozen=True)
class Automatic:
    """Follow layout guides and detour around graph nodes or reserved labels.

    Set avoid_labels to route around independent annotations in either
    Graph or Annotated, including hidden labels that still reserve space.
    """

    clearance: Length = pt(6)
    avoid_labels: bool = False

    def __post_init__(self) -> None:
        if not isinstance(self.avoid_labels, bool):
            raise TypeError("avoid_labels must be a boolean")
        require_length(self.clearance)
        if self.clearance < pt(0):
            raise ValueError("Automatic clearance must be nonnegative")

    def route(self, context: RoutingContext) -> PathGeometry:
        direct = context.via(*context.waypoints)
        if self.avoid_labels and context.label_obstacles:
            return GraphRouter((), self).route(context, direct=direct)
        return direct


def _distance(a: Point, b: Point) -> float:
    return hypot(a.x.points - b.x.points, a.y.points - b.y.points)


def _blocked(path: Sequence[Point], obstacles: Sequence[Bounds]) -> bool:
    return any(
        box.clip_interval(p, q) is not None
        for p, q in zip(path, path[1:])
        for box in obstacles
    )


def _detour(a: Point, b: Point, obstacles: list[Bounds]) -> list[Point] | None:
    """Find a short visible path through corners only when a leg is blocked."""

    # Nearby candidate legs tend to hit the same blocker. Test it first
    # without changing vertex order, which breaks ties in the search.
    checks = obstacles.copy()

    def clear(start: Point, end: Point) -> bool:
        for i, box in enumerate(checks):
            if box.clip_interval(start, end) is not None:
                checks[0], checks[i] = box, checks[0]
                return False
        return True

    if clear(a, b):
        return []

    if not clear(a, a) or not clear(b, b):
        return None

    # A* with Euclidean lower bound and a small cost for each extra bend.
    # Nudge corners outside the closed rectangles so boundary runs are legal.
    vertices = [a, b]
    for box in obstacles:
        outer = box.expanded(_NUDGE)
        vertices.extend(
            Point(x, y)
            for x in (outer.x, outer.x + outer.width)
            for y in (outer.y, outer.y + outer.height)
        )
    remaining = [_distance(v, b) for v in vertices]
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
            candidate = cost + _distance(vertices[i], end) + (4 if j != 1 else 0)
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


def _on_axis_segment(u: Point, v: Point, w: Point) -> bool:
    return (u.x == v.x == w.x and min(u.y, w.y) <= v.y <= max(u.y, w.y)) or (
        u.y == v.y == w.y and min(u.x, w.x) <= v.x <= max(u.x, w.x)
    )


def _square_detour(path: list[Point], obstacles: list[Bounds]) -> list[Point]:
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
        if _blocked(option, obstacles):
            continue
        # Only merge collinear runs when the direction stays the same.
        simplified = [start]
        for p in (*option, end):
            if simplified[-1] == p:
                continue
            if len(simplified) > 1:
                u, v = simplified[-2:]
                if _on_axis_segment(u, v, p):
                    simplified.pop()
            simplified.append(p)
        if len(simplified) - 2 >= len(best):
            continue
        if PathGeometry(tuple(simplified)).length <= limit:
            best = simplified[1:-1]
    return best


def _exit(endpoint: Endpoint, distance: Length, blockers: Sequence[Bounds]) -> Point:
    """Leave an explicit side anchor along its outward normal."""
    p, pos = endpoint.point, endpoint.position
    if pos is None:
        return p
    dx = 2 * pos.x - 1 if pos.x in (0, 1) else 0
    dy = 2 * pos.y - 1 if pos.y in (0, 1) else 0
    if not dx and not dy:
        return p
    # An offset anchor may be inside its box. Allow the stub to reach
    # the requested side before counting clearance from that boundary.
    boundary = endpoint.bounds.point_at(pos)
    inset = max(pt(0), (boundary.x - p.x) * dx, (boundary.y - p.y) * dy)
    origin = Point(p.x + inset * dx, p.y + inset * dy)
    target = Point(origin.x + distance * dx, origin.y + distance * dy)
    # Preserve the departure normal even if the full stub would end
    # on or inside a neighbor. Trimming the gap can cross this bend.
    hits = (box.clip_interval(origin, target, include_touch=True) for box in blockers)
    first = min((hit[0] for hit in hits if hit and hit[0] > 0), default=None)
    return target if first is None else origin.interpolate(target, first / 2)


def _exits(endpoint: Endpoint, track: Bounds) -> list[Point]:
    """Project a fixed side or each automatic candidate onto the outer track."""
    p = endpoint.point
    left, top = track.x, track.y
    right, bottom = left + track.width, top + track.height
    choices = [Point(right, p.y), Point(p.x, top), Point(left, p.y), Point(p.x, bottom)]
    pos = endpoint.position
    if pos is None:
        return choices
    fixed = [
        q
        for q, match in zip(choices, (pos.x == 1, pos.y == 0, pos.x == 0, pos.y == 1))
        if match
    ]
    return fixed or choices


def _approach(
    endpoint: Endpoint,
    exit_point: Point,
    obstacles: list[Bounds],
    margin: Length,
    gap: Length,
) -> list[Point] | None:
    """Bends between a fixed port and its track, in outward order."""
    if endpoint.position is None or not _blocked(
        (endpoint.point, exit_point), obstacles
    ):
        # Only exposed legs of automatic attachments are checked, after clipping.
        return []
    stub = _exit(endpoint, margin + gap + pt(1), obstacles)
    if stub == endpoint.point or _blocked((endpoint.point, stub), obstacles):
        return None
    extra = _detour(stub, exit_point, [*obstacles, endpoint.bounds.expanded(margin)])
    return None if extra is None else [stub, *extra]


def _perimeter(a: Point, b: Point, track: Bounds) -> tuple[list[Point], list[Point]]:
    """Walk either way between two ports on a rectangular track."""
    x, y = track.x, track.y
    r, d = x + track.width, y + track.height
    corners = [Point(x, y), Point(r, y), Point(r, d), Point(x, d)]

    def distance(p: Point) -> Length:
        if p.y == y:
            return p.x - x
        if p.x == r:
            return track.width + p.y - y
        if p.y == d:
            return track.width + track.height + r - p.x
        return track.width * 2 + track.height + d - p.y

    def walk(start: Point, end: Point) -> list[Point]:
        low, high = distance(start), distance(end)
        if low < high:
            middle = [p for p in corners if low < distance(p) < high]
        else:
            middle = [p for p in corners if distance(p) > low] + [
                p for p in corners if distance(p) < high
            ]
        return [start, *middle, end]

    return walk(a, b), walk(b, a)[::-1]


@dataclass(frozen=True)
class GraphRouter:
    obstacles: tuple[Bounds, ...]
    policy: Automatic
    loop: bool = False
    enclosure_end: Literal["start", "end"] | None = None
    index: int = 0
    count: int = 1

    @property
    def avoid_labels(self) -> bool:
        return self.policy.avoid_labels

    @property
    def clearance(self) -> Length:
        return self.policy.clearance

    def _label_boxes(self, context: RoutingContext) -> tuple[Bounds, ...]:
        # Captions fully inside an endpoint are already protected by its
        # boundary. A feedback edge still traverses its own enclosure.
        protected = tuple(
            port
            for side, port in (("start", context.start), ("end", context.end))
            if side != self.enclosure_end
        )
        return tuple(
            region.bounds
            for region in context.label_obstacles
            if not any(
                port.region.encloses(region)
                and (
                    port.position is None
                    or not port.region.contains(port.point, inset=POINT_TOLERANCE)
                    or region.contains(port.point)
                )
                for port in protected
            )
        )

    def route(
        self, context: RoutingContext, *, direct: PathGeometry | None = None
    ) -> PathGeometry:
        router = self
        if self.avoid_labels and context.label_obstacles:
            router = replace(
                self, obstacles=self.obstacles + self._label_boxes(context)
            )
        if direct is not None and not _blocked(
            direct.points,
            tuple(box.expanded(self.clearance) for box in router.obstacles),
        ):
            return direct
        return router._plan(context)

    def _plan(self, context: RoutingContext) -> PathGeometry:
        # If all attempts to follow a layout guide hit obstacles, fall back
        # to the same policies that would apply without any guides.
        if context.waypoints:
            path = self._via(context, context.waypoints)
            if path is not None:
                return path
        if self.enclosure_end or self.loop:
            return self._feedback(context)
        if self.count > 1:
            lane = self._lane(context)
            if lane and lane != context.waypoints:
                path = self._via(context, lane)
                if path is not None:
                    return path
        path = self._via(context, ())
        if path is None:
            raise ValueError(
                "No clear automatic route between nodes. Specify a Polyline route."
            )
        return path

    def _via(
        self, context: RoutingContext, guides: tuple[Point, ...]
    ) -> PathGeometry | None:
        for margin in dict.fromkeys((self.clearance, pt(0))):
            bends = self._route(context, guides, margin)
            if bends is None:
                continue
            path = context.via(*bends)
            # Attachment clips the first and last legs to the boxes.
            # A later detour must not re-enter an automatic endpoint.
            if any(
                port.position is None
                and any(
                    interior_interval(port.region, a, b) is not None
                    for a, b in zip(points, points[1:])
                )
                for port, points in (
                    (context.start, path.points[1:]),
                    (context.end, path.points[:-1]),
                )
            ):
                continue
            return path
        return None

    def _lane(self, context: RoutingContext) -> tuple[Point, ...]:
        """Fan short links out about the midpoint of the exposed segment."""
        a, b = context.via().points
        length = _distance(a, b)
        offset = 12 * (self.index - (self.count - 1) / 2)
        if not offset or not length:
            return ()
        mid = a.interpolate(b, 0.5)
        dx, dy = (b.x - a.x).points / length, (b.y - a.y).points / length
        # Put the whole bundle on a line between the facing boundaries.
        # Offsetting along the segment normal can move a guide inside a
        # wide endpoint, even when the segment itself clears both boxes.
        u, v = context.start.extent, context.end.extent
        x = corridor(u.x, u.width, v.x, v.width)
        y = corridor(u.y, u.height, v.y, v.height)
        if x is not None and dx and (y is None or abs(dx) >= abs(dy)):
            mid = a.interpolate(b, (x - a.x) / (b.x - a.x))
            dx, dy = copysign(1, dx), 0.0
        elif y is not None and dy:
            mid = a.interpolate(b, (y - a.y) / (b.y - a.y))
            dx, dy = 0.0, copysign(1, dy)
        # Move the lane beyond any blocker straddling the midpoint. A
        # blocked guide would otherwise collapse both links onto one detour.
        nx, ny = (-dy, dx) if offset > 0 else (dy, -dx)
        distance = abs(offset)
        # Measure successive offsets in free space, skipping the union of
        # blocked intervals. A displaced lane cannot catch its next neighbor.
        toward = Point(mid.x + pt(nx), mid.y + pt(ny))
        hits = (
            box.expanded(self.clearance).ray_interval(mid, toward)
            for box in self.obstacles
        )
        passed = 0.0
        for lo, hi in sorted(hit for hit in hits if hit is not None):
            if lo > distance:
                break
            if hi > passed:
                distance += hi - max(lo, passed) + _NUDGE.points
                passed = hi
        return (Point(mid.x + pt(nx * distance), mid.y + pt(ny * distance)),)

    def _feedback(self, context: RoutingContext) -> PathGeometry:
        """Exit via a clear side and return along an exterior track."""
        reverse = self.enclosure_end == "start"
        inner, outer = (
            (context.end, context.start) if reverse else (context.start, context.end)
        )
        # Prefer a local loop, with a tighter fit if neighbors are close.
        # A blocker can also cover the exit itself. In that case try tracks
        # just beyond the obstructing boxes before giving up.
        radius = context.gap + pt(12 * (1 + self.index))
        box = Bounds.union((inner.extent, outer.extent))
        candidates = [
            (margin, radius + margin)
            for margin in dict.fromkeys((self.clearance, pt(0)))
        ]
        if self.obstacles:
            for margin in dict.fromkeys((self.clearance, pt(0))):
                distances = {
                    max(
                        box.x - b.x,
                        box.y - b.y,
                        b.x + b.width - box.x - box.width,
                        b.y + b.height - box.y - box.height,
                    )
                    + margin
                    + pt(1)
                    for b in self.obstacles
                }
                candidates.extend(
                    (margin, d) for d in sorted(distances) if d > radius + margin
                )
        for margin, reach in candidates:
            track = box.expanded(reach)
            obstacles = [b.expanded(margin) for b in self.obstacles]
            approaches = [
                [
                    (p, _approach(port, p, obstacles, margin, context.gap))
                    for p in _exits(port, track)
                ]
                for port in (inner, outer)
            ]
            best = None
            for start, prefix in approaches[0]:
                for end, suffix in approaches[1]:
                    if prefix is None or suffix is None:
                        continue
                    if start == end and (
                        inner.position is None or outer.position is None
                    ):
                        continue
                    for bends in _perimeter(start, end, track):
                        route = [*prefix, *bends, *reversed(suffix)]
                        path = context.via(*(reversed(route) if reverse else route))
                        # A sibling may cover the invisible center of the enclosure.
                        if _blocked(path.points, obstacles):
                            continue
                        if best is None or path.length < best.length:
                            best = path
            if best is not None:
                return best
        raise ValueError(
            "No clear feedback route around the enclosure. Specify a Polyline route."
        )

    def _route(
        self, context: RoutingContext, guides: tuple[Point, ...], margin: Length
    ) -> list[Point] | None:
        obstacles = [box.expanded(margin) for box in self.obstacles]
        start, end = context.start, context.end
        distance = margin + context.gap + pt(1)
        a = _exit(start, distance, [*obstacles, end.bounds])
        b = _exit(end, distance, [*obstacles, start.bounds])
        # A side that already faces the other endpoint needs no extra bend.
        if (
            not guides
            and (not obstacles or not _blocked(context.via().points, obstacles))
            and all(
                p == port.point
                or port.bounds.clip_interval(start.point, end.point) is None
                # An inset side anchor can still point straight outward.
                or _on_axis_segment(start.point, p, end.point)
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
                obstacles.append(port.bounds.expanded(margin))
        points = [a, *guides, b]
        result = [a] if a != start.point else []
        for i, (left, right) in enumerate(zip(points, points[1:])):
            extra = _detour(left, right, obstacles)
            if extra is None:
                return None
            result.extend(extra)
            if i < len(guides) or b != end.point:
                result.append(right)
        if not guides and a != start.point and b != end.point and len(result) > 2:
            return _square_detour([start.point, *result, end.point], obstacles)
        return result

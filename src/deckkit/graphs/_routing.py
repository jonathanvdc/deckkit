"""Automatic graph routes through measured node geometry."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, replace
from math import copysign
from typing import Literal, final

from .._routing import Endpoint, RoutingContext, corridor, crosses_endpoint
from ..geometry import Bounds, PathGeometry, Point
from ..units import POINT_TOLERANCE, Length, pt, require_length
from ._detours import NUDGE, blocked, detour, on_axis_segment, retraces, square_detour
from ._detours import distance as point_distance

Topology = Literal["link", "loop", "from_enclosure", "to_enclosure"]


@final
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
            router = GraphRouter((), self)
            boxes = router.label_boxes(context)
            if blocked(direct.points, tuple(b.expanded(self.clearance) for b in boxes)):
                return replace(router, obstacles=boxes).plan(context)
        return direct


def _exit(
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
    if endpoint.position is None or not blocked(
        (endpoint.point, exit_point), obstacles
    ):
        # Only exposed legs of automatic attachments are checked, after clipping.
        return []
    stub = _exit(endpoint, margin + gap + pt(1), obstacles)
    if stub == endpoint.point or blocked((endpoint.point, stub), obstacles):
        return None
    extra = detour(stub, exit_point, [*obstacles, endpoint.bounds.expanded(margin)])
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
    topology: Topology = "link"
    key: str | None = None
    index: int = 0
    count: int = 1

    @property
    def avoid_labels(self) -> bool:
        return self.policy.avoid_labels

    @property
    def clearance(self) -> Length:
        return self.policy.clearance

    def label_boxes(self, context: RoutingContext) -> tuple[Bounds, ...]:
        # Captions fully inside an endpoint are already protected by its
        # boundary. A feedback edge still traverses its own enclosure.
        protected = tuple(
            port
            for side, port in (
                ("from_enclosure", context.start),
                ("to_enclosure", context.end),
            )
            if side != self.topology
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

    def route(self, context: RoutingContext) -> PathGeometry:
        router = self
        if self.avoid_labels and context.label_obstacles:
            router = replace(self, obstacles=self.obstacles + self.label_boxes(context))
        try:
            return router.plan(context)
        except ValueError as exc:
            raise ValueError(f"Edge {self.key!r}. {exc}") from exc

    def plan(self, context: RoutingContext) -> PathGeometry:
        # If all attempts to follow a layout guide hit obstacles, fall back
        # to the same policies that would apply without any guides.
        if context.waypoints:
            path = self._via(context, context.waypoints)
            if path is not None:
                return path
        if self.topology != "link":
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

    def _valid(
        self, context: RoutingContext, path: PathGeometry, obstacles: Sequence[Bounds]
    ) -> bool:
        """Check only the exposed path after both boundaries have attached."""
        a, b = context.start, context.end
        points = path.points
        if blocked(points, obstacles):
            return False
        if self.topology != "from_enclosure" and crosses_endpoint(a, b, points):
            return False
        if self.topology != "to_enclosure" and crosses_endpoint(b, a, points[::-1]):
            return False
        if self.topology != "link":
            outer = a if self.topology == "from_enclosure" else b
            if not any(not outer.region.contains(p) for p in points[1:-1]):
                return False
        return not retraces(points)

    def _via(
        self, context: RoutingContext, guides: tuple[Point, ...]
    ) -> PathGeometry | None:
        for margin in dict.fromkeys((self.clearance, pt(0))):
            obstacles = [box.expanded(margin) for box in self.obstacles]
            bends = self._route(context, guides, margin, obstacles)
            if bends is not None:
                path = context.via(*bends)
                if self._valid(context, path, obstacles):
                    return path
        return None

    def _lane(self, context: RoutingContext) -> tuple[Point, ...]:
        """Fan short links out about the midpoint of the exposed segment."""
        a, b = context.via().points
        length = point_distance(a, b)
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
                distance += hi - max(lo, passed) + NUDGE.points
                passed = hi
        return (Point(mid.x + pt(nx * distance), mid.y + pt(ny * distance)),)

    def _feedback(self, context: RoutingContext) -> PathGeometry:
        """Exit via a clear side and return along an exterior track."""
        reverse = self.topology == "from_enclosure"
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
                        if not self._valid(context, path, obstacles):
                            continue
                        if best is None or path.length < best.length:
                            best = path
            if best is not None:
                return best
        raise ValueError(
            "No clear feedback route around the enclosure. Specify a Polyline route."
        )

    def _route(
        self,
        context: RoutingContext,
        guides: tuple[Point, ...],
        margin: Length,
        obstacles: list[Bounds],
    ) -> list[Point] | None:
        obstacles = obstacles.copy()
        start, end = context.start, context.end
        distance = margin + context.gap + pt(1)
        a = _exit(
            start,
            distance,
            [*obstacles, end.bounds],
            guide=guides[0] if guides else None,
        )
        b = _exit(
            end,
            distance,
            [*obstacles, start.bounds],
            guide=guides[-1] if guides else None,
        )
        # A side that already faces the other endpoint needs no extra bend.
        if (
            not guides
            and (not obstacles or not blocked(context.via().points, obstacles))
            and all(
                p == port.point
                or port.bounds.clip_interval(start.point, end.point) is None
                # An inset side anchor can still point straight outward.
                or on_axis_segment(start.point, p, end.point)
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
            extra = detour(
                left,
                right,
                obstacles,
                start_region=start.region
                if i == 0 and start.position is None
                else None,
                end_region=end.region
                if i == len(guides) and end.position is None
                else None,
            )
            if extra is None:
                return None
            result.extend(extra)
            if i < len(guides) or b != end.point:
                result.append(right)
        if not guides and a != start.point and b != end.point and len(result) > 2:
            return square_detour([start.point, *result, end.point], obstacles)
        return result

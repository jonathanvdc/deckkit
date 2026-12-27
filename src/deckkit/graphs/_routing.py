"""Automatic graph routes through measured node geometry."""

from __future__ import annotations

from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from math import copysign
from typing import Literal, final

from .._routing import RoutingContext, corridor, crosses_endpoint
from ..geometry import Bounds, PathGeometry, Point
from ..units import POINT_TOLERANCE, Length, pt, require_length
from ._detours import (
    NUDGE,
    blocked,
    detour,
    exit_point,
    on_axis_segment,
    retraces,
    square_detour,
)
from ._detours import distance as point_distance
from ._feedback import Tracks, feedback_paths, tracks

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
            boxes = _label_boxes(context, "link")
            if blocked(direct.points, tuple(b.expanded(self.clearance) for b in boxes)):
                return _RouteSearch(context, boxes, self.clearance).plan()
        return direct


def _label_boxes(context: RoutingContext, topology: Topology) -> tuple[Bounds, ...]:
    # Captions fully inside an endpoint are already protected by its
    # boundary. A feedback edge still traverses its own enclosure.
    protected = tuple(
        port
        for side, port in (
            ("from_enclosure", context.start),
            ("to_enclosure", context.end),
        )
        if side != topology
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


@dataclass(frozen=True)
class GraphRouter:
    """Bind graph-specific geometry to one automatic edge occurrence."""

    obstacles: tuple[Bounds, ...]
    policy: Automatic
    topology: Topology
    key: str
    index: int
    count: int

    @property
    def avoid_labels(self) -> bool:
        return self.policy.avoid_labels

    def route(self, context: RoutingContext) -> PathGeometry:
        obstacles = self.obstacles
        if self.avoid_labels:
            obstacles += _label_boxes(context, self.topology)
        search = _RouteSearch(
            context,
            obstacles,
            self.policy.clearance,
            self.topology,
            self.index,
            self.count,
        )
        try:
            return search.plan()
        except ValueError as exc:
            raise ValueError(f"Edge {self.key!r}. {exc}") from exc


@dataclass(frozen=True)
class _RouteSearch:
    """Rank candidates and validate the attached path against its surroundings."""

    context: RoutingContext
    obstacles: tuple[Bounds, ...]
    clearance: Length
    topology: Topology = "link"
    index: int = 0
    count: int = 1

    def plan(self) -> PathGeometry:
        # If all attempts to follow a layout guide hit obstacles, fall back
        # to the same policies that would apply without any guides.
        if self.context.waypoints:
            path = self._via(self.context.waypoints)
            if path is not None:
                return path
        if self.topology != "link":
            return self._feedback()
        if self.count > 1:
            lane = self._lane()
            if lane and lane != self.context.waypoints:
                path = self._via(lane)
                if path is not None:
                    return path
        path = self._via(())
        if path is None:
            raise ValueError(
                "No clear automatic route between nodes. Specify a Polyline route."
            )
        return path

    def _valid(self, path: PathGeometry, obstacles: Sequence[Bounds]) -> bool:
        """Check only the exposed path after both boundaries have attached."""
        a, b = self.context.start, self.context.end
        points = path.points
        if blocked(points, obstacles):
            return False
        if self.topology != "from_enclosure" and crosses_endpoint(a, b, points):
            return False
        if self.topology != "to_enclosure" and crosses_endpoint(b, a, points[::-1]):
            return False
        if self.topology != "link":
            outer = a if self.topology == "from_enclosure" else b
            if path.length <= self.context.gap * 2 or not any(
                not outer.region.contains(p) for p in points[1:-1]
            ):
                return False
        return not retraces(points)

    def _via(self, guides: tuple[Point, ...]) -> PathGeometry | None:
        for margin in dict.fromkeys((self.clearance, pt(0))):
            obstacles = [box.expanded(margin) for box in self.obstacles]
            bends = self._route(guides, margin, obstacles)
            if bends is not None:
                path = self.context.via(*bends)
                if self._valid(path, obstacles):
                    return path
        return None

    def _lane(self) -> tuple[Point, ...]:
        """Fan short links out about the midpoint of the exposed segment."""
        a, b = self.context.via().points
        length = point_distance(a, b)
        offset = 12 * (self.index - (self.count - 1) / 2)
        if not offset or not length:
            return ()
        mid = a.interpolate(b, 0.5)
        dx, dy = (b.x - a.x).points / length, (b.y - a.y).points / length
        # Put the whole bundle on a line between the facing boundaries.
        # Offsetting along the segment normal can move a guide inside a
        # wide endpoint, even when the segment itself clears both boxes.
        u, v = self.context.start.extent, self.context.end.extent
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

    def _returns(
        self, family: Tracks, obstacles: list[Bounds], index: int
    ) -> Iterator[PathGeometry]:
        candidates = feedback_paths(
            self.context,
            family.at(index),
            obstacles,
            family.margin,
            reverse=self.topology == "from_enclosure",
        )
        return (p for p in candidates if self._valid(p, obstacles))

    def _feedback(self) -> PathGeometry:
        """Exit via a clear side and return along an exterior track."""
        box = Bounds.union((self.context.start.extent, self.context.end.extent))
        fallback = None
        for family in tracks(
            box, self.obstacles, self.context.gap, self.clearance, self.count
        ):
            obstacles = [b.expanded(family.margin) for b in self.obstacles]

            paths = self._returns(family, obstacles, self.index)
            best = min(paths, key=lambda p: p.length, default=None)
            if best is None:
                continue
            if not obstacles or all(
                i == self.index
                or next(self._returns(family, obstacles, i), None) is not None
                for i in range(self.count)
            ):
                return best
            if fallback is None:
                fallback = best
        if fallback is not None:
            return fallback
        raise ValueError(
            "No clear feedback route around the enclosure. Specify a Polyline route."
        )

    def _route(
        self,
        guides: tuple[Point, ...],
        margin: Length,
        obstacles: list[Bounds],
    ) -> list[Point] | None:
        obstacles = obstacles.copy()
        start, end = self.context.start, self.context.end
        distance = margin + self.context.gap + pt(1)
        a = exit_point(
            start,
            distance,
            [*obstacles, end.bounds],
            guide=guides[0] if guides else None,
        )
        b = exit_point(
            end,
            distance,
            [*obstacles, start.bounds],
            guide=guides[-1] if guides else None,
        )
        # A side that already faces the other endpoint needs no extra bend.
        if (
            not guides
            and (not obstacles or not blocked(self.context.via().points, obstacles))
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

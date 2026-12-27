"""Shared collision scoring for measured annotation candidates."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from typing import Literal

from ._routing import Endpoint, RoutingContext
from .geometry import Bounds, OrientedBounds, PathGeometry, Point
from .spatial import Interference, interior_interval, intersection
from .units import POINT_TOLERANCE, Length, pt, require_length


@dataclass(frozen=True)
class SegmentObstacle:
    a: Point
    b: Point
    radius: Length = pt(0)

    def crosses(self, region: OrientedBounds) -> bool:
        if self.radius.points:
            region = OrientedBounds(region.box.expanded(self.radius), region.angle)
        return interior_interval(region, self.a, self.b) is not None


@dataclass(frozen=True)
class Obstacles:
    boxes: tuple[OrientedBounds, ...]
    segments: tuple[SegmentObstacle, ...]
    vertices: tuple[OrientedBounds, ...] = ()
    leader: Endpoint | None = None
    routes: tuple[PathGeometry, ...] = ()

    @classmethod
    def collect(
        cls,
        boxes: Iterable[OrientedBounds],
        paths: Iterable[PathGeometry],
        *,
        leader: Endpoint | None = None,
    ) -> Obstacles:
        routes = tuple(paths)
        # Allow a little breathing room at bends and arrowheads.
        vertices = tuple(
            OrientedBounds(Bounds(p.x - pt(4), p.y - pt(4), pt(8), pt(8)))
            for route in routes
            for p in route.points
        )
        segments = tuple(
            SegmentObstacle(a, b)
            for route in routes
            for a, b in zip(route.points, route.points[1:])
        )
        return cls(tuple(dict.fromkeys(boxes)), segments, vertices, leader, routes)

    def _leader_crossings(self, region: OrientedBounds) -> int:
        if self.leader is None:
            return 0
        end = Endpoint(region.box.center, region, None)
        line = RoutingContext(self.leader, end, pt(0), region.bounds).via()
        if not line.length.points:
            return 0
        a, b = line.points
        return sum(
            interior_interval(box, a, b) is not None
            for box in self.boxes
            if not box.contains(self.leader.point, inset=POINT_TOLERANCE)
        ) + sum(bool(intersection(line, route)) for route in self.routes)

    def clear(
        self, region: OrientedBounds, *, ignore: OrientedBounds | None = None
    ) -> bool:
        """Short-circuit the score for layouts that reject any conflict."""
        return not (
            any(region.overlap_area(b) for b in self.boxes if b is not ignore)
            or any(s.crosses(region) for s in self.segments)
            or self._leader_crossings(region)
            or any(region.overlap_area(v) for v in self.vertices)
        )

    def score(self, region: OrientedBounds) -> Interference:
        return Interference(
            sum(region.overlap_area(b) for b in self.boxes),
            sum(segment.crosses(region) for segment in self.segments)
            + self._leader_crossings(region),
            sum(region.overlap_area(v) for v in self.vertices),
        )


@dataclass(frozen=True)
class Candidate:
    region: OrientedBounds
    preference: tuple[float, ...]


@dataclass(frozen=True)
class LabelPosition:
    center: Point
    angle: float = 0.0
    interference: Interference | None = None


def choose_position(
    candidates: Iterable[Candidate],
    obstacles: Obstacles,
    *,
    strict: bool,
    description: str,
) -> LabelPosition:
    """Rank by geometry before preference. Candidate order breaks ties."""
    # The first clear candidate in preference order is optimal. A long
    # route can have hundreds of candidates even when its midpoint is free.
    fallback: tuple[Interference, Candidate] | None = None
    for candidate in sorted(candidates, key=lambda c: c.preference):
        cost = obstacles.score(candidate.region)
        if cost.clear:
            return LabelPosition(candidate.region.box.center, candidate.region.angle)
        if fallback is None or cost < fallback[0]:
            fallback = cost, candidate
    if fallback is None:
        raise ValueError(f"No candidates for {description}")
    cost, best = fallback
    if strict:
        raise ValueError(f"No clear placement for {description}")
    return LabelPosition(best.region.box.center, best.region.angle, cost)


Side = Literal["above", "below", "left", "right"]
_SIDES: tuple[Side, ...] = ("right", "left", "above", "below")


@dataclass(frozen=True)
class Beside:
    """Place a label outside an attachment, optionally sliding along a side."""

    preferred: Side = "right"
    alternatives: tuple[Side, ...] | None = None
    gap: Length = pt(4)
    allow_sliding: bool = False
    fallback: Literal["best", "error"] = "best"

    def __post_init__(self) -> None:
        require_length(self.gap)
        if self.gap < pt(0):
            raise ValueError("Label gap must be nonnegative")
        if self.alternatives is not None:
            object.__setattr__(self, "alternatives", tuple(self.alternatives))
        if not all(s in _SIDES for s in self.sides):
            raise ValueError("Expected a label side of right, left, above or below")
        if not isinstance(self.allow_sliding, bool):
            raise TypeError("allow_sliding must be a boolean")
        if self.fallback not in ("best", "error"):
            raise ValueError("Unknown automatic label fallback")

    @property
    def sides(self) -> tuple[Side, ...]:
        rest = _SIDES if self.alternatives is None else self.alternatives
        return tuple(dict.fromkeys((self.preferred, *rest)))

    def _candidates(
        self,
        box: Bounds,
        at: Point,
        width: Length,
        height: Length,
        obstacles: Obstacles,
    ) -> Iterable[Candidate]:
        for rank, side in enumerate(self.sides):
            horizontal = side in ("left", "right")
            if horizontal:
                x = (
                    box.x - self.gap - width
                    if side == "left"
                    else box.x + box.width + self.gap
                )
                base = Bounds(x, at.y - height / 2, width, height)
                a, b = box.y, box.y + box.height
                mid, radius = at.y, height / 2
            else:
                y = (
                    box.y - self.gap - height
                    if side == "above"
                    else box.y + box.height + self.gap
                )
                base = Bounds(at.x - width / 2, y, width, height)
                a, b = box.x, box.x + box.width
                mid, radius = at.x, width / 2

            yield Candidate(OrientedBounds(base), (rank, 0))
            if not self.allow_sliding or a == b:
                continue
            # Rectangle contacts are the ends of the forbidden intervals.
            # Also sample the side for clearances between slanted routes.
            centers = [a + (b - a) * t for t in (0.5, 0.25, 0.75, 0, 1)]
            tight: list[Length] = []
            for obstacle in obstacles.boxes:
                region = obstacle.bounds
                near, size = (
                    (region.y, region.height)
                    if horizontal
                    else (region.x, region.width)
                )
                centers.extend(
                    (near - radius - self.gap, near + size + radius + self.gap)
                )
                tight.extend((near - radius, near + size + radius))
            # Prefer room around neighbors, but fit into a narrow opening
            # even when only a boundary contact can avoid an overlap.
            padded = set(centers)
            for center in dict.fromkeys([*centers, *tight]):
                if a <= center <= b and mid != center:
                    shift = center - mid
                    moved = (
                        base.translated(pt(0), shift)
                        if horizontal
                        else base.translated(shift, pt(0))
                    )
                    yield Candidate(
                        OrientedBounds(moved),
                        (rank, float(center not in padded), abs(shift.points)),
                    )

    def place(
        self,
        box: Bounds,
        at: Point,
        width: Length,
        height: Length,
        obstacles: Obstacles,
    ) -> LabelPosition:
        return choose_position(
            self._candidates(box, at, width, height, obstacles),
            obstacles,
            strict=self.fallback == "error",
            description="automatic label",
        )

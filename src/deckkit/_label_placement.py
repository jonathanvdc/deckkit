"""Shared collision scoring for measured annotation candidates."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from typing import NamedTuple

from .geometry import Bounds, OrientedBounds, PathGeometry, Point
from .units import pt


class Interference(NamedTuple):
    """Smaller is better, with actual intersections dominating proximity."""

    area: float
    crossings: int
    vertex_area: float

    @property
    def clear(self) -> bool:
        return not any(self)


@dataclass(frozen=True)
class Obstacles:
    boxes: tuple[OrientedBounds, ...]
    segments: tuple[tuple[Point, Point], ...]
    vertices: tuple[OrientedBounds, ...]

    @classmethod
    def collect(
        cls, boxes: Iterable[OrientedBounds], paths: Iterable[PathGeometry]
    ) -> Obstacles:
        routes = tuple(paths)
        # Allow a little breathing room at bends and arrowheads.
        vertices = tuple(
            OrientedBounds(Bounds(p.x - pt(4), p.y - pt(4), pt(8), pt(8)))
            for route in routes
            for p in route.points
        )
        segments = tuple(
            (a, b) for route in routes for a, b in zip(route.points, route.points[1:])
        )
        return cls(tuple(dict.fromkeys(boxes)), segments, vertices)

    def score(self, region: OrientedBounds) -> Interference:
        return Interference(
            sum(region.overlap_area(b) for b in self.boxes),
            sum(region.interval(a, b) is not None for a, b in self.segments),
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
    scored = ((obstacles.score(c.region), c) for c in candidates)
    cost, best = min(scored, key=lambda pair: (pair[0], pair[1].preference))
    if strict and not cost.clear:
        raise ValueError(f"No clear placement for {description}")
    return LabelPosition(
        best.region.box.center, best.region.angle, None if cost.clear else cost
    )

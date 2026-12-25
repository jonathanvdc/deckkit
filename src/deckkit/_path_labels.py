"""Measured annotation placement on directed paths."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from math import atan2, degrees
from typing import Literal, Union

from .drawables import Bounds
from .geometry import (
    PathGeometry,
    PathSample,
    Point,
    SegmentSelector,
    Vector,
    projected_extent,
    rotated_size,
)
from .units import Length, pt, require_length

PathSide = Literal[
    "above", "below", "left", "right", "positive_normal", "negative_normal"
]
_DIRECTIONS = {
    "above": Vector(0, -1),
    "below": Vector(0, 1),
    "left": Vector(-1, 0),
    "right": Vector(1, 0),
}


@dataclass(frozen=True)
class BesidePath:
    """Separate a label's measured boundary from a point on a route."""

    side: PathSide | Literal["auto"] = "above"
    gap: Length = pt(4)
    preferred_side: PathSide | None = None
    allow_sliding: bool = False
    fallback: Literal["best", "error"] = "best"

    def __post_init__(self) -> None:
        _validate_side(self.side, self.gap, allow_auto=True)
        if self.preferred_side is not None:
            _validate_side(self.preferred_side, self.gap)
        if not isinstance(self.allow_sliding, bool):
            raise TypeError("allow_sliding must be a boolean")
        if self.fallback not in ("best", "error"):
            raise ValueError("Unknown automatic label fallback")
        if self.side != "auto" and (
            self.preferred_side or self.allow_sliding or self.fallback != "best"
        ):
            raise ValueError("Automatic label options require side='auto'")


def _validate_side(side: str, gap: Length, *, allow_auto: bool = False) -> None:
    require_length(gap)
    if gap < pt(0):
        raise ValueError("Path label gap must be nonnegative")
    if side not in (*_DIRECTIONS, "positive_normal", "negative_normal") and not (
        allow_auto and side == "auto"
    ):
        raise ValueError(f"Unknown path label side {side!r}")


@dataclass(frozen=True)
class InlinePath:
    """Interrupt the connector around the measured content, without a fill."""

    padding: Length = pt(4)

    def __post_init__(self) -> None:
        require_length(self.padding)
        if self.padding < pt(0):
            raise ValueError("InlinePath padding must be nonnegative")


PathPlacement = Union[BesidePath, InlinePath]


def automatic(policy: PathPlacement | None) -> bool:
    return isinstance(policy, BesidePath) and policy.side == "auto"


def tangent_angle(sample: PathSample) -> float:
    """Keep text upright when the connector reverses."""
    return (degrees(atan2(sample.tangent.y, sample.tangent.x)) + 90) % 180 - 90


def beside_center(
    sample: PathSample, width: Length, height: Length, policy: BesidePath, angle: float
) -> Point:
    if policy.side == "positive_normal":
        direction = sample.normal
    elif policy.side == "negative_normal":
        direction = Vector(-sample.normal.x, -sample.normal.y)
    else:
        direction = _DIRECTIONS[policy.side]
    offset = projected_extent(width, height, direction, angle) + policy.gap
    return Point(
        sample.point.x + offset * direction.x, sample.point.y + offset * direction.y
    )


def label_center(
    policy: PathPlacement | None,
    rotate: bool,
    requested: PathSample,
    path: PathGeometry,
    segment: SegmentSelector | None,
    width: Length,
    height: Length,
    obstacles: Iterable[Bounds],
    routes: Iterable[PathGeometry],
) -> tuple[Point, float]:
    angle = tangent_angle(requested) if rotate else 0.0
    if policy is None or isinstance(policy, InlinePath):
        return requested.point, angle
    if policy.side != "auto":
        return beside_center(requested, width, height, policy, angle), angle
    samples = [requested]
    preferred: PathSide = policy.preferred_side or "above"
    if policy.allow_sliding:
        indices = (
            range(len(path.points) - 1) if segment is None else (requested.segment,)
        )
        samples.extend(
            path.sample(t, segment=i)
            for i in indices
            for t in (0.5, 0.25, 0.75, 0.125, 0.875)
        )
    boxes = tuple(dict.fromkeys(obstacles))
    routes = tuple(routes)
    # Allow a little breathing room at bends and arrowheads.
    vertices = tuple(
        Bounds(p.x - pt(4), p.y - pt(4), pt(8), pt(8))
        for route in routes
        for p in route.points
    )
    lines = [(a, b) for route in routes for a, b in zip(route.points, route.points[1:])]

    def score(candidate: _Candidate) -> tuple[float, ...]:
        box = candidate.bounds
        overlap = sum(box.overlap_area(b) for b in boxes)
        crossings = sum(box.clip_interval(a, b) is not None for a, b in lines)
        proximity = sum(box.overlap_area(v) for v in vertices)
        travel = (
            abs((candidate.distance - requested.distance).points)
            + candidate.extra_gap.points
        )
        return (
            overlap,
            crossings,
            proximity,
            travel,
            float(candidate.side != preferred),
        )

    # Keep tie breaks stable across builds and surface unresolvable overlaps on demand.
    best = min(
        _candidates(samples, rotate, width, height, policy.gap, preferred), key=score
    )
    if policy.fallback == "error" and any(score(best)[:3]):
        raise ValueError("No clear placement for automatic path label")
    return best.bounds.center, best.angle


@dataclass(frozen=True)
class _Candidate:
    bounds: Bounds
    angle: float
    distance: Length
    side: PathSide
    extra_gap: Length


def _candidates(
    samples: Iterable[PathSample],
    rotate: bool,
    width: Length,
    height: Length,
    clearance: Length,
    preferred: PathSide,
) -> Iterable[_Candidate]:
    for sample in samples:
        angle = tangent_angle(sample) if rotate else 0.0
        w, h = rotated_size(width, height, angle)
        sides: tuple[PathSide, ...] = (
            preferred,
            "above",
            "below",
            "left",
            "right",
            "positive_normal",
            "negative_normal",
        )
        normal = sample.normal
        extent = projected_extent(width, height, normal, angle)
        # Try a second lane on each normal for crowded fixed anchors.
        lanes = [(side, clearance) for side in dict.fromkeys(sides)]
        normals: tuple[PathSide, ...] = ("negative_normal", "positive_normal")
        lanes.extend((side, clearance * 2 + extent * 2) for side in normals)
        for side, gap in lanes:
            center = beside_center(sample, width, height, BesidePath(side, gap), angle)
            separation = (center.x - sample.point.x) * normal.x + (
                center.y - sample.point.y
            ) * normal.y
            if abs(separation.points) + 1e-8 < (extent + clearance).points:
                continue
            box = Bounds(center.x - w / 2, center.y - h / 2, w, h)
            yield _Candidate(box, angle, sample.distance, side, gap - clearance)

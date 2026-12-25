"""Measured annotation placement on directed paths."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from math import atan2, cos, degrees, radians, sin
from typing import Literal, Union

from .drawables import Bounds
from .geometry import PathGeometry, PathSample, Point, SegmentSelector, Vector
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

    def __post_init__(self) -> None:
        _validate_side(self.side, self.gap, allow_auto=True)


def _validate_side(side: str, gap: Length, *, allow_auto: bool = False) -> None:
    require_length(gap)
    if gap < pt(0):
        raise ValueError("Path label gap must be nonnegative")
    if side not in (*_DIRECTIONS, "positive_normal", "negative_normal") and not (
        allow_auto and side == "auto"
    ):
        raise ValueError(f"Unknown path label side {side!r}")


@dataclass(frozen=True)
class AutoPathLabel:
    """Try alternative sides and distances, favoring the requested sample."""

    gap: Length = pt(4)
    preferred_side: PathSide = "above"

    def __post_init__(self) -> None:
        _validate_side(self.preferred_side, self.gap)


@dataclass(frozen=True)
class InlinePath:
    """Interrupt the connector around the measured content, without a fill."""

    padding: Length = pt(4)

    def __post_init__(self) -> None:
        require_length(self.padding)
        if self.padding < pt(0):
            raise ValueError("InlinePath padding must be nonnegative")


PathPlacement = Union[BesidePath, AutoPathLabel, InlinePath]


def automatic(policy: PathPlacement | None) -> bool:
    return isinstance(policy, AutoPathLabel) or (
        isinstance(policy, BesidePath) and policy.side == "auto"
    )


def tangent_angle(sample: PathSample) -> float:
    """Keep text upright when the connector reverses."""
    return (degrees(atan2(sample.tangent.y, sample.tangent.x)) + 90) % 180 - 90


def rotate_point(point: Point, center: Point, angle: float) -> Point:
    c, s = cos(radians(angle)), sin(radians(angle))
    dx, dy = point.x - center.x, point.y - center.y
    return Point(center.x + dx * c - dy * s, center.y + dx * s + dy * c)


def rotated_size(width: Length, height: Length, angle: float) -> tuple[Length, Length]:
    if angle == -90:
        return height, width
    c, s = abs(cos(radians(angle))), abs(sin(radians(angle)))
    return width * c + height * s, height * c + width * s


def _extent(width: Length, height: Length, direction: Vector, angle: float) -> Length:
    c, s = cos(radians(angle)), sin(radians(angle))
    return (
        width * abs(direction.x * c + direction.y * s)
        + height * abs(direction.y * c - direction.x * s)
    ) / 2


def beside_center(
    sample: PathSample, width: Length, height: Length, policy: BesidePath, angle: float
) -> Point:
    if policy.side == "positive_normal":
        direction = sample.normal
    elif policy.side == "negative_normal":
        direction = Vector(-sample.normal.x, -sample.normal.y)
    else:
        direction = _DIRECTIONS[policy.side]
    offset = _extent(width, height, direction, angle) + policy.gap
    return Point(
        sample.point.x + offset * direction.x, sample.point.y + offset * direction.y
    )


def clip_interval(a: Point, b: Point, box: Bounds) -> tuple[float, float] | None:
    """Fractions of segment AB inside the box, clipped on both axes."""
    lo, hi = 0.0, 1.0
    for start, end, near, size in (
        (a.x, b.x, box.x, box.width),
        (a.y, b.y, box.y, box.height),
    ):
        delta = end - start
        if not delta.points:
            if not near <= start <= near + size:
                return None
            continue
        t0, t1 = (near - start) / delta, (near + size - start) / delta
        lo, hi = max(lo, min(t0, t1)), min(hi, max(t0, t1))
        if lo >= hi:
            return None
    return lo, hi


def _overlap(a: Bounds, b: Bounds) -> float:
    w = min(a.x + a.width, b.x + b.width) - max(a.x, b.x)
    h = min(a.y + a.height, b.y + b.height) - max(a.y, b.y)
    return max(0.0, w.points) * max(0.0, h.points)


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
    if isinstance(policy, BesidePath) and policy.side != "auto":
        return beside_center(requested, width, height, policy, angle), angle
    samples = [requested]
    preferred: PathSide = "above"
    if isinstance(policy, AutoPathLabel):
        preferred = policy.preferred_side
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

    # Distance along the path breaks ties between collision-free alternatives.
    # Stable candidate order keeps unchanged diagrams identical across builds.
    def candidates() -> Iterable[tuple[tuple[float, ...], tuple[Point, float]]]:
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
            extent = _extent(width, height, normal, angle)
            # Try a second lane on each normal for crowded fixed anchors.
            lanes = [(side, policy.gap) for side in dict.fromkeys(sides)]
            normals: tuple[PathSide, ...] = ("negative_normal", "positive_normal")
            lanes.extend((side, policy.gap * 2 + extent * 2) for side in normals)
            for side, gap in lanes:
                center = beside_center(
                    sample, width, height, BesidePath(side, gap), angle
                )
                separation = (center.x - sample.point.x) * normal.x + (
                    center.y - sample.point.y
                ) * normal.y
                if abs(separation.points) + 1e-8 < (extent + policy.gap).points:
                    continue
                box = Bounds(center.x - w / 2, center.y - h / 2, w, h)
                overlap = sum(_overlap(box, b) for b in boxes)
                crossings = sum(clip_interval(a, b, box) is not None for a, b in lines)
                travel = (
                    abs((sample.distance - requested.distance).points)
                    + (gap - policy.gap).points
                )
                proximity = sum(_overlap(box, v) for v in vertices)
                yield (
                    (overlap, crossings, proximity, travel, float(side != preferred)),
                    (center, angle),
                )

    return min(candidates(), key=lambda pair: pair[0])[1]


@dataclass(frozen=True)
class Cutout:
    box: Bounds
    angle: float

    def interval(self, a: Point, b: Point) -> tuple[float, float] | None:
        if self.angle:
            center = Point(
                self.box.x + self.box.width / 2, self.box.y + self.box.height / 2
            )
            a, b = (
                rotate_point(a, center, -self.angle),
                rotate_point(b, center, -self.angle),
            )
        return clip_interval(a, b, self.box)


def visible_pieces(
    path: PathGeometry, cutouts: tuple[Cutout, ...]
) -> tuple[tuple[Point, ...], ...]:
    """Subtract the union of label rectangles and join uninterrupted bends."""
    runs: list[list[Point]] = []
    for a, b in zip(path.points, path.points[1:]):
        holes = sorted(
            interval for box in cutouts if (interval := box.interval(a, b)) is not None
        )
        cursor = 0.0
        for start, end in [*holes, (1.0, 1.0)]:
            if start > cursor:
                first = _interpolate(a, b, cursor)
                last = _interpolate(a, b, start)
                if runs and runs[-1][-1] == first:
                    runs[-1].append(last)
                else:
                    runs.append([first, last])
            cursor = max(cursor, end)
    return tuple(tuple(run) for run in runs)


def _interpolate(a: Point, b: Point, t: float) -> Point:
    if t == 0:
        return a
    if t == 1:
        return b
    return Point(a.x + (b.x - a.x) * t, a.y + (b.y - a.y) * t)

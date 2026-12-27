"""Measured annotation placement on directed paths."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from math import atan2, degrees
from typing import Literal, Union

from ._label_placement import Candidate, LabelPosition, Obstacles, choose_position
from .geometry import (
    Bounds,
    OrientedBounds,
    PathGeometry,
    PathSample,
    Point,
    SegmentSelector,
    Vector,
    projected_extent,
)
from .units import Length, pt, require_length

PathSide = Literal["above", "below", "left", "right", "right_of_path", "left_of_path"]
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
    if side not in (*_DIRECTIONS, "right_of_path", "left_of_path") and not (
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


def _beside(
    sample: PathSample,
    width: Length,
    height: Length,
    side: PathSide,
    gap: Length,
    angle: float,
) -> tuple[Point, Length]:
    if side == "right_of_path":
        direction = sample.normal
    elif side == "left_of_path":
        direction = Vector(-sample.normal.x, -sample.normal.y)
    else:
        direction = _DIRECTIONS[side]
    offset = projected_extent(width, height, direction, angle) + gap
    return Point(
        sample.point.x + offset * direction.x, sample.point.y + offset * direction.y
    ), offset


def path_position(
    policy: PathPlacement | None,
    rotate: bool,
    requested: PathSample,
    path: PathGeometry,
    segment: SegmentSelector | None,
    width: Length,
    height: Length,
    obstacles: Obstacles | None,
) -> LabelPosition:
    angle = tangent_angle(requested) if rotate else 0.0
    if policy is None or isinstance(policy, InlinePath):
        return LabelPosition(requested.point, angle)
    if policy.side != "auto":
        center, _ = _beside(requested, width, height, policy.side, policy.gap, angle)
        return LabelPosition(center, angle)
    assert obstacles is not None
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
    return choose_position(
        _candidates(
            samples,
            rotate,
            width,
            height,
            policy.gap,
            preferred,
            requested,
            policy.preferred_side is not None,
        ),
        obstacles,
        strict=policy.fallback == "error",
        description="automatic path label",
    )


def _candidates(
    samples: Iterable[PathSample],
    rotate: bool,
    width: Length,
    height: Length,
    clearance: Length,
    preferred: PathSide,
    requested: PathSample,
    prefer_side: bool,
) -> Iterable[Candidate]:
    for sample in samples:
        angle = tangent_angle(sample) if rotate else 0.0
        sides: tuple[PathSide, ...] = (
            preferred,
            "above",
            "below",
            "left",
            "right",
            "right_of_path",
            "left_of_path",
        )
        normal = sample.normal
        extent = projected_extent(width, height, normal, angle)
        # Try a second lane on each normal for crowded fixed anchors.
        lanes = [(side, clearance) for side in dict.fromkeys(sides)]
        normals: tuple[PathSide, ...] = ("left_of_path", "right_of_path")
        lanes.extend((side, clearance * 2 + extent * 2) for side in normals)
        for side, gap in lanes:
            center, offset = _beside(sample, width, height, side, gap, angle)
            separation = (center.x - sample.point.x) * normal.x + (
                center.y - sample.point.y
            ) * normal.y
            if abs(separation.points) + 1e-8 < (extent + clearance).points:
                continue
            box = Bounds(center.x - width / 2, center.y - height / 2, width, height)
            travel = (
                abs((sample.distance - requested.distance).points)
                + (gap - clearance).points
            )
            yield Candidate(
                OrientedBounds(box, angle),
                (travel, float(prefer_side and side != preferred), offset.points),
            )

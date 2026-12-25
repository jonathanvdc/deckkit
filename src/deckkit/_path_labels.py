"""Measured annotation placement on directed paths."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from .geometry import PathSample, Point, Vector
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

    side: PathSide = "above"
    gap: Length = pt(4)

    def __post_init__(self) -> None:
        require_length(self.gap)
        if self.gap < pt(0):
            raise ValueError("BesidePath gap must be nonnegative")
        if self.side not in (*_DIRECTIONS, "positive_normal", "negative_normal"):
            raise ValueError(f"Unknown path label side {self.side!r}")


def beside_center(
    sample: PathSample, width: Length, height: Length, policy: BesidePath
) -> Point:
    if policy.side == "positive_normal":
        direction = sample.normal
    elif policy.side == "negative_normal":
        direction = Vector(-sample.normal.x, -sample.normal.y)
    else:
        direction = _DIRECTIONS[policy.side]
    # Project the entire rectangle on the separation direction.
    extent = (width * abs(direction.x) + height * abs(direction.y)) / 2
    offset = extent + policy.gap
    return Point(
        sample.point.x + offset * direction.x, sample.point.y + offset * direction.y
    )

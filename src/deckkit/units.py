"""Physical lengths in points (72 per inch) and fractional column widths."""

from __future__ import annotations

from dataclasses import dataclass
from math import isfinite
from typing import overload


@dataclass(frozen=True, order=True)
class Length:
    points: float

    def __post_init__(self) -> None:
        if isinstance(self.points, bool) or not isinstance(self.points, (int, float)):
            raise TypeError("Length requires a numeric point value")
        if not isfinite(self.points):
            raise ValueError("Lengths must be finite")
        object.__setattr__(self, "points", float(self.points))

    def __add__(self, other: Length) -> Length:
        if not isinstance(other, Length):
            return NotImplemented
        return Length(self.points + other.points)

    def __sub__(self, other: Length) -> Length:
        if not isinstance(other, Length):
            return NotImplemented
        return Length(self.points - other.points)

    def __mul__(self, factor: float) -> Length:
        if not isinstance(factor, (int, float)):
            return NotImplemented
        return Length(self.points * factor)

    def __rmul__(self, factor: float) -> Length:
        return self * factor

    @overload
    def __truediv__(self, other: Length) -> float: ...
    @overload
    def __truediv__(self, other: float) -> Length: ...

    def __truediv__(self, other: Length | float) -> Length | float:
        if isinstance(other, Length):
            return self.points / other.points
        if isinstance(other, (int, float)):
            return Length(self.points / other)
        return NotImplemented

    def interpolate(self, other: Length, t: float) -> Length:
        """Interpolate or extrapolate, preserving both endpoints exactly."""
        if t == 0:
            return self
        if t == 1:
            return other
        return self + (other - self) * t

    def __neg__(self) -> Length:
        return Length(-self.points)

    def __repr__(self) -> str:
        return f"pt({self.points:g})"


def pt(value: float) -> Length:
    return Length(value)


# Sizing, wrapping and inspection tolerate physical rounding. Keep Length
# equality and hashing exact for measurement keys.
POINT_TOLERANCE = pt(1e-6)


def exceeds(value: Length, limit: Length) -> bool:
    return value.points > limit.points + POINT_TOLERANCE.points


def matches(a: Length, b: Length) -> bool:
    return abs(a.points - b.points) <= POINT_TOLERANCE.points


def inch(value: float) -> Length:
    return Length(value * 72)


def cm(value: float) -> Length:
    return Length(value * 72 / 2.54)


@dataclass(frozen=True)
class FractionalWidth:
    """A share of the width available to fractional grid or table columns."""

    shares: float

    def __post_init__(self) -> None:
        require_positive(self.shares, "fr() share")


def fr(shares: float) -> FractionalWidth:
    """Divide remaining column space in proportion to the given shares."""
    return FractionalWidth(shares)


def require_length(value: Length) -> None:
    """Reject untyped callers' bare numbers at public geometry boundaries."""
    if not isinstance(value, Length):
        raise TypeError("Expected Length; use pt(...), inch(...), or cm(...)")


def require_nonnegative(value: float, name: str) -> None:
    _require_scalar(value, name, allow_zero=True)


def require_positive(value: float, name: str) -> None:
    _require_scalar(value, name, allow_zero=False)


def _require_scalar(value: float, name: str, *, allow_zero: bool) -> None:
    """Validate a finite scalar before layout or scheduling."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise TypeError(f"{name} must be numeric")
    if not isfinite(value) or value < 0 or (value == 0 and not allow_zero):
        sign = "nonnegative" if allow_zero else "positive"
        raise ValueError(f"{name} must be a {sign} finite number")

"""Physical tolerance for layout decisions. Numeric cache keys stay exact."""

from ..units import Length, pt

TOLERANCE = pt(1e-6)


def exceeds(value: Length, limit: Length) -> bool:
    return value.points > limit.points + TOLERANCE.points


def matches(a: Length, b: Length) -> bool:
    return abs(a.points - b.points) <= TOLERANCE.points

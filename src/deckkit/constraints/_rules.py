"""Vocabulary for measured edge, point and axis constraints."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
from typing import ClassVar

from .._keys import Key, key_name
from ..geometry import RelativePoint
from ..units import Length, pt, require_length
from ._model import Axis, Relation, Strength, Term


@dataclass(frozen=True)
class Pin:
    """Set one or both coordinates of a relative point."""

    key: Key
    x: Length | None = None
    y: Length | None = None
    anchor: RelativePoint = RelativePoint.center
    strength: Strength = "required"

    def __post_init__(self) -> None:
        if self.x is None and self.y is None:
            raise ValueError("Pin needs an x or y coordinate")
        if not isinstance(self.anchor, RelativePoint):
            raise TypeError("Pin anchor must be a RelativePoint")
        for value in (self.x, self.y):
            if value is not None:
                require_length(value)

    def relations(self) -> Iterator[Relation]:
        if self.x is not None:
            yield Relation(
                "x",
                (Term(self.key, at=self.anchor.x),),
                value=self.x,
                strength=self.strength,
            )
        if self.y is not None:
            yield Relation(
                "y",
                (Term(self.key, at=self.anchor.y),),
                value=self.y,
                strength=self.strength,
            )


@dataclass(frozen=True)
class _After:
    key: Key
    reference: Key
    gap: Length = pt(0)
    minimum: bool = False
    strength: Strength = "required"
    axis: ClassVar[Axis]

    def __post_init__(self) -> None:
        require_length(self.gap)
        if not isinstance(self.minimum, bool):
            raise TypeError("minimum must be a boolean")
        if str(self.key) == str(self.reference):
            raise ValueError("A gap requires distinct targets")

    def relations(self) -> Iterator[Relation]:
        yield Relation(
            self.axis,
            (Term(self.key, at=0), Term(self.reference, -1, at=1)),
            ">=" if self.minimum else "==",
            self.gap,
            self.strength,
        )


@dataclass(frozen=True, init=False)
class RightOf(_After):
    """Place the left edge after the reference's right edge."""

    axis: ClassVar[Axis] = "x"


@dataclass(frozen=True, init=False)
class Below(_After):
    """Place the top edge after the reference's bottom edge."""

    axis: ClassVar[Axis] = "y"


def _group(first: Key, second: Key, others: tuple[Key, ...]) -> tuple[str, ...]:
    keys = tuple(key_name(key, "layout") for key in (first, second, *others))
    if len(set(keys)) != len(keys):
        raise ValueError("A position group needs distinct keys")
    return keys


@dataclass(frozen=True, init=False)
class _Alignment:
    keys: tuple[str, ...]
    at: float
    strength: Strength
    axis: ClassVar[Axis]

    def __init__(
        self,
        first: Key,
        second: Key,
        *others: Key,
        at: float = 0.5,
        strength: Strength = "required",
    ):
        if not 0 <= at <= 1:
            raise ValueError("Alignment fraction must be between zero and one")
        object.__setattr__(self, "keys", _group(first, second, others))
        object.__setattr__(self, "at", at)
        object.__setattr__(self, "strength", strength)

    def relations(self) -> Iterator[Relation]:
        first = Term(self.keys[0], -1, self.at)
        for key in self.keys[1:]:
            yield Relation(
                self.axis, (Term(key, at=self.at), first), strength=self.strength
            )


@dataclass(frozen=True, init=False)
class AlignX(_Alignment):
    """Share an x coordinate. Use at=0 for left edges or at=1 for right edges."""

    axis: ClassVar[Axis] = "x"


@dataclass(frozen=True, init=False)
class AlignY(_Alignment):
    """Share a y coordinate. Use at=0 for tops or at=1 for bottoms."""

    axis: ClassVar[Axis] = "y"


@dataclass(frozen=True)
class Between:
    """Locate a center at a fraction between two other centers along an axis."""

    key: Key
    start: Key
    end: Key
    axis: Axis
    fraction: float = 0.5
    strength: Strength = "required"

    def __post_init__(self) -> None:
        if not 0 < self.fraction < 1:
            raise ValueError("Between needs a fraction strictly between 0 and 1")
        _group(self.key, self.start, (self.end,))

    def relations(self) -> Iterator[Relation]:
        yield Relation(
            self.axis,
            (
                Term(self.key),
                Term(self.start, self.fraction - 1),
                Term(self.end, -self.fraction),
            ),
            strength=self.strength,
        )


@dataclass(frozen=True, init=False)
class _Distribution:
    keys: tuple[str, ...]
    gap: Length | None
    minimum_gap: Length
    strength: Strength
    axis: ClassVar[Axis]

    def __init__(
        self,
        first: Key,
        second: Key,
        *others: Key,
        gap: Length | None = None,
        minimum_gap: Length = pt(0),
        strength: Strength = "required",
    ):
        require_length(minimum_gap)
        if minimum_gap < pt(0):
            raise ValueError("Minimum gap must be nonnegative")
        if gap is not None:
            require_length(gap)
            if gap < minimum_gap:
                raise ValueError("Gap cannot be smaller than the minimum gap")
        object.__setattr__(self, "keys", _group(first, second, others))
        object.__setattr__(self, "gap", gap)
        object.__setattr__(self, "minimum_gap", minimum_gap)
        object.__setattr__(self, "strength", strength)

    def relations(self) -> Iterator[Relation]:
        for i, (left, right) in enumerate(zip(self.keys, self.keys[1:])):
            gap = (Term(right, at=0), Term(left, -1, at=1))
            if self.gap is not None:
                yield Relation(self.axis, gap, "==", self.gap, self.strength)
                continue
            yield Relation(self.axis, gap, ">=", self.minimum_gap, self.strength)
            if i:
                previous = (Term(left, -1, at=0), Term(self.keys[i - 1], at=1))
                yield Relation(self.axis, (*gap, *previous), strength=self.strength)


@dataclass(frozen=True, init=False)
class DistributeX(_Distribution):
    """Equal horizontal gaps between adjacent edges, optionally fixed."""

    axis: ClassVar[Axis] = "x"


@dataclass(frozen=True, init=False)
class DistributeY(_Distribution):
    """Equal vertical gaps between adjacent edges, optionally fixed."""

    axis: ClassVar[Axis] = "y"

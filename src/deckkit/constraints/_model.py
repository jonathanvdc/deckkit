"""Linear relationships between positions on measured boxes."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from math import isclose, isfinite
from typing import Literal, Protocol

from .._keys import Key, key_name
from ..units import Length, pt, require_length

Axis = Literal["x", "y"]
Strength = Literal["required", "strong", "medium", "weak"]
Comparison = Literal["==", "<=", ">="]


def _check_weight(value: float) -> None:
    magnitude = abs(value)
    if not isfinite(value) or (magnitude < 1e-7 and not isclose(magnitude, 1e-7)):
        raise ValueError(
            "A term requires a nonzero finite weight of magnitude at least 1e-7"
        )


@dataclass(frozen=True)
class Term:
    """One weighted point along an axis, from the near (0) to far (1) edge."""

    key: Key
    coefficient: float = 1
    at: float = 0.5

    def __post_init__(self) -> None:
        object.__setattr__(self, "key", key_name(self.key, "layout"))
        _check_weight(self.coefficient)
        if not isfinite(self.at):
            raise ValueError("Term anchor must be finite")


@dataclass(frozen=True)
class Relation:
    """Compare a linear combination of coordinates to a length."""

    axis: Axis
    terms: tuple[Term, ...]
    op: Comparison = "=="
    value: Length = pt(0)
    strength: Strength = "required"
    label: str | None = None

    def __post_init__(self) -> None:
        require_length(self.value)
        if self.label is not None and (
            not isinstance(self.label, str) or not self.label.strip()
        ):
            raise ValueError("A relation label must be a nonempty string")
        object.__setattr__(self, "terms", tuple(self.terms))
        if not self.terms or not all(isinstance(t, Term) for t in self.terms):
            raise ValueError("A relation needs one or more terms")
        if self.axis not in ("x", "y") or self.op not in ("==", "<=", ">="):
            raise ValueError("Unknown axis or comparison")
        if self.strength not in ("required", "strong", "medium", "weak"):
            raise ValueError(f"Unknown constraint strength {self.strength!r}")
        # Keep value semantics for comparison, solver lookups and diagnostics
        # even when the author supplies a string-backed enum or subclass.
        for name, value in (
            ("axis", self.axis),
            ("op", self.op),
            ("strength", self.strength),
            ("label", self.label),
        ):
            if value is not None and type(value) is not str:
                object.__setattr__(self, name, str.__str__(value))

    def relations(self) -> tuple[Relation, ...]:
        return (self,)


class PositionConstraint(Protocol):
    """A declaration can contribute one or many independent relations."""

    def relations(self) -> Iterable[Relation]: ...


def _is_position_constraint(value: object) -> bool:
    """Check a declaration without consuming a single-use relations iterable."""
    return callable(getattr(value, "relations", None))

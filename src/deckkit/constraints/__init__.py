"""Declare spatial relationships between measured views."""

from ._model import Axis, PositionConstraint, Relation, Strength, Term
from ._rules import AlignX, AlignY, Below, Between, Pin, RightOf
from ._solver import (
    PositionConflict,
    PositionSolution,
    PreferenceViolation,
    solve_positions,
)

__all__ = [
    "AlignX",
    "AlignY",
    "Axis",
    "Below",
    "Between",
    "Pin",
    "PositionConflict",
    "PositionConstraint",
    "PositionSolution",
    "PreferenceViolation",
    "Relation",
    "RightOf",
    "Strength",
    "Term",
    "solve_positions",
]

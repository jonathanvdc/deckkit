"""Declare spatial relationships between measured views."""

from ._model import Axis, PositionConstraint, Relation, Strength, Term
from ._model import _is_position_constraint as _is_position_constraint
from ._rules import (
    AlignX,
    AlignY,
    Below,
    Between,
    DistributeX,
    DistributeY,
    Pin,
    RightOf,
)
from ._solver import (
    PositionConflict,
    PositionProblem,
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
    "DistributeX",
    "DistributeY",
    "Pin",
    "PositionConflict",
    "PositionConstraint",
    "PositionProblem",
    "PositionSolution",
    "PreferenceViolation",
    "Relation",
    "RightOf",
    "Strength",
    "Term",
    "solve_positions",
]

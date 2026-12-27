"""Adapt measured center coordinates to the Cassowary solver."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from math import fsum
from types import MappingProxyType

import kiwisolver as kiwi

from .._keys import K, keyed
from ..geometry import Bounds, Point
from ..units import POINT_TOLERANCE, Length, pt, require_length
from ._model import Axis, PositionConstraint, Relation, _check_weight


@dataclass(frozen=True)
class PreferenceViolation:
    constraint: PositionConstraint
    relation: Relation
    error: Length

    def __post_init__(self) -> None:
        require_length(self.error)
        if self.relation.strength == "required":
            raise ValueError("A required relation cannot be relaxed")
        if self.error <= pt(0):
            raise ValueError("A preference violation requires a positive error")


@dataclass(frozen=True)
class PositionSolution:
    centers: Mapping[str, Point]
    unmet: tuple[PreferenceViolation, ...]

    @property
    def penalty(self) -> float:
        """Weighted preference error for comparing feasible placements."""
        weights = {
            "weak": kiwi.strength.weak,
            "medium": kiwi.strength.medium,
            "strong": kiwi.strength.strong,
        }
        return fsum(i.error.points * weights[i.relation.strength] for i in self.unmet)


class PositionConflict(ValueError):
    """A minimal conflicting set of authored required constraints."""

    def __init__(self, constraints: tuple[PositionConstraint, ...]):
        self.constraints = constraints
        super().__init__(
            "Incompatible position constraints: " + ", ".join(map(repr, constraints))
        )


@dataclass(frozen=True)
class _Clause:
    index: int
    relation: Relation
    compiled: kiwi.Constraint


def _conflict(
    clauses: list[_Clause], rules: tuple[PositionConstraint, ...]
) -> PositionConflict:
    # Only do the extra solves on the error path. Minimize by declaration
    # so a distribution spanning many boxes is reported as a single rule.
    required = [c for c in clauses if c.relation.strength == "required"]
    indices = dict.fromkeys(c.index for c in required)
    for candidate in tuple(indices):
        solver = kiwi.Solver()
        try:
            for clause in required:
                if clause.index in indices and clause.index != candidate:
                    solver.addConstraint(clause.compiled)
        except kiwi.UnsatisfiableConstraint:
            del indices[candidate]
    return PositionConflict(tuple(rules[i] for i in indices))


@dataclass(frozen=True)
class _Box:
    x: kiwi.Variable
    y: kiwi.Variable
    width: Length
    height: Length

    def coordinate(self, axis: Axis) -> tuple[kiwi.Variable, Length]:
        return (self.x, self.width) if axis == "x" else (self.y, self.height)


def _compile(relation: Relation, boxes: Mapping[str, _Box]) -> kiwi.Constraint:
    weights: dict[str, list[float]] = {}
    constants = [-relation.value.points]
    for term in relation.terms:
        key = str(term.key)
        if key not in boxes:
            raise ValueError(f"Unknown position target {key!r} in {relation!r}")
        _, size = boxes[key].coordinate(relation.axis)
        weights.setdefault(key, []).append(term.coefficient)
        constants.append((term.at - 0.5) * size.points * term.coefficient)
    terms = []
    for key, coefficients in weights.items():
        weight = fsum(coefficients)
        if weight:
            _check_weight(weight)
            variable, _ = boxes[key].coordinate(relation.axis)
            terms.append(kiwi.Term(variable, weight))
    constant = fsum(constants)
    return kiwi.Constraint(
        kiwi.Expression(terms, constant), relation.op, relation.strength
    )


def solve_positions(
    bounds: Mapping[K, Bounds], constraints: Iterable[PositionConstraint]
) -> PositionSolution:
    """Place measured boxes in a shared coordinate system, returning their centers.

    Width and height are fixed. The input x and y are weak tie breakers for
    underdetermined axes. All authored preferences have higher strength.
    """
    return PositionProblem(bounds, constraints).solve()


class PositionProblem:
    """A measured system reusable with different additional constraints.

    Expand each common declaration once. Each trial has an independent
    solver and starts with the same measured suggestions.
    """

    def __init__(
        self, bounds: Mapping[K, Bounds], constraints: Iterable[PositionConstraint]
    ):
        self._sizes = keyed(bounds, "layout")
        self._rules = tuple((rule, tuple(rule.relations())) for rule in constraints)

    def solve(self, additional: Iterable[PositionConstraint] = ()) -> PositionSolution:
        """Return a solution, explaining incompatible required declarations."""
        result = self._solve(additional, explain=True)
        assert result is not None
        return result

    def try_solve(
        self, additional: Iterable[PositionConstraint] = ()
    ) -> PositionSolution | None:
        """Return None on a conflict without the cost of minimizing its cause."""
        return self._solve(additional, explain=False)

    def _solve(
        self, additional: Iterable[PositionConstraint], *, explain: bool
    ) -> PositionSolution | None:
        sizes = self._sizes
        solver = kiwi.Solver()
        boxes = {
            k: _Box(kiwi.Variable(k + ".x"), kiwi.Variable(k + ".y"), b.width, b.height)
            for k, b in sizes.items()
        }
        clauses: list[_Clause] = []
        pairs = (
            *self._rules,
            *((rule, tuple(rule.relations())) for rule in additional),
        )
        rules = tuple(rule for rule, _ in pairs)
        for i, (_, relations) in enumerate(pairs):
            # Minimize conflicts by complete declaration. A later clause of
            # this same rule may make an earlier reported rule redundant.
            group = [_Clause(i, rel, _compile(rel, boxes)) for rel in relations]
            clauses.extend(group)
            try:
                for item in group:
                    solver.addConstraint(item.compiled)
            except kiwi.UnsatisfiableConstraint:
                if not explain:
                    return None
                raise _conflict(clauses, rules) from None
        return _finish(solver, boxes, sizes, clauses, rules)


def _finish(
    solver: kiwi.Solver,
    boxes: Mapping[str, _Box],
    sizes: Mapping[str, Bounds],
    clauses: list[_Clause],
    rules: tuple[PositionConstraint, ...],
) -> PositionSolution:
    # First optimize the author's preferences. Adding low-weight stays
    # can change that optimum in high-leverage systems. Compare the total
    # cost instead of freezing individual residuals as extra equalities,
    # which would discard valid ties and amplify floating-point error.
    def penalty() -> float:
        return fsum(
            c.compiled.strength() * abs(c.compiled.expression().value())
            for c in clauses
            if c.compiled.violated()
        )

    solver.updateVariables()
    optimum = penalty()
    involved = {
        t.variable().name()
        for clause in clauses
        for t in clause.compiled.expression().terms()
    }
    stays = []
    for key, box in boxes.items():
        origin = sizes[key].center
        for var, value in ((box.x, origin.x), (box.y, origin.y)):
            if var.name() in involved:
                stays.append(var == value.points)
            else:
                solver.addConstraint(var == value.points)
    for weight in (1e-3, 1e-6):
        trial = [stay | weight for stay in stays]
        for stay in trial:
            solver.addConstraint(stay)
        solver.updateVariables()
        if penalty() <= optimum + POINT_TOLERANCE.points:
            break
        for stay in trial:
            solver.removeConstraint(stay)
        solver.updateVariables()
    centers = {k: Point(pt(b.x.value()), pt(b.y.value())) for k, b in boxes.items()}
    unmet = []
    for clause in clauses:
        if clause.compiled.violated():
            error = pt(abs(clause.compiled.expression().value()))
            if error > POINT_TOLERANCE:
                unmet.append(
                    PreferenceViolation(rules[clause.index], clause.relation, error)
                )
    return PositionSolution(MappingProxyType(centers), tuple(unmet))

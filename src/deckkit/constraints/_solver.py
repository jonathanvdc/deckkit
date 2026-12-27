"""Adapt measured center coordinates to the Cassowary solver."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from math import fsum, ulp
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

    penalty: float
    """Weighted preference error before filtering tiny diagnostic residuals."""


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

    def error(self) -> float:
        """Unsigned distance outside the permitted half-space or equality."""
        expr = self.compiled.expression()
        terms = [expr.constant(), *(t.value() for t in expr.terms())]
        value = fsum(terms)
        # Measure cancellation noise at this equation's scale *before*
        # strength weighting. Tiny but well-resolved errors still count.
        if abs(value) <= 4 * max(map(ulp, terms)):
            return 0.0
        if self.relation.op == ">=":
            return max(0.0, -value)
        if self.relation.op == "<=":
            return max(0.0, value)
        return abs(value)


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


@dataclass(frozen=True)
class _Equation:
    """A measured relation in center coordinates, independent of any solver trial."""

    source: Relation
    weights: tuple[tuple[str, float], ...]
    constant: float

    @classmethod
    def measure(cls, rule: Relation, boxes: Mapping[str, Bounds]) -> _Equation:
        coefficients: dict[str, list[float]] = {}
        constants = [-rule.value.points]
        for term in rule.terms:
            key = str(term.key)
            if key not in boxes:
                raise ValueError(f"Unknown position target {key!r} in {rule!r}")
            box = boxes[key]
            size = box.width if rule.axis == "x" else box.height
            coefficients.setdefault(key, []).append(term.coefficient)
            constants.append((term.at - 0.5) * size.points * term.coefficient)
        weights = []
        for key, values in coefficients.items():
            weight = fsum(values)
            if weight:
                _check_weight(weight)
                weights.append((key, weight))
        return cls(rule, tuple(weights), fsum(constants))

    def compile(self, boxes: Mapping[str, _Box]) -> kiwi.Constraint:
        rule = self.source
        terms = [
            kiwi.Term(boxes[k].x if rule.axis == "x" else boxes[k].y, weight)
            for k, weight in self.weights
        ]
        expression = kiwi.Expression(terms, self.constant)
        if rule.strength == "required":
            # Kiwi's feasibility tolerance is absolute. Scale small rows up,
            # and normalize equal weights without erasing small mixed terms.
            # Soft weights are part of the author's objective and stay intact.
            magnitudes = {abs(w) for _, w in self.weights}
            scale = (
                max(magnitudes)
                if magnitudes
                else max(abs(t.coefficient) for t in rule.terms)
            )
            if scale < 1 or (len(magnitudes) == 1 and scale > 1):
                expression = expression / scale
        return kiwi.Constraint(expression, rule.op, rule.strength)


def solve_positions(
    bounds: Mapping[K, Bounds], constraints: Iterable[PositionConstraint]
) -> PositionSolution:
    """Place measured boxes in a shared coordinate system, returning their centers.

    Width and height are fixed. The input x and y are weak tie breakers for
    underdetermined axes. All authored preferences have higher strength.
    """
    return PositionProblem(bounds, constraints).solve()


def _expanded(
    rules: Iterable[PositionConstraint], sizes: Mapping[str, Bounds]
) -> tuple[tuple[PositionConstraint, tuple[_Equation, ...]], ...]:
    return tuple(
        (rule, tuple(_Equation.measure(r, sizes) for r in rule.relations()))
        for rule in rules
    )


class PositionProblem:
    """A measured system reusable with different additional constraints.

    Expand each common declaration once. Each trial has an independent
    solver and starts with the same measured suggestions.
    """

    def __init__(
        self, bounds: Mapping[K, Bounds], constraints: Iterable[PositionConstraint]
    ):
        self._sizes = keyed(bounds, "layout")
        self._rules = _expanded(constraints, self._sizes)

    def relations_for(
        self, axis: Axis, *, required: bool | None = None
    ) -> tuple[Relation, ...]:
        """Common relations on one axis, in declaration order, without re-expansion."""
        if axis not in ("x", "y"):
            raise ValueError("Expected an x or y axis")
        return tuple(
            row.source
            for _, rows in self._rules
            for row in rows
            if row.source.axis == axis
            and (required is None or (row.source.strength == "required") == required)
        )

    def minimum_offsets(self, axis: Axis) -> Mapping[tuple[str, str], Length]:
        """Direct required lower bounds on center differences, indexed by (from, to).

        Normalize equivalent two-center comparisons, without inferring
        additional offsets along chains or from absolute pins.
        """
        if axis not in ("x", "y"):
            raise ValueError("Expected an x or y axis")
        offsets: dict[tuple[str, str], Length] = {}

        def require(a: str, b: str, value: Length) -> None:
            offsets[a, b] = max(value, offsets.get((a, b), value))

        for _, rows in self._rules:
            for row in rows:
                r = row.source
                if r.axis != axis or r.strength != "required" or len(row.weights) != 2:
                    continue
                (a, negative), (b, positive) = sorted(
                    row.weights, key=lambda item: item[1]
                )
                if negative != -positive:
                    continue
                distance = pt(-row.constant / positive)
                if r.op != "<=":
                    require(a, b, distance)
                if r.op != ">=":
                    require(b, a, -distance)
        return MappingProxyType(offsets)

    def targets(self, axis: Axis, *, required: bool | None = None) -> frozenset[str]:
        """Keys mentioned by common declarations on the requested axis."""
        return frozenset(
            str(t.key)
            for r in self.relations_for(axis, required=required)
            for t in r.terms
        )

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
            k: _Box(kiwi.Variable(k + ".x"), kiwi.Variable(k + ".y")) for k in sizes
        }
        pairs = (
            *self._rules,
            *_expanded(additional, sizes),
        )
        rules = tuple(rule for rule, _ in pairs)
        # Validate the whole trial before treating a conflict as recoverable.
        clauses = [
            _Clause(i, rel.source, rel.compile(boxes))
            for i, (_, relations) in enumerate(pairs)
            for rel in relations
        ]
        try:
            for item in clauses:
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
            c.compiled.strength() * c.error()
            for c in clauses
            if c.relation.strength != "required"
        )

    solver.updateVariables()
    baseline = [(c, c.error()) for c in clauses if c.relation.strength != "required"]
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

    def suggest(group: list[kiwi.Constraint]) -> None:
        # Lowering a secondary weight alone can still overwhelm a nearly
        # flat primary objective. If a batch cannot be applied safely,
        # retry its parts so an unrelated axis can still break a tie.
        for weight in (1e-3, 1e-6):
            trial = [stay | weight for stay in group]
            for stay in trial:
                solver.addConstraint(stay)
            solver.updateVariables()
            # Subtract each baseline residual before summing so unrelated
            # large unavoidable errors do not mask a small, real increase.
            delta = fsum(
                c.compiled.strength() * (c.error() - old) for c, old in baseline
            )
            if delta <= 1e-10:
                return
            for stay in trial:
                solver.removeConstraint(stay)
            solver.updateVariables()
        if len(group) > 1:
            middle = len(group) // 2
            suggest(group[:middle])
            suggest(group[middle:])

    suggest(stays)
    centers = {k: Point(pt(b.x.value()), pt(b.y.value())) for k, b in boxes.items()}
    unmet = []
    for clause in clauses:
        if clause.relation.strength != "required":
            error = pt(clause.error())
            if error > POINT_TOLERANCE:
                unmet.append(
                    PreferenceViolation(rules[clause.index], clause.relation, error)
                )
    return PositionSolution(MappingProxyType(centers), tuple(unmet), penalty())

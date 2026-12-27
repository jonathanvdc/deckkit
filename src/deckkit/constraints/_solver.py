"""Adapt measured center coordinates to the Cassowary solver."""

from __future__ import annotations

from collections.abc import Iterable, Iterator, Mapping
from dataclasses import dataclass
from functools import cached_property
from math import fsum, ulp
from types import MappingProxyType

import kiwisolver as kiwi

from .._keys import K, keyed
from ..geometry import Bounds, Point
from ..units import POINT_TOLERANCE, Length, pt, require_length
from ._model import Axis, PositionConstraint, Relation, _check_weight

# Align the post-solve check with Kiwi's feasibility threshold. The
# reporting tolerance for preferences would hide some required failures.
_FEASIBILITY_TOLERANCE = 1e-8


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
    measured: kiwi.Expression
    constant_ulp: float

    def error(self) -> float:
        """Unsigned distance outside the permitted half-space or equality."""
        expr = self.measured
        terms = [expr.constant(), *(t.value() for t in expr.terms())]
        value = fsum(terms)
        # Measure cancellation noise at this equation's scale *before*
        # strength weighting. Tiny but well-resolved errors still count.
        if abs(value) <= 4 * max(self.constant_ulp, *map(ulp, terms)):
            return 0.0
        if self.relation.op == ">=":
            return max(0.0, -value)
        if self.relation.op == "<=":
            return max(0.0, value)
        return abs(value)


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
    constant_ulp: float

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
        return cls(rule, tuple(weights), fsum(constants), max(map(ulp, constants)))

    def offsets(self) -> Iterator[tuple[str, str, Length]]:
        """Only exactly opposite weights give a translation-independent offset."""
        if len(self.weights) != 2:
            return
        (a, negative), (b, positive) = sorted(self.weights, key=lambda item: item[1])
        if negative != -positive:
            return
        distance = pt(-self.constant / positive)
        if self.source.op != "<=":
            yield a, b, distance
        if self.source.op != ">=":
            yield b, a, -distance

    @cached_property
    def scale(self) -> float:
        if self.source.strength != "required":
            return 1.0
        # Normalize common scales without reducing a smaller coefficient.
        # Cancelled rows still have units set by their original terms.
        weights = [abs(w) for _, w in self.weights] or [
            abs(t.coefficient) for t in self.source.terms
        ]
        if min(weights) > 1:
            return min(weights)
        return min(1.0, max(weights))

    def compile(
        self, index: int, boxes: Mapping[str, _Box], *, downscale: bool
    ) -> _Clause:
        rule = self.source
        terms = [
            kiwi.Term(boxes[k].x if rule.axis == "x" else boxes[k].y, weight)
            for k, weight in self.weights
        ]
        # Never weaken the residual test when rescaling a solver trial.
        # Expand small coefficients to the same precision as unit rows.
        measured = kiwi.Expression(terms, self.constant)
        if self.scale < 1:
            measured = measured / self.scale
        expression = measured / self.scale if downscale and self.scale > 1 else measured
        compiled = kiwi.Constraint(expression, rule.op, rule.strength)
        return _Clause(
            index, rule, compiled, measured, self.constant_ulp / min(1.0, self.scale)
        )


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

    def _rows_for(self, axis: Axis, required: bool | None) -> Iterator[_Equation]:
        if axis not in ("x", "y"):
            raise ValueError("Expected an x or y axis")
        for _, rows in self._rules:
            for row in rows:
                if row.source.axis == axis and (
                    required is None or (row.source.strength == "required") == required
                ):
                    yield row

    def relations_for(
        self, axis: Axis, *, required: bool | None = None
    ) -> tuple[Relation, ...]:
        """Common relations on one axis, in declaration order, without re-expansion."""
        return tuple(row.source for row in self._rows_for(axis, required))

    def minimum_offsets(self, axis: Axis) -> Mapping[tuple[str, str], Length]:
        """Direct required lower bounds on center differences, indexed by (from, to).

        Normalize equivalent two-center comparisons, without inferring
        additional offsets along chains or from absolute pins.
        """
        offsets: dict[tuple[str, str], Length] = {}
        for row in self._rows_for(axis, True):
            for a, b, distance in row.offsets():
                offsets[a, b] = max(distance, offsets.get((a, b), distance))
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
        pairs = (*self._rules, *_expanded(additional, self._sizes))
        rules = tuple(rule for rule, _ in pairs)
        trial = _Trial(
            self._sizes,
            tuple((i, row) for i, (_, rows) in enumerate(pairs) for row in rows),
        )
        result = trial.solve(rules)
        if result is None and explain:
            raise trial.conflict(rules)
        return result


@dataclass(frozen=True)
class _Trial:
    sizes: Mapping[str, Bounds]
    rows: tuple[tuple[int, _Equation], ...]

    def solve(self, rules: tuple[PositionConstraint, ...]) -> PositionSolution | None:
        result = self._attempt(rules, downscale=False)
        # Kiwi uses absolute tolerances. Keep small differences between
        # large rows intact during elimination. If large residuals suggest
        # a conflict, retry with the common scale factored out.
        if result is None and any(row.scale > 1 for _, row in self.rows):
            return self._attempt(rules, downscale=True)
        return result

    def _attempt(
        self, rules: tuple[PositionConstraint, ...], *, downscale: bool
    ) -> PositionSolution | None:
        boxes = {
            k: _Box(kiwi.Variable(k + ".x"), kiwi.Variable(k + ".y"))
            for k in self.sizes
        }
        clauses = [row.compile(i, boxes, downscale=downscale) for i, row in self.rows]
        solver = kiwi.Solver()
        try:
            for clause in clauses:
                solver.addConstraint(clause.compiled)
        except kiwi.UnsatisfiableConstraint:
            return None
        solution = _finish(solver, boxes, self.sizes, clauses, rules)
        # Validate the actual result, including weak input tie-breakers.
        for clause in clauses:
            if clause.relation.strength != "required":
                continue
            if clause.error() > _FEASIBILITY_TOLERANCE:
                return None
        return solution

    def conflict(self, rules: tuple[PositionConstraint, ...]) -> PositionConflict:
        """Minimize by declaration, using the same feasibility test as placement."""
        rows = tuple((i, r) for i, r in self.rows if r.source.strength == "required")
        indices = dict.fromkeys(i for i, _ in rows)
        for candidate in tuple(indices):
            reduced = tuple((i, r) for i, r in rows if i != candidate)
            if _Trial(self.sizes, reduced).solve(rules) is None:
                rows = reduced
                del indices[candidate]
        return PositionConflict(tuple(rules[i] for i in indices))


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

"""Adapt measured center coordinates to the Cassowary solver."""

from __future__ import annotations

from collections.abc import Iterable, Iterator, Mapping
from dataclasses import dataclass
from functools import cached_property
from math import fsum, inf, ulp
from types import MappingProxyType

import kiwisolver as kiwi

from .._keys import K, components, keyed
from ..geometry import Bounds, Point
from ..units import POINT_TOLERANCE, Length, pt, require_length
from ._model import (
    Axis,
    PositionConstraint,
    Relation,
    _check_weight,
    _is_position_constraint,
)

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


@dataclass(frozen=True)
class _Precision:
    """Adjust only required rows. Leave preference cost and validation intact."""

    normalize_from: float = inf
    expand: bool = False

    def apply(self, measured: kiwi.Expression, scale: float) -> kiwi.Expression:
        if scale >= self.normalize_from:
            return measured / scale
        if self.expand:
            # A power of two lifts small differences above Kiwi's absolute
            # threshold without changing the binary significands.
            return measured * (2**26)
        return measured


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
class _Equation:
    """A measured relation in center coordinates, independent of any solver trial."""

    source: Relation
    weights: tuple[tuple[str, float], ...]
    constant: float
    constant_ulp: float

    @classmethod
    def measure(cls, rule: Relation, boxes: Mapping[str, Bounds]) -> _Equation:
        coefficients: dict[str, list[float]] = {}
        anchors: dict[tuple[str, float], list[float]] = {}
        constants = [-rule.value.points]
        for term in rule.terms:
            key = str(term.key)
            if key not in boxes:
                raise ValueError(f"Unknown position target {key!r} in {rule!r}")
            coefficients.setdefault(key, []).append(term.coefficient)
            anchors.setdefault((key, term.at), []).append(term.coefficient)
        for (key, at), weights_at_anchor in anchors.items():
            box = boxes[key]
            size = box.width if rule.axis == "x" else box.height
            constants.append((at - 0.5) * size.points * fsum(weights_at_anchor))
        weights = []
        for key, values in coefficients.items():
            weight = fsum(values)
            if weight:
                _check_weight(weight)
                weights.append((key, weight))
        # Only feasibility can allow measurement roundoff. A preference
        # pays for the measured residual even after big offsets cancel.
        noise = max(map(ulp, constants)) if rule.strength == "required" else 0.0
        return cls(rule, tuple(weights), fsum(constants), noise)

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
        self,
        index: int,
        variables: Mapping[str, kiwi.Variable],
        *,
        precision: _Precision,
    ) -> _Clause:
        rule = self.source
        terms = [kiwi.Term(variables[k], weight) for k, weight in self.weights]
        # Never weaken the residual test when rescaling a solver trial.
        # Expand small coefficients to the same precision as unit rows.
        measured = kiwi.Expression(terms, self.constant)
        if self.scale < 1:
            measured = measured / self.scale
        expression = (
            precision.apply(measured, self.scale)
            if rule.strength == "required"
            else measured
        )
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
    def equations(rule: PositionConstraint) -> Iterator[_Equation]:
        if not _is_position_constraint(rule):
            raise TypeError(
                f"Expected a position constraint with relations(), got {type(rule).__name__}"
            )
        values = rule.relations()
        try:
            relations = iter(values)
        except TypeError as error:
            raise TypeError(
                f"{type(rule).__name__}.relations() must return an iterable of Relation values"
            ) from error
        for relation in relations:
            if not isinstance(relation, Relation):
                raise TypeError(
                    f"{type(rule).__name__}.relations() must yield Relation values, got {type(relation).__name__}"
                )
            yield _Equation.measure(relation, sizes)

    return tuple((rule, tuple(equations(rule))) for rule in rules)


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
        axes: dict[Axis, dict[str, Length]] = {
            "x": {k: b.center.x for k, b in self.sizes.items()},
            "y": {k: b.center.y for k, b in self.sizes.items()},
        }
        preferences: list[_Clause] = []
        for part in self._parts():
            solved = part.solve(axes[part.axis])
            if solved is None:
                return None
            preferences.extend(c for c in solved if c.relation.strength != "required")
        centers = {k: Point(axes["x"][k], axes["y"][k]) for k in self.sizes}
        unmet = []
        costs = []
        for clause in sorted(preferences, key=lambda c: c.index):
            error = pt(clause.error())
            costs.append(clause.compiled.strength() * error.points)
            if error > POINT_TOLERANCE:
                index, _ = self.rows[clause.index]
                unmet.append(PreferenceViolation(rules[index], clause.relation, error))
        return PositionSolution(MappingProxyType(centers), tuple(unmet), fsum(costs))

    def _parts(self) -> Iterator[_Part]:
        """Keep precision retries and tie breakers local to connected variables."""
        for axis in ("x", "y"):
            rows = [
                (i, row)
                for i, (_, row) in enumerate(self.rows)
                if row.source.axis == axis
            ]
            if not rows:
                continue
            links = (
                (row.weights[0][0], k) for _, row in rows for k, _ in row.weights[1:]
            )
            groups = components(self.sizes, links)
            parts: dict[str | None, list[tuple[int, _Equation]]] = {}
            for i, row in rows:
                group = groups[row.weights[0][0]] if row.weights else None
                parts.setdefault(group, []).append((i, row))
            members: dict[str, list[str]] = {}
            for k, group in groups.items():
                members.setdefault(group, []).append(k)
            for group, equations in parts.items():
                keys = tuple(members[group]) if group is not None else ()
                yield _Part(axis, keys, tuple(equations))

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


class _Inaccurate(Exception):
    """A solver candidate failed the measured residual check."""


@dataclass(frozen=True)
class _Part:
    axis: Axis
    keys: tuple[str, ...]
    rows: tuple[tuple[int, _Equation], ...]

    def solve(self, positions: dict[str, Length]) -> list[_Clause] | None:
        # Normalize the largest rows first. A smaller equation may
        # contain a crucial difference that disappears at unit scale.
        for precision in self._precisions():
            try:
                solved = self._attempt(positions, precision=precision)
            except _Inaccurate:
                try:
                    solved = self._attempt(
                        positions,
                        precision=_Precision(precision.normalize_from, expand=True),
                    )
                except _Inaccurate:
                    continue
            if solved is not None:
                return solved
        return None

    def _precisions(self) -> Iterator[_Precision]:
        yield _Precision()
        scales = {row.scale for _, row in self.rows if row.scale > 1}
        if len(scales) > 1:
            yield _Precision(max(scales))
        if scales:
            yield _Precision(min(scales))

    def _attempt(
        self, positions: dict[str, Length], *, precision: _Precision
    ) -> list[_Clause] | None:
        variables = {k: kiwi.Variable(k) for k in self.keys}
        clauses = [
            row.compile(i, variables, precision=precision) for i, row in self.rows
        ]
        solver = kiwi.Solver()
        try:
            for clause in clauses:
                solver.addConstraint(clause.compiled)
        except kiwi.UnsatisfiableConstraint:
            return None
        _suggest(
            solver, clauses, [v == positions[k].points for k, v in variables.items()]
        )
        for clause in clauses:
            if (
                clause.relation.strength == "required"
                and clause.error() > _FEASIBILITY_TOLERANCE
            ):
                raise _Inaccurate
        positions.update((k, pt(v.value())) for k, v in variables.items())
        return clauses


def _suggest(
    solver: kiwi.Solver, clauses: list[_Clause], stays: list[kiwi.Constraint]
) -> None:
    # First optimize the author's preferences. Adding low-weight stays
    # can change that optimum in high-leverage systems. Compare the total
    # cost instead of freezing individual residuals as extra equalities,
    # which would discard valid ties and amplify floating-point error.
    solver.updateVariables()
    baseline = [(c, c.error()) for c in clauses if c.relation.strength != "required"]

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

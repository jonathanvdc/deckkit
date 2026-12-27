"""Refine projected layers without losing their order or routing channels."""

from __future__ import annotations

from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass, replace
from enum import Enum, auto
from itertools import combinations
from math import fsum, ulp

from ..constraints import (
    Axis,
    Below,
    PositionConstraint,
    PositionProblem,
    PositionSolution,
    Relation,
    RightOf,
    Term,
)
from ..units import POINT_TOLERANCE, Length, matches, pt
from ._constraints import Constraints
from ._layers import LayerGeometry, Projection
from ._ordering import LayerGraph, RowPrecedence, Vertex


def _separate(a: str, b: str, gap: Length, vertical: bool, label: str) -> Relation:
    after = RightOf if vertical else Below
    (relation,) = after(b, a, gap, minimum=True).relations()
    return replace(relation, label=label)


def _invariants(
    layers: Sequence[Sequence[Vertex]],
    projection: Projection[Vertex],
    geometry: LayerGeometry,
    orders: Sequence[Sequence[tuple[str, str]]],
) -> Iterator[PositionConstraint]:
    axes, gap = geometry.axes, geometry.gap
    along: Axis = "y" if axes.vertical else "x"
    for order in orders:
        for a, b in order:
            yield _separate(a, b, gap, axes.vertical, "layer order")

    for layer in layers:
        row = [key for key in layer if isinstance(key, str)]
        first = row[0]
        for key in row[1:]:
            yield Relation(
                along, (Term(key), Term(first, -1)), label="shared layer center"
            )
    for distance in projection.distances:
        yield Relation(
            along,
            (Term(distance.second), Term(distance.first, -1)),
            ">=",
            distance.minimum,
            label=distance.label,
        )


def _precedence(rule: Relation, geometry: LayerGeometry) -> tuple[str, str] | None:
    """Recognize a required pairwise separation after measuring anchor offsets."""
    if len(rule.terms) != 2:
        return None
    first, second = sorted(rule.terms, key=lambda t: t.coefficient)
    if first.coefficient != -1 or second.coefficient != 1:
        return None
    a, b = str(first.key), str(second.key)
    if a == b or a not in geometry.boxes or b not in geometry.boxes:
        return None
    distance = fsum(
        (
            rule.value.points,
            (first.at - 0.5) * geometry.breadth[a].points,
            (0.5 - second.at) * geometry.breadth[b].points,
        )
    )
    if rule.op != "<=" and distance > POINT_TOLERANCE.points:
        return a, b
    if rule.op != ">=" and distance < -POINT_TOLERANCE.points:
        return b, a
    return None


def _capacity(
    graph: LayerGraph, geometry: LayerGeometry, problem: PositionProblem
) -> Iterator[Relation]:
    """Count each mandatory occupant exactly once, independent of sibling order."""
    rows = {
        k: i
        for i, layer in enumerate(graph.layers)
        for k in layer
        if isinstance(k, str)
    }
    orders: dict[int, list[tuple[str, str]]] = {}
    axis: Axis = "x" if geometry.axes.vertical else "y"
    for rule in problem.relations_for(axis, required=True):
        pair = _precedence(rule, geometry)
        if pair is not None and rows[pair[0]] == rows[pair[1]]:
            orders.setdefault(rows[pair[0]], []).append(pair)
    for order in orders.values():
        for left, right, interior in RowPrecedence(order).branching_intervals():
            space = pt(
                fsum(geometry.breadth[k].points for k in interior)
            ) + geometry.gap * (len(interior) + 1)
            label = "layer capacity for " + ", ".join(map(repr, sorted(interior)))
            yield _separate(left, right, space, geometry.axes.vertical, label)


def _packing(
    graph: LayerGraph, geometry: LayerGeometry
) -> Iterator[PositionConstraint]:
    for layer in graph.layers:
        row = [(i, key) for i, key in enumerate(layer) if isinstance(key, str)]
        for (i, a), (j, b) in zip(row, row[1:]):
            yield _separate(
                a,
                b,
                geometry.gap * (j - i),
                geometry.axes.vertical,
                "node and guide spacing",
            )


class _Order(Enum):
    PREFERRED_FIRST = auto()
    PREFERRED_LAST = auto()
    REQUIRED_ONLY = auto()


@dataclass(frozen=True)
class _RowPacking:
    """Order constrained centers, filling remaining slots with free nodes and guides."""

    geometry: LayerGeometry
    positions: Mapping[str, Length]
    required: frozenset[str]
    preferred: frozenset[str]

    def arrange(
        self,
        row: list[Vertex],
        fixed_keys: frozenset[str],
        order: _Order,
    ) -> list[Vertex]:
        fixed = sorted(
            (k for k in row if isinstance(k, str) and k in fixed_keys),
            key=self.positions.__getitem__,
        )
        if order is not _Order.REQUIRED_ONLY:
            prefer_first = order is _Order.PREFERRED_FIRST
            # Near-coincident centers may differ by a few solver ulps.
            # Anchor each tie to its first value, avoiding tolerance chains.
            i = 0
            while i < len(fixed):
                j = i + 1
                while j < len(fixed) and matches(
                    self.positions[fixed[i]], self.positions[fixed[j]]
                ):
                    j += 1
                if j > i + 1:
                    fixed[i:j] = sorted(
                        fixed[i:j], key=lambda k: (k in self.preferred) != prefer_first
                    )
                i = j
        if not fixed:
            return row
        slots: list[list[Vertex]] = [[] for _ in range(len(fixed) + 1)]
        room = [
            self.positions[b] - self.positions[a] - self.geometry.separation(a, b)
            for a, b in zip(fixed, fixed[1:])
        ]
        # Keep free vertices in their preferred slot when possible, otherwise
        # use the nearest one with enough space. Both outside slots are open.
        slot = 0
        for key in row:
            if isinstance(key, str) and key in fixed_keys:
                slot += 1
                continue
            need = self.geometry.breadth[key] + self.geometry.gap
            for i in sorted(range(len(slots)), key=lambda i: abs(i - slot)):
                if 0 < i < len(fixed):
                    if room[i - 1] < need:
                        # Only speculate on numerical ties while generating
                        # preferences. The solver still verifies every gap.
                        if order is _Order.REQUIRED_ONLY:
                            continue
                        before, after = fixed[i - 1], fixed[i]
                        tolerance = 4 * max(
                            ulp(self.positions[before].points),
                            ulp(self.positions[after].points),
                            ulp(need.points),
                        )
                        if (need - room[i - 1]).points > tolerance:
                            continue
                    room[i - 1] -= need
                slots[i].append(key)
                break
        result = list(slots[0])
        for name, free in zip(fixed, slots[1:]):
            result.extend([name, *free])
        return result

    def order(self, graph: LayerGraph, order: _Order) -> LayerGraph:
        fixed = (
            self.required
            if order is _Order.REQUIRED_ONLY
            else self.required | self.preferred
        )
        return replace(
            graph, layers=[self.arrange(row, fixed, order) for row in graph.layers]
        )

    def overlaps(
        self, candidate: LayerGraph, separated: frozenset[frozenset[str]]
    ) -> Iterator[tuple[str, str]]:
        for row in candidate.layers:
            keys = [k for k in row if isinstance(k, str) and k in self.required]
            # A movable vertex must not hide a conflict between non-neighbors.
            for a, b in combinations(keys, 2):
                if frozenset((a, b)) in separated:
                    continue
                if self.positions[b] - self.positions[a] < self.geometry.separation(
                    a, b
                ):
                    yield a, b


@dataclass(frozen=True)
class _Branch:
    """Only orientations needed to resolve required pair collisions."""

    rules: tuple[PositionConstraint, ...] = ()
    separated: frozenset[frozenset[str]] = frozenset()

    def ordering(self, a: str, b: str, geometry: LayerGeometry) -> _Branch:
        rule = _separate(
            a, b, geometry.gap, geometry.axes.vertical, "minimum node spacing"
        )
        return _Branch((*self.rules, rule), self.separated | {frozenset((a, b))})


@dataclass(frozen=True)
class _PackingSearch:
    graph: LayerGraph
    problem: PositionProblem
    geometry: LayerGeometry
    required: frozenset[str]
    preferred: frozenset[str]

    def _rows(self, solution: PositionSolution) -> _RowPacking:
        cross = self.geometry.axes.cross
        return _RowPacking(
            self.geometry,
            {k: cross(p) for k, p in solution.centers.items()},
            self.required,
            self.preferred,
        )

    def _fit(self, candidate: LayerGraph) -> PositionSolution | None:
        return self.problem.try_solve(_packing(candidate, self.geometry))

    def solve(self) -> tuple[LayerGraph, PositionSolution]:
        """Prefer the crossing-minimizing order, then try the suggested centers."""
        best = self._fit(self.graph)
        if best is not None and best.penalty <= POINT_TOLERANCE.points:
            return self.graph, best
        # The continuous problem bounds the best possible preference score.
        # Its explanation is independent of any tentative sibling order.
        relaxed = self.problem.solve()
        if best is None:
            capacity = tuple(_capacity(self.graph, self.geometry, self.problem))
            if capacity:
                relaxed = self.problem.solve(capacity)
        if (
            best is not None
            and relaxed.penalty + POINT_TOLERANCE.points >= best.penalty
        ):
            return self.graph, best
        rows = self._rows(relaxed)
        first = rows.order(self.graph, _Order.PREFERRED_FIRST)
        winner = self.graph
        choices = [first]
        if self.preferred and self.required - self.preferred:
            last = rows.order(self.graph, _Order.PREFERRED_LAST)
            if first.layers != last.layers:
                choices.append(last)
        for choice in choices:
            if choice.layers == self.graph.layers:
                continue
            solved = self._fit(choice)
            if solved is not None and (
                best is None or solved.penalty + POINT_TOLERANCE.points < best.penalty
            ):
                winner, best = choice, solved
                if solved.penalty <= relaxed.penalty + POINT_TOLERANCE.points:
                    return winner, best
        if best is None:
            # Only hard feasibility warrants exploring alternative orientations.
            winner, best = self._recover(rows)
        if (
            len(choices) == 2
            and best.penalty > relaxed.penalty + POINT_TOLERANCE.points
        ):
            return self._improve_rows(
                winner, best, choices[0], choices[1], relaxed.penalty
            )
        return winner, best

    def _improve_rows(
        self,
        winner: LayerGraph,
        best: PositionSolution,
        first: LayerGraph,
        last: LayerGraph,
        lower_bound: float,
    ) -> tuple[LayerGraph, PositionSolution]:
        """Try local tie directions without exploring their Cartesian product."""
        for i, (a, b) in enumerate(zip(first.layers, last.layers)):
            if a == b:
                continue
            for row in (a, b):
                if winner.layers[i] == row:
                    continue
                layers = winner.layers.copy()
                layers[i] = row
                trial = replace(winner, layers=layers)
                improved = self._fit(trial)
                if (
                    improved is not None
                    and improved.penalty + POINT_TOLERANCE.points < best.penalty
                ):
                    winner, best = trial, improved
                    if best.penalty <= lower_bound + POINT_TOLERANCE.points:
                        return winner, best
        return winner, best

    def _branches(
        self, parent: _Branch, rows: _RowPacking, candidate: LayerGraph
    ) -> list[_Branch]:
        """At the root, probe all overlaps before branching on the most constrained."""
        options: list[_Branch] = []
        for a, b in rows.overlaps(candidate, parent.separated):
            choices = [
                parent.ordering(b, a, self.geometry),
                parent.ordering(a, b, self.geometry),
            ]
            if parent.rules:
                return choices
            feasible = [
                trial
                for trial in choices
                if self.problem.try_solve(trial.rules) is not None
            ]
            if not feasible:
                # Either order alone is impossible. Explain the preferred one.
                return choices[-1:]
            if not options or len(feasible) < len(options):
                options = feasible
        return options

    def _recover(self, root: _RowPacking) -> tuple[LayerGraph, PositionSolution]:
        """Preference-only keys cannot force a hard order. Leave them free."""
        failed = tuple(_packing(self.graph, self.geometry))
        trials = [_Branch()]
        while trials:
            branch = trials.pop()
            rows = root
            if branch.rules:
                solution = self.problem.try_solve(branch.rules)
                if solution is None:
                    failed = branch.rules
                    continue
                rows = self._rows(solution)
            candidate = rows.order(self.graph, _Order.REQUIRED_ONLY)
            packed = self._fit(candidate)
            if packed is not None:
                return candidate, packed
            trials.extend(self._branches(branch, rows, candidate))
        # Minimize the final conflict only after exhausting the alternatives.
        return self.graph, self.problem.solve(failed)


def refine(
    graph: LayerGraph,
    projection: Projection[Vertex],
    geometry: LayerGeometry,
    constraints: Constraints,
    orders: Sequence[Sequence[tuple[str, str]]],
) -> tuple[LayerGraph, PositionSolution]:
    """Solve authored relations subject to the discrete placement decisions."""
    points = projection.points
    bounds = {
        key: box.translated(points[key].x - box.center.x, points[key].y - box.center.y)
        for key, box in geometry.boxes.items()
        if isinstance(key, str)
    }
    rules = _invariants(graph.layers, projection, geometry, orders)
    problem = PositionProblem(bounds, [*rules, *constraints.positions])
    axis: Axis = "x" if geometry.axes.vertical else "y"
    return _PackingSearch(
        graph,
        problem,
        geometry,
        problem.targets(axis, required=True),
        problem.targets(axis, required=False),
    ).solve()

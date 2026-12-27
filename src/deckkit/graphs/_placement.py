"""Refine projected layers without losing their order or routing channels."""

from __future__ import annotations

from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass, replace
from itertools import combinations
from math import fsum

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
from ..geometry import Point
from ..units import POINT_TOLERANCE, Length, pt
from ._constraints import Constraints
from ._layers import LayerGeometry
from ._ordering import LayerGraph, RowPrecedence, Vertex


def _separate(a: str, b: str, gap: Length, vertical: bool, label: str) -> Relation:
    after = RightOf if vertical else Below
    (relation,) = after(b, a, gap, minimum=True).relations()
    return replace(relation, label=label)


def _invariants(
    layers: Sequence[Sequence[Vertex]],
    points: Mapping[Vertex, Point],
    geometry: LayerGeometry,
    orders: Sequence[Sequence[tuple[str, str]]],
) -> Iterator[PositionConstraint]:
    axes, gap = geometry.axes, geometry.gap
    along: Axis = "y" if axes.vertical else "x"
    for order in orders:
        for a, b in order:
            yield _separate(a, b, gap, axes.vertical, "layer order")
        # The total width of the mandatory occupants does not depend on
        # their order. Reject impossible intervals before trying permutations.
        for left, right, interior in RowPrecedence(order).branching_intervals():
            space = pt(fsum(geometry.breadth[k].points for k in interior)) + gap * (
                len(interior) + 1
            )
            label = "layer capacity for " + ", ".join(map(repr, sorted(interior)))
            yield _separate(left, right, space, axes.vertical, label)

    previous = None
    for layer in layers:
        row = [key for key in layer if isinstance(key, str)]
        first = row[0]
        for key in row[1:]:
            yield Relation(
                along, (Term(key), Term(first, -1)), label="shared layer center"
            )
        if previous is not None:
            a, b = previous, first
            distance = axes.along(points[b]) - axes.along(points[a])
            if axes.reverse:
                a, b = b, a
                distance = -distance
            yield Relation(
                along,
                (Term(b), Term(a, -1)),
                ">=",
                distance,
                label="minimum layer spacing",
            )
        previous = first


def _packing(
    graph: LayerGraph, vertical: bool, gap: Length
) -> Iterator[PositionConstraint]:
    for layer in graph.layers:
        row = [(i, key) for i, key in enumerate(layer) if isinstance(key, str)]
        for (i, a), (j, b) in zip(row, row[1:]):
            yield _separate(a, b, gap * (j - i), vertical, "node and guide spacing")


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
        *,
        prefer_first: bool = True,
    ) -> list[Vertex]:
        fixed = sorted(
            (k for k in row if isinstance(k, str) and k in fixed_keys),
            key=lambda k: (self.positions[k], (k in self.preferred) != prefer_first),
        )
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
                        continue
                    room[i - 1] -= need
                slots[i].append(key)
                break
        result = list(slots[0])
        for name, free in zip(fixed, slots[1:]):
            result.extend([name, *free])
        return result

    def order(
        self, graph: LayerGraph, *, hard: bool = False, prefer_first: bool = True
    ) -> LayerGraph:
        fixed = self.required if hard else self.required | self.preferred
        return replace(
            graph,
            layers=[
                self.arrange(row, fixed, prefer_first=prefer_first)
                for row in graph.layers
            ],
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


def _reorder(
    graph: LayerGraph,
    problem: PositionProblem,
    geometry: LayerGeometry,
) -> tuple[LayerGraph, PositionSolution]:
    """Backtrack on overlapping pairs only, respecting every authored order."""
    vertical, gap = geometry.axes.vertical, geometry.gap
    packing = tuple(_packing(graph, vertical, gap))
    best = problem.try_solve(packing)
    if best is not None and best.penalty <= POINT_TOLERANCE.points:
        return graph, best

    # Preference-only keys are free during a hard feasibility search.
    # Requiring a relative order for them can cause factorial work before
    # the search even considers an unrelated pair of conflicting pins.
    axis: Axis = "x" if vertical else "y"
    required = problem.targets(axis, required=True)
    preferred = problem.targets(axis, required=False)
    targets = required | preferred

    failed = packing
    trials: list[tuple[tuple[PositionConstraint, ...], frozenset[frozenset[str]]]] = [
        ((), frozenset())
    ]
    while trials:
        rules, separated = trials.pop()
        trial = problem.try_solve(rules)
        if trial is None:
            failed = rules
            continue
        if best is not None and trial.penalty + POINT_TOLERANCE.points >= best.penalty:
            return graph, best
        rows = _RowPacking(
            geometry,
            {k: geometry.axes.cross(p) for k, p in trial.centers.items()},
            required,
            preferred,
        )
        candidate = rows.order(graph, hard=bool(rules))
        packed = problem.try_solve(_packing(candidate, vertical, gap))
        # Coincident new and retained nodes can have two different legal
        # orders. Try the mirror only on a mixed tie, never permutations.
        if (
            not rules
            and preferred
            and targets != preferred
            and (packed is None or packed.unmet)
        ):
            mirror = rows.order(graph, prefer_first=False)
            if mirror.layers != candidate.layers:
                other = problem.try_solve(_packing(mirror, vertical, gap))
                if other is not None and (
                    packed is None or other.penalty < packed.penalty
                ):
                    candidate, packed = mirror, other
        if packed is None and best is None and not rules and targets != required:
            candidate = rows.order(graph, hard=True)
            packed = problem.try_solve(_packing(candidate, vertical, gap))
        if packed is not None and (
            best is None or packed.penalty + POINT_TOLERANCE.points < best.penalty
        ):
            return candidate, packed
        # Never search permutations to improve a preference. Only branch
        # when we still need to find a feasible arrangement.
        if best is not None:
            return graph, best
        # Check alternative orientations for *every* current collision at
        # the root. One impossible pair rules out all unrelated permutations.
        # Branch on the most constrained pair first.
        options: list[
            tuple[tuple[PositionConstraint, ...], frozenset[frozenset[str]]]
        ] = []
        for a, b in rows.overlaps(candidate, separated):
            seen = separated | {frozenset((a, b))}
            choices = []
            for left, right in ((b, a), (a, b)):
                sep = _separate(left, right, gap, vertical, "minimum node spacing")
                branch = (*rules, sep)
                if not rules and problem.try_solve(branch) is None:
                    failed = branch
                    continue
                choices.append((branch, seen))
            if not choices:
                return graph, problem.solve(failed)
            if not options or len(choices) < len(options):
                options = choices
            if rules:
                break
        trials.extend(options)

    # Explain the structural spacing conflict only after exhausting alternatives.
    return graph, problem.solve(failed)


def refine(
    graph: LayerGraph,
    points: Mapping[Vertex, Point],
    geometry: LayerGeometry,
    constraints: Constraints,
    orders: Sequence[Sequence[tuple[str, str]]],
) -> tuple[LayerGraph, PositionSolution]:
    """Solve authored relations subject to the discrete placement decisions."""
    bounds = {
        key: box.translated(points[key].x - box.center.x, points[key].y - box.center.y)
        for key, box in geometry.boxes.items()
        if isinstance(key, str)
    }
    rules = _invariants(graph.layers, points, geometry, orders)
    problem = PositionProblem(bounds, [*rules, *constraints.positions])
    return _reorder(graph, problem, geometry)

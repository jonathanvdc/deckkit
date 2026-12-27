"""Refine projected layers without losing their order or routing channels."""

from __future__ import annotations

from collections.abc import Iterator, Mapping, Sequence
from dataclasses import replace
from itertools import combinations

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
from ..geometry import Bounds, Point
from ..units import POINT_TOLERANCE, Length, pt
from ._alignment import _straighten
from ._constraints import Constraints
from ._ordering import LayerGraph, Vertex


def _separate(a: str, b: str, gap: Length, vertical: bool, label: str) -> Relation:
    after = RightOf if vertical else Below
    (relation,) = after(b, a, gap, minimum=True).relations()
    return replace(relation, label=label)


def _invariants(
    layers: Sequence[Sequence[Vertex]],
    points: Mapping[Vertex, Point],
    vertical: bool,
    reverse: bool,
    orders: Sequence[Sequence[tuple[str, str]]],
    gap: Length,
) -> Iterator[PositionConstraint]:
    along: Axis = "y" if vertical else "x"
    for order in orders:
        for a, b in order:
            yield _separate(a, b, gap, vertical, "layer order")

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
            distance = (
                points[b].y - points[a].y if vertical else points[b].x - points[a].x
            )
            if reverse:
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


def _reorder(
    graph: LayerGraph,
    problem: PositionProblem,
    boxes: Mapping[Vertex, Bounds],
    vertical: bool,
    gap: Length,
) -> tuple[LayerGraph, PositionSolution]:
    """Backtrack on overlapping pairs only, respecting every authored order."""
    packing = tuple(_packing(graph, vertical, gap))
    best = problem.try_solve(packing)
    if best is not None and best.penalty <= POINT_TOLERANCE.points:
        return graph, best

    def cross(point: Point) -> Length:
        return point.x if vertical else point.y

    # Preference-only keys are free during a hard feasibility search.
    # Requiring a relative order for them can cause factorial work before
    # the search even considers an unrelated pair of conflicting pins.
    axis: Axis = "x" if vertical else "y"
    required = problem.targets(axis, required=True)
    preferred = problem.targets(axis, required=False)
    targets = required | preferred

    def order(
        solution: PositionSolution,
        constrained: frozenset[str],
        *,
        prefer_first: bool = True,
    ) -> LayerGraph:
        def breadth(k: Vertex) -> Length:
            return boxes[k].width if vertical else boxes[k].height

        def arrange(row: list[Vertex]) -> list[Vertex]:
            # Only vertices mentioned by cross-axis rules can force an
            # infeasible interval. Keep an unconstrained vertex in its
            # preferred slot whenever there is room, then try nearby slots.
            fixed = sorted(
                (k for k in row if isinstance(k, str) and k in constrained),
                key=lambda k: (
                    cross(solution.centers[k]),
                    (k in preferred) != prefer_first,
                ),
            )
            if not fixed:
                return row
            slots: list[list[Vertex]] = [[] for _ in range(len(fixed) + 1)]
            room = [
                cross(solution.centers[b])
                - cross(solution.centers[a])
                - (breadth(a) + breadth(b)) / 2
                - gap
                for a, b in zip(fixed, fixed[1:])
            ]
            slot = 0
            for key in row:
                if isinstance(key, str) and key in constrained:
                    slot += 1
                    continue
                need = breadth(key) + gap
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

        return replace(graph, layers=[arrange(row) for row in graph.layers])

    def overlaps(
        candidate: LayerGraph,
        solution: PositionSolution,
        separated: frozenset[frozenset[str]],
    ) -> Iterator[tuple[str, str]]:
        for row in candidate.layers:
            keys = [k for k in row if isinstance(k, str) and k in required]
            # A movable vertex between two incompatible pins must not
            # hide their conflict. Compare every pair that actually
            # overlaps, including non-neighbors.
            for a, b in combinations(keys, 2):
                width = (
                    boxes[a].width + boxes[b].width
                    if vertical
                    else boxes[a].height + boxes[b].height
                ) / 2
                if frozenset((a, b)) in separated:
                    continue
                if (
                    cross(solution.centers[b]) - cross(solution.centers[a])
                    < width + gap
                ):
                    yield a, b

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
        candidate = order(trial, required if rules else targets)
        packed = problem.try_solve(_packing(candidate, vertical, gap))
        # Coincident new and retained nodes can have two different legal
        # orders. Try the mirror only on a mixed tie, never permutations.
        if (
            not rules
            and preferred
            and targets != preferred
            and (packed is None or packed.unmet)
        ):
            mirror = order(trial, targets, prefer_first=False)
            if mirror.layers != candidate.layers:
                other = problem.try_solve(_packing(mirror, vertical, gap))
                if other is not None and (
                    packed is None or other.penalty < packed.penalty
                ):
                    candidate, packed = mirror, other
        if packed is None and best is None and not rules and targets != required:
            candidate = order(trial, required)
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
        for a, b in overlaps(candidate, trial, separated):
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


def _move_guides(
    graph: LayerGraph,
    points: dict[Vertex, Point],
    centers: Mapping[str, Point],
    boxes: Mapping[Vertex, Bounds],
    vertical: bool,
    gap: Length,
) -> None:
    """Keep each guide in its available space after moving the real nodes."""

    def cross(p: Point) -> Length:
        return p.x if vertical else p.y

    breadth = {k: b.width if vertical else b.height for k, b in boxes.items()}
    coordinates: dict[Vertex, Length] = {k: cross(p) for k, p in centers.items()}
    for row in graph.layers:
        nodes = [i for i, key in enumerate(row) if isinstance(key, str)]
        first = str(row[nodes[0]])
        last = str(row[nodes[-1]])
        for idx, direction, neighbor in ((nodes[0], -1, first), (nodes[-1], 1, last)):
            limit = coordinates[neighbor] + breadth[neighbor] / 2 * direction
            for i in range(
                idx + direction, -1 if direction < 0 else len(row), direction
            ):
                target = (
                    cross(points[row[i]])
                    + coordinates[neighbor]
                    - cross(points[neighbor])
                )
                limit += gap * direction
                limit = min(limit, target) if direction < 0 else max(limit, target)
                coordinates[row[i]] = limit
        for i, j in zip(nodes, nodes[1:]):
            if i + 1 == j:
                continue
            a, b = row[i], row[j]
            # Fit offsets relative to the tightest legal packing. Scale
            # only slack, never the box widths or minimum clearances.
            required = (breadth[a] + breadth[b]) / 2 + gap * (j - i)
            room = coordinates[b] - coordinates[a] - required
            old = cross(points[b]) - cross(points[a]) - required
            for k in range(i + 1, j):
                offset = breadth[a] / 2 + gap * (k - i)
                if old > pt(0):
                    slack = cross(points[row[k]]) - cross(points[a]) - offset
                    fraction = min(1.0, max(0.0, slack.points / old.points))
                else:
                    fraction = (k - i) / (j - i)
                coordinates[row[k]] = coordinates[a] + offset + room * fraction
    _straighten(graph, coordinates, breadth, gap)
    for row in graph.layers:
        anchor = next(centers[k] for k in row if isinstance(k, str))
        for guide in row:
            if isinstance(guide, int):
                points[guide] = (
                    Point(coordinates[guide], anchor.y)
                    if vertical
                    else Point(anchor.x, coordinates[guide])
                )


def refine(
    graph: LayerGraph,
    points: dict[Vertex, Point],
    boxes: Mapping[Vertex, Bounds],
    constraints: Constraints,
    vertical: bool,
    reverse: bool,
    orders: Sequence[Sequence[tuple[str, str]]],
    gap: Length,
) -> PositionSolution:
    """Solve authored relations subject to the discrete placement decisions."""
    bounds = {
        key: box.translated(points[key].x - box.center.x, points[key].y - box.center.y)
        for key, box in boxes.items()
        if isinstance(key, str)
    }
    rules = _invariants(graph.layers, points, vertical, reverse, orders, gap)
    problem = PositionProblem(bounds, [*rules, *constraints.positions])
    ordered, result = _reorder(graph, problem, boxes, vertical, gap)
    if graph.guides:
        _move_guides(ordered, points, result.centers, boxes, vertical, gap)
    return result

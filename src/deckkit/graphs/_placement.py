"""Refine projected layers without losing their order or routing channels."""

from __future__ import annotations

from collections.abc import Iterator, Mapping, Sequence
from dataclasses import replace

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


def _invariants(
    layers: Sequence[Sequence[Vertex]],
    points: Mapping[Vertex, Point],
    constraints: Constraints,
    vertical: bool,
    reverse: bool,
    orders: Sequence[Sequence[tuple[str, str]]],
    gap: Length,
) -> Iterator[PositionConstraint]:
    along: Axis = "y" if vertical else "x"
    across: Axis = "x" if vertical else "y"
    after = RightOf if vertical else Below

    for key, root in constraints.columns.items():
        if key != root:
            yield Relation(
                across, (Term(key), Term(root, -1)), value=constraints.shifts[key]
            )

    for order in orders:
        for a, b in order:
            yield after(b, a, gap, minimum=True)

    previous = None
    for layer in layers:
        row = [key for key in layer if isinstance(key, str)]
        first = row[0]
        for key in row[1:]:
            yield Relation(along, (Term(key), Term(first, -1)))
        if previous is not None:
            a, b = previous, first
            distance = (
                points[b].y - points[a].y if vertical else points[b].x - points[a].x
            )
            if reverse:
                a, b = b, a
                distance = -distance
            yield Relation(along, (Term(b), Term(a, -1)), ">=", distance)
        previous = first


def _packing(
    graph: LayerGraph, vertical: bool, gap: Length
) -> Iterator[PositionConstraint]:
    after = RightOf if vertical else Below
    for layer in graph.layers:
        row = [(i, key) for i, key in enumerate(layer) if isinstance(key, str)]
        for (i, a), (j, b) in zip(row, row[1:]):
            yield after(b, a, gap * (j - i), minimum=True)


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

    def overlap(solution: PositionSolution) -> tuple[str, str] | None:
        for row in graph.layers:
            keys = sorted(
                (k for k in row if isinstance(k, str)),
                key=lambda k: cross(solution.centers[k]),
            )
            for a, b in zip(keys, keys[1:]):
                width = (
                    boxes[a].width + boxes[b].width
                    if vertical
                    else boxes[a].height + boxes[b].height
                ) / 2
                if (
                    cross(solution.centers[b])
                    - cross(solution.centers[a])
                    + POINT_TOLERANCE
                    < width + gap
                ):
                    return a, b
        return None

    def cross(point: Point) -> Length:
        return point.x if vertical else point.y

    after = RightOf if vertical else Below
    trials: list[tuple[PositionConstraint, ...]] = [()]
    while trials:
        rules = trials.pop()
        trial = problem.try_solve(rules)
        if (
            trial is None
            or best is not None
            and trial.penalty + POINT_TOLERANCE.points >= best.penalty
        ):
            continue
        pair = overlap(trial)
        if pair is not None:
            a, b = pair
            trials.append((*rules, after(a, b, gap, minimum=True)))
            trials.append((*rules, after(b, a, gap, minimum=True)))
            continue
        # The first feasible improvement wins. Keep channels outside the
        # repacked rows when no space was reserved between the new neighbors.
        layers: list[list[Vertex]] = []
        for row in graph.layers:
            nodes = sorted(
                (k for k in row if isinstance(k, str)),
                key=lambda k: cross(trial.centers[k]),
            )
            before = [
                k for i, k in enumerate(row) if isinstance(k, int) and i < len(row) // 2
            ]
            beyond = [
                k
                for i, k in enumerate(row)
                if isinstance(k, int) and i >= len(row) // 2
            ]
            layers.append([*before, *nodes, *beyond])
        return replace(graph, layers=layers), trial

    if best is None:
        # Report the conflicting declarations with the structural spacing
        # that exposed them. Costly conflict minimization happens only once.
        best = problem.solve(packing)
    return graph, best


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
    rules = _invariants(
        graph.layers, points, constraints, vertical, reverse, orders, gap
    )
    problem = PositionProblem(bounds, [*rules, *constraints.positions])
    ordered, result = _reorder(graph, problem, boxes, vertical, gap)
    if graph.guides:
        _move_guides(ordered, points, result.centers, boxes, vertical, gap)
    return result

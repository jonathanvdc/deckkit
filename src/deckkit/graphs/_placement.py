"""Refine projected layers without losing their order or routing channels."""

from __future__ import annotations

from collections.abc import Iterator, Mapping, Sequence

from ..constraints import (
    Axis,
    Below,
    PositionConstraint,
    PositionSolution,
    Relation,
    RightOf,
    Term,
    solve_positions,
)
from ..geometry import Bounds, Point
from ..units import Length
from ._constraints import Constraints
from ._ordering import Vertex


def _invariants(
    layers: Sequence[Sequence[Vertex]],
    points: Mapping[Vertex, Point],
    constraints: Constraints,
    vertical: bool,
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

    previous = None
    for layer in layers:
        # Every occupied rank has at least one real vertex. Count the
        # between-node guides as gaps, keeping private IDs out of diagnostics.
        row = [(i, key) for i, key in enumerate(layer) if isinstance(key, str)]
        first = row[0][1]
        for (i, a), (j, b) in zip(row, row[1:]):
            yield Relation(along, (Term(b), Term(first, -1)))
            yield after(b, a, gap * (j - i), minimum=True)
        if previous is not None:
            a, b = previous, first
            distance = (
                points[b].y - points[a].y if vertical else points[b].x - points[a].x
            )
            if distance.points < 0:
                a, b = b, a
                distance = -distance
            yield Relation(along, (Term(b), Term(a, -1)), ">=", distance)
        previous = first


def _move_guides(
    row: Sequence[Vertex],
    points: dict[Vertex, Point],
    centers: Mapping[str, Point],
    vertical: bool,
) -> None:
    # Interpolate displacement between neighboring nodes. Both the old
    # and new gaps leave room for every guide. Outside guides follow the
    # nearest node. A translation of the graph translates all its bends.
    real = [i for i, key in enumerate(row) if isinstance(key, str)]

    def delta(i: int) -> Length:
        key = str(row[i])
        a, b = points[key], centers[key]
        return b.x - a.x if vertical else b.y - a.y

    first = centers[str(row[real[0]])]
    left = right = real[0]
    remaining = iter(real[1:])
    for i, key in enumerate(row):
        if isinstance(key, str):
            left, right = i, next(remaining, i)
            continue
        shift = delta(left)
        if left != right:
            shift += (delta(right) - shift) * ((i - left) / (right - left))
        original = points[key]
        points[key] = (
            Point(original.x + shift, first.y)
            if vertical
            else Point(first.x, original.y + shift)
        )


def refine(
    layers: Sequence[Sequence[Vertex]],
    points: dict[Vertex, Point],
    boxes: Mapping[Vertex, Bounds],
    constraints: Constraints,
    vertical: bool,
    gap: Length,
) -> PositionSolution:
    """Solve authored relations subject to the discrete placement decisions."""
    bounds = {
        key: box.translated(points[key].x - box.center.x, points[key].y - box.center.y)
        for key, box in boxes.items()
        if isinstance(key, str)
    }
    rules = _invariants(layers, points, constraints, vertical, gap)
    result = solve_positions(bounds, [*rules, *constraints.positions])
    for row in layers:
        _move_guides(row, points, result.centers, vertical)
    return result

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
from ..units import Length, pt
from ._alignment import _straighten
from ._constraints import Constraints
from ._ordering import LayerGraph, Vertex


def _invariants(
    layers: Sequence[Sequence[Vertex]],
    points: Mapping[Vertex, Point],
    constraints: Constraints,
    vertical: bool,
    reverse: bool,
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
            if reverse:
                a, b = b, a
                distance = -distance
            yield Relation(along, (Term(b), Term(a, -1)), ">=", distance)
        previous = first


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
        for i in (*range(nodes[0]), *range(nodes[-1] + 1, len(row))):
            neighbor = first if i < nodes[0] else last
            coordinates[row[i]] = (
                cross(points[row[i]]) + coordinates[neighbor] - cross(points[neighbor])
            )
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
    gap: Length,
) -> PositionSolution:
    """Solve authored relations subject to the discrete placement decisions."""
    bounds = {
        key: box.translated(points[key].x - box.center.x, points[key].y - box.center.y)
        for key, box in boxes.items()
        if isinstance(key, str)
    }
    rules = _invariants(graph.layers, points, constraints, vertical, reverse, gap)
    result = solve_positions(bounds, [*rules, *constraints.positions])
    if graph.guides:
        _move_guides(graph, points, result.centers, boxes, vertical, gap)
    return result

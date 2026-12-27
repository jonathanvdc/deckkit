"""Minimum space for siblings constrained between two positions."""

from __future__ import annotations

from collections.abc import Iterable, Iterator
from heapq import nsmallest
from itertools import chain
from math import fsum

from ..constraints import Axis, PositionProblem, Relation, Term
from ..units import POINT_TOLERANCE, Length, pt
from ._layers import LayerGeometry
from ._ordering import LayerGraph, RowPrecedence


def packed_span(widths: Iterable[Length], gap: Length, margins: Length) -> Length:
    """Combine a row of occupants, their internal gaps and signed end margins."""
    sizes = [w.points for w in widths]
    return pt(fsum([*sizes, (len(sizes) - 1) * gap.points, margins.points]))


def _end_margins(margins: list[tuple[Length, Length]]) -> Length:
    """Pick two distinct siblings for the first and last positions."""
    (first, i), (second, _) = nsmallest(2, ((a, j) for j, (a, _) in enumerate(margins)))
    return min((second if j == i else first) + b for j, (_, b) in enumerate(margins))


def capacity_bounds(
    graph: LayerGraph, geometry: LayerGeometry, problem: PositionProblem
) -> Iterator[Relation]:
    """Bound the space between endpoints by required occupants in each row."""
    rows = {
        k: i
        for i, layer in enumerate(graph.layers)
        for k in layer
        if isinstance(k, str)
    }
    axis: Axis = "x" if geometry.axes.vertical else "y"
    offsets = problem.minimum_offsets(axis)

    def required(a: str, b: str) -> Length:
        direct = offsets.get((a, b), pt(0))
        return max(direct, geometry.separation(a, b) if rows[a] == rows[b] else pt(0))

    # Reversing two siblings requires a full gap and their half widths.
    # Vertices in different rows can share a cross-axis coordinate.
    orders = []
    inclusive = []
    for (a, b), distance in offsets.items():
        reverse = geometry.separation(a, b) if rows[a] == rows[b] else pt(0)
        if distance + reverse > POINT_TOLERANCE:
            orders.append((a, b))
        elif distance >= pt(0):
            inclusive.append((a, b))
    intervals = RowPrecedence(orders).branching_intervals()
    if inclusive:
        direct = RowPrecedence([*orders, *inclusive])
        intervals = chain(intervals, direct.inclusive_intervals(inclusive))
    for left, right, interior in intervals:
        groups: dict[int, list[str]] = {}
        for key in sorted(interior):
            groups.setdefault(rows[key], []).append(key)
        for keys in groups.values():
            if len(keys) < 2:
                continue
            # Account for end clearances without assuming which nodes
            # must be first or last. Other layers can use the same space.
            margins = [
                (
                    required(left, k) - geometry.breadth[k] / 2,
                    required(k, right) - geometry.breadth[k] / 2,
                )
                for k in keys
            ]
            span = packed_span(
                (geometry.breadth[k] for k in keys), geometry.gap, _end_margins(margins)
            )
            label = "layer capacity for " + ", ".join(map(repr, keys))
            yield Relation(axis, (Term(right), Term(left, -1)), ">=", span, label=label)

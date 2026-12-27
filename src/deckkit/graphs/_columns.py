"""Fit rigid columns of aligned nodes to measured separation constraints."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from itertools import chain, combinations
from math import fsum

from ..units import Length, pt
from ._constraints import components
from ._ordering import Vertex, topological_order


def _reachable(start: Vertex, links: Mapping[Vertex, list[Vertex]]) -> set[Vertex]:
    reached: set[Vertex] = set()
    pending = [start]
    while pending:
        for v in links.get(pending.pop(), ()):
            if v not in reached:
                reached.add(v)
                pending.append(v)
    return reached


class ColumnConflict(ValueError):
    """A particular vertex order cannot satisfy the measured gaps."""


def _relax(
    lower: dict[Vertex, Length], after: Mapping[Vertex, list[tuple[Vertex, Length]]]
) -> None:
    """Longest-path lower bounds with signed separations (Bellman-Ford)."""
    frontier = list(after)
    for _ in range(len(lower)):
        # Propagate only from origins whose bounds changed. Within a pass
        # the updated bound is already available to later columns.
        changed: dict[Vertex, None] = {}
        for a in frontier:
            changed.pop(a, None)
            for b, distance in after[a]:
                candidate = lower[a] + distance
                if candidate.points - lower[b].points > 1e-8:
                    lower[b] = candidate
                    changed[b] = None
        if not changed:
            return
        frontier = list(changed)
    raise ColumnConflict(
        "Conflicting order or insufficient spacing between aligned nodes"
    )


@dataclass(frozen=True)
class Columns:
    """Each node has a fixed displacement from a shared column origin."""

    group: Mapping[Vertex, Vertex]
    shift: Mapping[Vertex, Length]
    before: Mapping[Vertex, Length]
    beyond: Mapping[Vertex, Length]
    gap: Length

    @classmethod
    def build(
        cls,
        columns: Mapping[str, str],
        shifts: Mapping[str, Length],
        breadth: Mapping[Vertex, Length],
        gap: Length,
    ) -> Columns:
        group = {
            key: columns.get(key, key) if isinstance(key, str) else key
            for key in breadth
        }
        shift = {
            k: shifts.get(k, pt(0)) if isinstance(k, str) else pt(0) for k in breadth
        }
        before = {k: breadth[k] / 2 - shift[k] for k in breadth}
        beyond = {k: breadth[k] / 2 + shift[k] for k in breadth}
        return cls(group, shift, before, beyond, gap)

    def separation(self, left: Vertex, right: Vertex) -> Length:
        """Signed minimum distance between two column origins for this pair."""
        return self.beyond[left] + self.before[right] + self.gap

    def recover_order(
        self,
        layers: Sequence[Sequence[Vertex]],
        orders: Sequence[Sequence[tuple[str, str]]],
    ) -> list[list[Vertex]]:
        """Separate actual overlaps when none of the preferred orders fit.

        Begin with only the authored inequalities. Free vertices and guides
        always fit outside the interval spanned by the constrained vertices.
        """
        mandatory: list[tuple[Vertex, Vertex]] = [
            pair for row in orders for pair in row
        ]
        # The order of independent components is free. Keep it consistent
        # across layers so solving one cannot create a cycle through another.
        component = components(self.group, chain(self.group.items(), mandatory))
        parts: dict[Vertex, dict[int, list[Vertex]]] = {}
        rules: dict[Vertex, list[tuple[Vertex, Vertex]]] = {}
        for a, b in mandatory:
            rules.setdefault(component[a], []).append((a, b))
        for i, (layer, order) in enumerate(zip(layers, orders)):
            self._check_capacity(layer, order)
            for v in layer:
                parts.setdefault(component[v], {}).setdefault(i, []).append(v)

        result: list[list[Vertex]] = [[] for row in layers]
        for part, by_layer in parts.items():
            rows = list(by_layer.values())
            if part in rules:
                rows = self._separate(rows, rules[part])
            for i, row in zip(by_layer, rows):
                result[i].extend(row)
        return result

    def _separate(
        self, rows: list[list[Vertex]], mandatory: list[tuple[Vertex, Vertex]]
    ) -> list[list[Vertex]]:
        preferred = {key: i for row in rows for i, key in enumerate(row)}
        pending = [mandatory]
        while pending:
            pairs = pending.pop()
            try:
                centers = self._earliest(rows, pairs)
            except ColumnConflict:
                continue
            trial = [sorted(row, key=centers.__getitem__) for row in rows]
            overlap = self._overlap(trial, centers)
            if overlap is None:
                return trial
            a, b = sorted(overlap, key=preferred.__getitem__)
            if self.group[a] != self.group[b]:
                # Any solution must separate this pair one way or the other.
                # Explore the preferred order first.
                pending.extend(([*pairs, (b, a)], [*pairs, (a, b)]))
        raise ColumnConflict(
            "Conflicting order or insufficient spacing between aligned nodes"
        )

    def _earliest(
        self, rows: list[list[Vertex]], pairs: list[tuple[Vertex, Vertex]]
    ) -> dict[Vertex, Length]:
        origins = {self.group[k]: pt(0) for row in rows for k in row}
        after: dict[Vertex, list[tuple[Vertex, Length]]] = {k: [] for k in origins}
        for left, right in pairs:
            after[self.group[left]].append(
                (self.group[right], self.separation(left, right))
            )
        _relax(origins, after)
        return {k: origins[self.group[k]] + self.shift[k] for row in rows for k in row}

    def _overlap(
        self, rows: list[list[Vertex]], centers: Mapping[Vertex, Length]
    ) -> tuple[Vertex, Vertex] | None:
        for row in rows:
            for a, b in zip(row, row[1:]):
                required = self.separation(a, b) + self.shift[b] - self.shift[a]
                if (required - (centers[b] - centers[a])).points > 1e-8:
                    return a, b
        return None

    def _check_capacity(
        self, row: Sequence[Vertex], orders: Sequence[tuple[str, str]]
    ) -> None:
        """Reject an overfull pinned interval without permuting its occupants."""
        pins: dict[Vertex, list[Vertex]] = {}
        for key in row:
            pins.setdefault(self.group[key], []).append(key)
        successors: dict[Vertex, list[Vertex]] = {}
        parents: dict[Vertex, list[Vertex]] = {}
        for a, b in orders:
            successors.setdefault(a, []).append(b)
            parents.setdefault(b, []).append(a)
        for peers in pins.values():
            for left, right in combinations(peers, 2):
                # All nodes reachable from left and leading to right are
                # mandatory occupants regardless of their relative order.
                interior = _reachable(left, successors) & _reachable(right, parents)
                shortfall = self.separation(left, right).points + fsum(
                    (self.before[v] + self.beyond[v] + self.gap).points
                    for v in interior
                )
                if shortfall > 1e-8:
                    raise ColumnConflict(
                        f"Insufficient spacing between aligned nodes {left!r} and {right!r}. "
                        f"The interval needs {shortfall:g} additional points"
                    )

    def fit(
        self, layers: Sequence[Sequence[Vertex]], cross: dict[Vertex, Length]
    ) -> None:
        """Fit preferred centers into the smallest span satisfying every row."""
        members: dict[Vertex, list[Vertex]] = {}
        for key in cross:
            members.setdefault(self.group[key], []).append(key)
        after: dict[Vertex, list[tuple[Vertex, Length]]] = {k: [] for k in members}
        pairs = []
        for row in layers:
            # A repeated column closes a cycle within this row. Sum its
            # separations here rather than relaxing the entire graph.
            cursor = pt(0)
            last = {self.group[row[0]]: cursor}
            for left, right in zip(row, row[1:]):
                a, b = self.group[left], self.group[right]
                distance = self.separation(left, right)
                cursor += distance
                if a != b and b in last and (cursor - last[b]).points > 1e-8:
                    raise ColumnConflict(
                        "Insufficient spacing in the proposed column order"
                    )
                last[b] = cursor
                if a == b:
                    if self.shift[left] == self.shift[right] or distance.points > 1e-8:
                        raise ColumnConflict(
                            f"Alignment requires {left!r} and {right!r} in different layers "
                            "or enough separation to preserve node spacing"
                        )
                    continue
                after[a].append((b, distance))
                pairs.append((a, b))
        earliest = {
            k: max(self.before[v] for v in nodes) for k, nodes in members.items()
        }
        extent = {k: max(self.beyond[v] for v in nodes) for k, nodes in members.items()}
        sequence = topological_order(list(members), pairs)
        if sequence is None:
            # Interleaving creates cycles in the collapsed order. Their signed
            # distances, rather than their existence, determine feasibility.
            _relax(earliest, after)
            span = max(earliest[k] + extent[k] for k in members)
            reverse: dict[Vertex, list[tuple[Vertex, Length]]] = {
                k: [] for k in reversed(members)
            }
            for a, links in after.items():
                for b, d in links:
                    reverse[b].append((a, d))
            _relax(extent, reverse)
            # Both extremes satisfy the inequalities, as does their midpoint.
            for key, column in self.group.items():
                cross[key] = (
                    earliest[column] + span - extent[column]
                ) / 2 + self.shift[key]
            return
        for a in sequence:
            for b, distance in after[a]:
                earliest[b] = max(earliest[b], earliest[a] + distance)
        span = max(earliest[k] + extent[k] for k in sequence)
        latest = {k: span - extent[k] for k in sequence}
        for a in reversed(sequence):
            for b, distance in after[a]:
                latest[a] = min(latest[a], latest[b] - distance)

        # Choose one center at a time, reserving room for every successor.
        for a in sequence:
            nodes = members[a]
            target = sum((cross[v] - self.shift[v] for v in nodes), pt(0)) / len(nodes)
            center = max(earliest[a], min(latest[a], target))
            for key in nodes:
                cross[key] = center + self.shift[key]
            for b, distance in after[a]:
                earliest[b] = max(earliest[b], center + distance)

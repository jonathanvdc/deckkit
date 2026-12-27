"""Fit rigid columns of aligned nodes to measured separation constraints."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from ..units import Length, pt
from ._ordering import Vertex, ordered


def _relax(
    lower: dict[Vertex, Length], after: Mapping[Vertex, list[tuple[Vertex, Length]]]
) -> None:
    """Longest-path lower bounds with signed separations (Bellman-Ford)."""
    for _ in range(len(lower)):
        changed = False
        for a, links in after.items():
            for b, distance in links:
                candidate = lower[a] + distance
                if (candidate - lower[b]).points > 1e-8:
                    lower[b] = candidate
                    changed = True
        if not changed:
            return
    raise ValueError("Conflicting order or insufficient spacing between aligned nodes")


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
            for left, right in zip(row, row[1:]):
                a, b = self.group[left], self.group[right]
                distance = self.separation(left, right)
                if a == b:
                    if self.shift[left] == self.shift[right] or distance.points > 1e-8:
                        raise ValueError(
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
        try:
            sequence = ordered(list(members), pairs)
        except ValueError:
            # Interleaving creates cycles in the collapsed order. Their signed
            # distances, rather than their existence, determine feasibility.
            _relax(earliest, after)
            span = max(earliest[k] + extent[k] for k in members)
            reverse: dict[Vertex, list[tuple[Vertex, Length]]] = {
                k: [] for k in members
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

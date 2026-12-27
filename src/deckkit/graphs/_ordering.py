"""Order successive layers without changing the graph's drawing order."""

from __future__ import annotations

from bisect import bisect_right, insort
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from heapq import heapify, heappop, heappush
from typing import TypeVar, Union

from ._constraints import cycle
from .layout import LayoutEdge

# Authored keys have already been normalized to strings. Integers denote
# zero-size waypoints used only when an edge skips one or more layers.
Vertex = Union[str, int]
_Key = TypeVar("_Key", bound=Vertex)


def ordered(row: list[_Key], pairs: Sequence[tuple[_Key, _Key]]) -> list[_Key]:
    result = topological_order(row, pairs)
    if result is None:
        path = " → ".join(repr(k) for k in cycle(pairs))
        raise ValueError(f"Conflicting order constraints: {path}")
    return result


def topological_order(
    row: list[_Key], pairs: Sequence[tuple[_Key, _Key]]
) -> list[_Key] | None:
    """Return a stable topological order, or None for a cyclic relation."""
    if not pairs:
        return row
    position = {key: i for i, key in enumerate(row)}
    following: dict[_Key, list[_Key]] = {key: [] for key in row}
    incoming = dict.fromkeys(row, 0)
    for a, b in pairs:
        following[a].append(b)
        incoming[b] += 1
    ready = [position[key] for key in row if not incoming[key]]
    heapify(ready)
    result = []
    while ready:
        key = row[heappop(ready)]
        result.append(key)
        for other in following[key]:
            incoming[other] -= 1
            if not incoming[other]:
                heappush(ready, position[other])
    return result if len(result) == len(row) else None


@dataclass(frozen=True)
class LayerGraph:
    layers: list[list[Vertex]]
    incoming: dict[Vertex, list[Vertex]]
    outgoing: dict[Vertex, list[Vertex]]
    guides: dict[str, list[int]]

    @classmethod
    def build(
        cls, ranks: Mapping[str, int], edges: tuple[LayoutEdge, ...]
    ) -> LayerGraph:
        layers: list[list[Vertex]] = [[] for _ in range(max(ranks.values()) + 1)]
        for key, rank in ranks.items():
            layers[rank].append(key)
        incoming: dict[Vertex, list[Vertex]] = {k: [] for k in ranks}
        outgoing: dict[Vertex, list[Vertex]] = {k: [] for k in ranks}
        guides: dict[str, list[int]] = {}
        index = 0
        # Adjacent parallel links count once for ordering. Long automatic
        # links each need their own channel through the intervening rows.
        adjacent: set[tuple[str, str]] = set()
        for edge in edges:
            source, target = edge.source, edge.target
            if ranks[target] == ranks[source] + 1:
                if (source, target) in adjacent:
                    continue
                adjacent.add((source, target))
            elif not edge.automatic:
                continue
            indices: list[int] = []
            previous: Vertex = source
            for rank in range(ranks[source] + 1, ranks[target]):
                layers[rank].append(index)
                indices.append(index)
                incoming[index] = [previous]
                outgoing[previous].append(index)
                outgoing[index] = []
                previous = index
                index += 1
            if indices:
                guides[edge.key] = indices
            incoming[target].append(previous)
            outgoing[previous].append(target)
        return cls(layers, incoming, outgoing, guides)

    def crossings(self) -> int:
        """Count inversions of endpoint order between adjacent layers."""
        count = 0
        for row, following in zip(self.layers, self.layers[1:]):
            positions = {key: i for i, key in enumerate(following)}
            seen: list[int] = []
            for key in row:
                # Compare a fan only to earlier fans, excluding shared endpoints.
                targets = [positions[v] for v in self.outgoing[key]]
                count += sum(len(seen) - bisect_right(seen, i) for i in targets)
                for i in targets:
                    insort(seen, i)
        return count

    def orderings(
        self, orders: Sequence[Sequence[tuple[str, str]]]
    ) -> tuple[LayerGraph, ...]:
        """Try crossing reduction, retaining the original legal order as a fallback."""
        initial = replace(
            self,
            layers=[ordered(row, pairs) for row, pairs in zip(self.layers, orders)],
        )
        score = initial.crossings()
        if not score:
            return (initial,)
        trial = replace(initial, layers=initial.layers.copy())
        best = initial
        for _ in range(4):
            for reverse in (False, True):
                neighbors = self.outgoing if reverse else self.incoming
                rows = (
                    range(len(trial.layers) - 2, -1, -1)
                    if reverse
                    else range(1, len(trial.layers))
                )
                for i in rows:
                    previous = trial.layers[i + 1 if reverse else i - 1]
                    positions = {key: j for j, key in enumerate(previous)}
                    row = trial.layers[i]
                    means = {
                        key: sum(positions[n] for n in neighbors[key])
                        / len(neighbors[key])
                        if neighbors[key]
                        else j
                        for j, key in enumerate(row)
                    }
                    candidate = sorted(row, key=means.__getitem__)
                    trial.layers[i] = ordered(candidate, orders[i])
                current = trial.crossings()
                if current < score:
                    best = replace(trial, layers=trial.layers.copy())
                    score = current
                    if not score:
                        return best, initial
        return (initial,) if best is initial else (best, initial)

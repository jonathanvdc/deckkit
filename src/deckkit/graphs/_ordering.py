"""Order successive layers without changing the graph's drawing order."""

from __future__ import annotations

from bisect import bisect_right, insort
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Union

# Authored keys have already been normalized to strings. Integers denote
# zero-size waypoints used only when an edge skips one or more layers.
Vertex = Union[str, int]


@dataclass
class LayerGraph:
    layers: list[list[Vertex]]
    incoming: dict[Vertex, list[Vertex]]
    outgoing: dict[Vertex, list[Vertex]]
    guides: dict[tuple[str, str], list[int]]

    @classmethod
    def build(
        cls, ranks: Mapping[str, int], edges: tuple[tuple[str, str], ...]
    ) -> LayerGraph:
        layers: list[list[Vertex]] = [[] for _ in range(max(ranks.values()) + 1)]
        for key, rank in ranks.items():
            layers[rank].append(key)
        incoming: dict[Vertex, list[Vertex]] = {k: [] for k in ranks}
        outgoing: dict[Vertex, list[Vertex]] = {k: [] for k in ranks}
        guides: dict[tuple[str, str], list[int]] = {}
        index = 0
        # Parallel edges occupy one channel while keeping separate drawables.
        for source, target in dict.fromkeys(edges):
            previous: Vertex = source
            for rank in range(ranks[source] + 1, ranks[target]):
                layers[rank].append(index)
                guides.setdefault((source, target), []).append(index)
                incoming[index] = [previous]
                outgoing[previous].append(index)
                outgoing[index] = []
                previous = index
                index += 1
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

    def reduce_crossings(self) -> None:
        """Sweep both ways, keeping declaration order on tied crossing counts."""
        score = self.crossings()
        if not score:
            return
        best = self.layers.copy()
        for _ in range(4):
            for reverse in (False, True):
                neighbors = self.outgoing if reverse else self.incoming
                rows = (
                    range(len(self.layers) - 2, -1, -1)
                    if reverse
                    else range(1, len(self.layers))
                )
                for i in rows:
                    previous = self.layers[i + 1 if reverse else i - 1]
                    positions = {key: j for j, key in enumerate(previous)}
                    row = self.layers[i]
                    means = {
                        key: sum(positions[n] for n in neighbors[key])
                        / len(neighbors[key])
                        if neighbors[key]
                        else j
                        for j, key in enumerate(row)
                    }
                    self.layers[i] = sorted(row, key=means.__getitem__)
                current = self.crossings()
                if current < score:
                    best = self.layers.copy()
                    score = current
                    if not score:
                        return
        self.layers = best

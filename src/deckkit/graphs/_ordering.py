"""Order successive layers without changing the graph's drawing order."""

from __future__ import annotations

from bisect import bisect_left, bisect_right, insort
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass, replace
from heapq import heapify, heappop, heappush
from typing import TypeVar, Union

from ._constraints import cycle
from .layout import LayoutEdge

# Authored keys have already been normalized to strings. Integers denote
# zero-size waypoints used only when an edge skips one or more layers.
Vertex = Union[str, int]
_MAX_EXACT_WIDTH = 9
_MAX_REFINEMENT_PASSES = 6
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
        improved = best._refine(orders)
        refined_score = improved.crossings()
        if best is not initial and refined_score:
            # The one-sided sweep can commit to a local minimum. Keep
            # declaration order as an independent seed when that happens.
            alternative = initial._refine(orders)
            other = alternative.crossings()
            if other < refined_score:
                improved, refined_score = alternative, other
        if refined_score < score:
            return (improved, initial) if best is initial else (improved, best, initial)
        return (initial,) if best is initial else (best, initial)

    def _refine(self, orders: Sequence[Sequence[tuple[str, str]]]) -> LayerGraph:
        """Consider both neighbors when a one-sided barycenter sweep stalls."""
        layers = list(self.layers)
        pos = {v: i for row in layers for i, v in enumerate(row)}
        # Only the rows neighboring a changed order can acquire new
        # crossing costs. Bound repeated sweeps for long chains of ranks.
        pending = set(range(len(layers)))
        for sweep in range(_MAX_REFINEMENT_PASSES):
            if not pending:
                break
            for i in sorted(pending, reverse=bool(sweep % 2)):
                pending.discard(i)
                row = layers[i]
                if len(row) < 2:
                    continue
                parents = [sorted(pos[k] for k in self.incoming[v]) for v in row]
                children = [sorted(pos[k] for k in self.outgoing[v]) for v in row]
                improved = _refine_row(row, orders[i], parents, children)
                if improved != row:
                    layers[i] = improved
                    pos.update({v: j for j, v in enumerate(improved)})
                    pending.update(j for j in (i - 1, i + 1) if 0 <= j < len(layers))
                    if len(row) > _MAX_EXACT_WIDTH:
                        pending.add(i)
        return replace(self, layers=layers)


def _refine_row(
    row: list[Vertex],
    pairs: Sequence[tuple[str, str]],
    parents: list[list[int]],
    children: list[list[int]],
) -> list[Vertex]:
    """Minimize inversions against fixed neighbors with stable tie breaking."""
    index = {key: i for i, key in enumerate(row)}
    required = {(index[a], index[b]) for a, b in pairs}

    def cost(i: int, j: int) -> int:
        # Shared endpoints never cross, so count strictly earlier neighbors.
        return sum(
            bisect_left(fan[j], p) for fan in (parents, children) for p in fan[i]
        )

    n = len(row)
    if n > _MAX_EXACT_WIDTH:
        # Adjacent swaps preserve transitive precedence if no explicit
        # relation links the two neighbors. Bound the work for wide ranks.
        order = list(range(n))
        for k in range(n - 1):
            a, b = order[k], order[k + 1]
            if (a, b) not in required and cost(b, a) < cost(a, b):
                order[k], order[k + 1] = b, a
        return [row[i] for i in order]

    costs = [[cost(i, j) for j in range(n)] for i in range(n)]
    # No subset search is needed when every pair already contributes
    # its smallest possible cost or is constrained to its current order.
    if not any(
        costs[j][i] < costs[i][j] and (i, j) not in required
        for j in range(n)
        for i in range(j)
    ):
        return row
    before = [0] * n
    for a, b in required:
        before[b] |= 1 << a
    # All prefixes containing the same set incur the same future costs.
    # Keep only the cheapest legal prefix per subset. Lexicographic ties
    # preserve the current order when crossings cannot be improved.
    choices: dict[int, tuple[int, tuple[int, ...]]] = {0: (0, ())}
    for mask in range((1 << n) - 1):
        if mask not in choices:
            continue
        total, prefix = choices[mask]
        for j in range(n):
            bit = 1 << j
            if mask & bit or before[j] & ~mask:
                continue
            candidate = (total + sum(costs[i][j] for i in prefix), (*prefix, j))
            target = mask | bit
            if target not in choices or candidate < choices[target]:
                choices[target] = candidate
    return [row[i] for i in choices[(1 << n) - 1][1]]


class RowPrecedence:
    """Mandatory occupants of intervals, independent of a chosen total order."""

    def __init__(self, pairs: Sequence[tuple[str, str]]):
        self.successors: dict[str, set[str]] = {}
        self.parents: dict[str, set[str]] = {}
        for a, b in pairs:
            self.successors.setdefault(a, set()).add(b)
            self.parents.setdefault(b, set()).add(a)

    @staticmethod
    def _reachable(start: str, links: Mapping[str, set[str]]) -> set[str]:
        reached: set[str] = set()
        pending = [start]
        while pending:
            for key in links.get(pending.pop(), ()):
                if key not in reached:
                    reached.add(key)
                    pending.append(key)
        return reached

    def between(self, left: str, right: str) -> set[str]:
        return self._reachable(left, self.successors) & self._reachable(
            right, self.parents
        )

    def inclusive_intervals(
        self, inclusive: Sequence[tuple[str, str]]
    ) -> Iterator[tuple[str, str, set[str]]]:
        """Direct intervals with an end that permits coincident centers.

        These bounds can form cycles. Keep them out of the strict ordering.
        """
        seen: set[tuple[str, str]] = set()
        for a, b in inclusive:
            for left, right in (
                *((a, k) for k in sorted(self.successors.get(b, ()))),
                *((k, b) for k in sorted(self.parents.get(a, ()))),
            ):
                if (left, right) in seen:
                    continue
                seen.add((left, right))
                interior = self.successors[left] & self.parents[right]
                if len(interior) > 1:
                    yield left, right, interior

    def branching_intervals(self) -> Iterator[tuple[str, str, set[str]]]:
        """Find strict forks and joins, omitting transitive shortcuts."""
        keys = list(dict.fromkeys([*self.successors, *self.parents]))
        pairs = [
            (left, right)
            for left, rights in self.successors.items()
            for right in rights
        ]
        ordered_keys = topological_order(keys, pairs)
        if ordered_keys is None or all(
            right in self.successors.get(left, ())
            for left, right in zip(ordered_keys, ordered_keys[1:])
        ):
            return
        # A shortcut in a chain is not a fork. If the earliest child
        # reaches all its peers then all other outgoing links are redundant.
        forks = self._branches(self.successors, ordered_keys)
        joins = self._branches(self.parents, ordered_keys[::-1])
        for left in forks:
            after = self._reachable(left, self.successors)
            for right in joins:
                if right in after:
                    interior = after & self._reachable(right, self.parents)
                    if len(interior) > 1:
                        yield left, right, interior

    @staticmethod
    def _branches(links: Mapping[str, set[str]], order: list[str]) -> list[str]:
        position = {key: i for i, key in enumerate(order)}
        result = []
        for key, peers in links.items():
            if len(peers) < 2:
                continue
            first = min(peers, key=position.__getitem__)
            remaining = peers - {first}
            seen = set()
            stack = [first]
            while stack and remaining:
                current = stack.pop()
                if current not in seen:
                    seen.add(current)
                    neighbors = links.get(current, ())
                    remaining.difference_update(neighbors)
                    stack.extend(neighbors)
            if remaining:
                result.append(key)
        return result

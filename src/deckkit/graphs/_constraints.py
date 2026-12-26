"""Compile authored constraints into relations for each placement stage."""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from graphlib import CycleError, TopologicalSorter
from typing import TypeVar, Union

from ..units import Length, pt
from .constraints import (
    AlignCenters,
    AlignPorts,
    LayerGap,
    LayerOrder,
    SameLayer,
    _groups,
)
from .layout import GraphLayoutContext

Constraint = Union[SameLayer, LayerGap, LayerOrder, AlignCenters, AlignPorts]
_Group = TypeVar("_Group")
_Key = TypeVar("_Key", bound=Union[str, int])


def cycle(pairs: Sequence[tuple[_Key, _Key]]) -> list[_Key]:
    """Recover a concrete contradiction only on the error path."""
    sorter: TopologicalSorter[_Key] = TopologicalSorter()
    for left, right in pairs:
        sorter.add(right, left)
    try:
        sorter.prepare()
    except CycleError as exc:
        return list(exc.args[1])
    raise AssertionError("Expected a cycle")


def _columns(
    context: GraphLayoutContext,
    rules: Sequence[AlignCenters | AlignPorts],
    vertical: bool,
) -> tuple[dict[str, str], dict[str, Length]]:
    """Find the relative centers required by overlapping alignment rules."""
    neighbors: dict[str, list[tuple[str, Length]]] = {}
    for rule in rules:
        offsets = []
        if isinstance(rule, AlignPorts):
            for port in rule.ports:
                p = context.port_position(port)
                center = context.nodes[port.node].reserved.center
                offsets.append(p.x - center.x if vertical else p.y - center.y)
        else:
            offsets = [pt(0)] * len(rule.keys)
        first = rule.keys[0]
        for key, offset in zip(rule.keys[1:], offsets[1:]):
            # center[key] + offset == center[first] + offsets[0]
            delta = offsets[0] - offset
            neighbors.setdefault(first, []).append((key, delta))
            neighbors.setdefault(key, []).append((first, -delta))

    columns = {}
    shifts = {}
    for root in neighbors:
        if root in columns:
            continue
        columns[root] = root
        shifts[root] = pt(0)
        pending = [root]
        while pending:
            key = pending.pop()
            for other, delta in neighbors[key]:
                expected = shifts[key] + delta
                if other in columns:
                    if abs((shifts[other] - expected).points) > 1e-8:
                        raise ValueError(
                            f"Conflicting alignments for {key!r} and {other!r}"
                        )
                    continue
                columns[other] = root
                shifts[other] = expected
                pending.append(other)
    return columns, shifts


@dataclass(frozen=True)
class Constraints:
    ranks: Mapping[str, str]
    distances: list[tuple[str, str, int]]
    precedence: list[tuple[str, str]]
    columns: Mapping[str, str]
    shifts: Mapping[str, Length]

    @classmethod
    def compile(
        cls,
        context: GraphLayoutContext,
        rules: Sequence[Constraint],
        *,
        vertical: bool = True,
    ) -> Constraints:
        nodes = context.nodes
        same = []
        aligned = []
        distances = []
        precedence: list[tuple[str, str]] = []
        for rule in rules:
            rule._check(nodes)
            if isinstance(rule, SameLayer):
                same.append(rule)
            elif isinstance(rule, LayerGap):
                distances.append((rule.keys[0], rule.keys[1], rule.minimum))
            elif isinstance(rule, LayerOrder):
                precedence.extend(rule._pairs())
            else:
                aligned.append(rule)
        columns, shifts = _columns(context, aligned, vertical)
        return cls(_groups(nodes, same), distances, precedence, columns, shifts)

    def orders(
        self, group: Callable[[str], _Group], requirement: str
    ) -> dict[_Group, list[tuple[str, str]]]:
        result: dict[_Group, list[tuple[str, str]]] = {}
        for a, b in self.precedence:
            row = group(a)
            if row != group(b):
                raise ValueError(f"LayerOrder requires {a!r} and {b!r} {requirement}")
            result.setdefault(row, []).append((a, b))
        return result

    def layer_orders(
        self, rows: Mapping[str, int], declared: bool
    ) -> list[list[tuple[str, str]]]:
        orders = self.orders(
            rows.__getitem__, "in the same layer. Use SameLayer to group them"
        )
        if declared:
            previous: dict[int, str] = {}
            for key, row in rows.items():
                if row in previous:
                    orders.setdefault(row, []).append((previous[row], key))
                previous[row] = key
        return [orders.get(i, []) for i in range(max(rows.values()) + 1)]

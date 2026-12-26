"""Compile authored constraints into relations for each placement stage."""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from graphlib import CycleError, TopologicalSorter
from typing import TypeVar, Union

from .constraints import AlignCenters, LayerGap, LayerOrder, SameLayer, _groups

Constraint = Union[SameLayer, LayerGap, LayerOrder, AlignCenters]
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


@dataclass(frozen=True)
class Constraints:
    ranks: Mapping[str, str]
    distances: list[tuple[str, str, int]]
    precedence: list[tuple[str, str]]
    columns: Mapping[str, str]

    @classmethod
    def compile(
        cls, nodes: Mapping[str, object], rules: Sequence[Constraint]
    ) -> Constraints:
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
        columns = _groups((key for rule in aligned for key in rule.keys), aligned)
        return cls(_groups(nodes, same), distances, precedence, columns)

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

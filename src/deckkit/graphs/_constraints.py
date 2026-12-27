"""Compile authored constraints into relations for each placement stage."""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from graphlib import CycleError, TopologicalSorter
from typing import TypeVar, Union

from ..constraints import Below, Pin, PositionConstraint, Relation, RightOf, Term
from ..units import Length, pt
from .constraints import (
    Align,
    LayerGap,
    LayerOrder,
    SameLayer,
)
from .layout import GraphLayoutContext

Constraint = Union[SameLayer, LayerGap, LayerOrder, Align, PositionConstraint]
_Group = TypeVar("_Group")
_Key = TypeVar("_Key", bound=Union[str, int])


def components(
    keys: Iterable[_Key], pairs: Iterable[tuple[_Key, _Key]]
) -> dict[_Key, _Key]:
    """Collapse connected keys, preserving their original declaration order."""
    parent = {key: key for key in keys}

    def root(key: _Key) -> _Key:
        while parent[key] != key:
            parent[key] = parent[parent[key]]
            key = parent[key]
        return key

    for left, right in pairs:
        parent[root(right)] = root(left)
    return {key: root(key) for key in parent}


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
class ConflictPath:
    """One cycle through collapsed groups, expressed in authored node names."""

    start: str
    end: str
    path: str
    distance: int

    @classmethod
    def find(
        cls, groups: Mapping[str, str], links: Iterable[tuple[str, str, int]]
    ) -> ConflictPath:
        arcs: dict[tuple[str, str], tuple[str, str, int]] = {}
        for source, target, distance in links:
            key = groups[source], groups[target]
            if key not in arcs or distance > arcs[key][2]:
                arcs[key] = (source, target, distance)
        chain = cycle(list(arcs))
        steps = [arcs[pair] for pair in zip(chain, chain[1:])]
        # Start at an equality hop so the endpoints expose the contradiction.
        for i, (source, _, _) in enumerate(steps):
            if source != steps[i - 1][1]:
                steps = steps[i:] + steps[:i]
                break
        start = previous = steps[0][0]
        path = [repr(start)]
        for source, target, _ in steps:
            if source != previous:
                path.append(f" = {source!r}")
            path.append(f" → {target!r}")
            previous = target
        return cls(start, previous, "".join(path), sum(d for _, _, d in steps))


def _alignments(
    context: GraphLayoutContext,
    rule: Align,
    vertical: bool,
) -> Iterable[tuple[str, str, Length]]:
    offsets = []
    for target in rule.targets:
        if isinstance(target, str):
            offsets.append(pt(0))
        else:
            p = context.port_position(target)
            center = context.nodes[target.node].reserved.center
            offsets.append(p.x - center.x if vertical else p.y - center.y)
    for key, offset in zip(rule.keys[1:], offsets[1:]):
        # center[key] + offset == center[first] + offsets[0]
        yield rule.keys[0], key, offsets[0] - offset


def _columns(
    pairs: Sequence[tuple[str, str, Length]],
) -> tuple[dict[str, str], dict[str, Length]]:
    """Find the relative centers required by overlapping alignment rules."""
    neighbors: dict[str, list[tuple[str, Length]]] = {}
    for first, key, delta in pairs:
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
    positions: tuple[PositionConstraint, ...]
    pins: Mapping[str, Length]
    separations: tuple[tuple[str, str], ...]

    @classmethod
    def compile(
        cls,
        context: GraphLayoutContext,
        rules: Sequence[Constraint],
        *,
        vertical: bool = True,
    ) -> Constraints:
        nodes = context.nodes
        same: list[tuple[str, str]] = []
        aligned = []
        distances = []
        precedence: list[tuple[str, str]] = []
        positions: list[PositionConstraint] = []
        pins: dict[str, Length] = {}
        separations: list[tuple[str, str]] = []
        for rule in rules:
            if not isinstance(rule, (SameLayer, LayerGap, LayerOrder, Align)):
                positions.append(rule)
                if (
                    isinstance(rule, Pin)
                    and rule.strength == "required"
                    and str(rule.key) in nodes
                ):
                    value = rule.x if vertical else rule.y
                    if value is not None:
                        box = nodes[str(rule.key)].reserved
                        offset = (
                            box.width * (rule.anchor.x - 0.5)
                            if vertical
                            else box.height * (rule.anchor.y - 0.5)
                        )
                        pins[str(rule.key)] = value - offset
                if (
                    isinstance(rule, (RightOf, Below))
                    and rule.strength == "required"
                    and rule.gap >= pt(0)
                    and rule.axis == ("x" if vertical else "y")
                ):
                    separations.append((str(rule.reference), str(rule.key)))
                continue
            rule._check(nodes)
            if isinstance(rule, SameLayer):
                same.extend((rule.keys[0], k) for k in rule.keys[1:])
            elif isinstance(rule, LayerGap):
                distances.append((rule.keys[0], rule.keys[1], rule.minimum))
            elif isinstance(rule, LayerOrder):
                precedence.extend(rule._pairs())
            else:
                for a, b, delta in _alignments(context, rule, vertical):
                    if rule.strength == "required":
                        aligned.append((a, b, delta))
                    else:
                        positions.append(
                            Relation(
                                "x" if vertical else "y",
                                (Term(b), Term(a, -1)),
                                value=delta,
                                strength=rule.strength,
                            )
                        )
        columns, shifts = _columns(aligned)
        return cls(
            components(nodes, same),
            distances,
            precedence,
            columns,
            shifts,
            tuple(positions),
            pins,
            tuple(separations),
        )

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
        # Absolute pins and directional gaps already imply a sibling
        # order. Encode it before optimizing crossings to avoid a spurious
        # conflict in the subsequent continuous solve.
        for a, b in self.separations:
            if a in rows and rows[a] == rows.get(b):
                orders.setdefault(rows[a], []).append((a, b))
        previous: dict[int, str] = {}
        for key in sorted(self.pins, key=self.pins.__getitem__):
            row = rows[key]
            if row in previous and self.pins[key] != self.pins[previous[row]]:
                orders.setdefault(row, []).append((previous[row], key))
            previous[row] = key
        if declared:
            previous.clear()
            for key, row in rows.items():
                if row in previous:
                    orders.setdefault(row, []).append((previous[row], key))
                previous[row] = key
        return [orders.get(i, []) for i in range(max(rows.values()) + 1)]

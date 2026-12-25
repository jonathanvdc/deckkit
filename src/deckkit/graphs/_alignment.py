"""Keep selected node centers aligned while preserving measured clearances."""

from __future__ import annotations

from collections.abc import Mapping, Sequence

from ..units import Length, pt
from ._ordering import Vertex, ordered
from .constraints import AlignCenters, _groups


def align_orders(
    rules: Sequence[AlignCenters],
    rows: Mapping[str, int],
    orders: list[list[tuple[str, str]]],
) -> dict[str, str]:
    """Give shared columns a consistent relative order across layers."""
    groups = _groups(rows, rules)
    columns = {key: groups[key] for rule in rules for key in rule.keys}

    # Include unaligned nodes here: a < b < c implies a < c even when
    # only a and c belong to shared columns.
    pairs = [(groups[a], groups[b]) for row in orders for a, b in row]
    priority = ordered(list(dict.fromkeys(groups.values())), pairs)
    index = {group: i for i, group in enumerate(priority)}
    by_row: dict[int, list[str]] = {}
    for key in columns:
        by_row.setdefault(rows[key], []).append(key)
    for row, keys in by_row.items():
        keys.sort(key=lambda k: index[columns[k]])
        for left, right in zip(keys, keys[1:]):
            if columns[left] == columns[right]:
                raise ValueError(
                    f"AlignCenters requires {left!r} and {right!r} in different layers"
                )
            orders[row].append((left, right))
    return columns


def align_centers(
    layers: Sequence[Sequence[Vertex]],
    columns: Mapping[str, str],
    cross: dict[Vertex, Length],
    breadth: Mapping[Vertex, Length],
    gap: Length,
) -> None:
    """Fit preferred centers into the smallest span satisfying every row."""
    # Collapse aligned nodes into a single variable. Every adjacent pair
    # supplies a lower bound on the distance between two variables.
    group: dict[Vertex, Vertex] = {
        key: columns.get(key, key) if isinstance(key, str) else key for key in cross
    }
    members: dict[Vertex, list[Vertex]] = {}
    for key, column in group.items():
        members.setdefault(column, []).append(key)
    after: dict[Vertex, list[tuple[Vertex, Length]]] = {k: [] for k in members}
    pairs = []
    for row in layers:
        for left, right in zip(row, row[1:]):
            a, b = group[left], group[right]
            after[a].append((b, (breadth[left] + breadth[right]) / 2 + gap))
            pairs.append((a, b))
    sequence = ordered(list(members), pairs)
    half = {k: max(breadth[v] for v in nodes) / 2 for k, nodes in members.items()}
    earliest = half.copy()
    for a in sequence:
        for b, distance in after[a]:
            earliest[b] = max(earliest[b], earliest[a] + distance)
    span = max(earliest[k] + half[k] for k in sequence)
    latest = {k: span - half[k] for k in sequence}
    for a in reversed(sequence):
        for b, distance in after[a]:
            latest[a] = min(latest[a], latest[b] - distance)

    # Choose one center at a time, reserving room for every successor.
    for a in sequence:
        nodes = members[a]
        target = sum((cross[v] for v in nodes), pt(0)) / len(nodes)
        center = max(earliest[a], min(latest[a], target))
        for key in nodes:
            cross[key] = center
        for b, distance in after[a]:
            earliest[b] = max(earliest[b], center + distance)

"""Keep selected centers and ports aligned while preserving measured clearances."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import replace

from ..units import Length, pt
from ._columns import ColumnConflict, Columns
from ._constraints import ConflictPath
from ._ordering import LayerGraph, Vertex, topological_order


def _column_orders(
    graph: LayerGraph,
    columns: Mapping[str, str],
    shifts: Mapping[str, Length],
    rows: Mapping[str, int],
    orders: list[list[tuple[str, str]]],
) -> list[LayerGraph]:
    """Compare consistent column orders, keeping every hard precedence."""
    # Only equal coordinates are the same column for ordering. Ports at
    # different offsets can straddle another node or a routing channel.
    groups = {key: key for key in rows}
    representatives: dict[tuple[str, Length], str] = {}
    for key, column in columns.items():
        groups[key] = representatives.setdefault((column, shifts[key]), key)
    # Include precedence via unaligned nodes, e.g. a < b < c.
    relations = [pair for row in orders for pair in row]
    declared = list(dict.fromkeys(groups.values()))
    by_row: dict[int, list[str]] = {}
    for key in columns:
        by_row.setdefault(rows[key], []).append(key)
    for keys in by_row.values():
        siblings: dict[str, list[str]] = {}
        for k in keys:
            siblings.setdefault(columns[k], []).append(k)
        for peers in siblings.values():
            peers.sort(key=shifts.__getitem__)
            relations.extend(zip(peers, peers[1:]))

    pairs = [(groups[a], groups[b]) for a, b in relations if groups[a] != groups[b]]

    candidates: list[LayerGraph] = []

    def candidate(priority: list[str]) -> None:
        # Move the members of each column together, then let ordinary
        # sweeps place unaligned vertices and routing guides around them.
        feasible = topological_order(priority, pairs)
        if feasible is None:
            conflict = ConflictPath.find(
                groups, ((a, b, 1) for a, b in relations if groups[a] != groups[b])
            )
            raise ValueError(
                f"Conflicting order constraints on aligned nodes: {conflict.path}"
            )
        index = {group: i for i, group in enumerate(feasible)}
        fixed = [row.copy() for row in orders]
        for row, shared in by_row.items():
            keys = sorted(shared, key=lambda k: (index[groups[k]], shifts[k]))
            fixed[row].extend(zip(keys, keys[1:]))
        for item in graph.orderings(fixed):
            if all(item.layers != other.layers for other in candidates):
                candidates.append(item)

    def score(graph: LayerGraph) -> tuple[int, int, float]:
        # Relative horizontal travel estimates edge length before sizing.
        pos = _relative_positions(graph)
        travel = sum(abs(pos[k] - pos[n]) for k in pos for n in graph.outgoing[k])
        turns = sum(
            pos[a] != pos[b]
            for path in graph.guides.values()
            for a, b in zip(path, path[1:])
        )
        return graph.crossings(), turns, travel

    candidate(declared)
    if all(len(shared) < 2 for shared in by_row.values()):
        return candidates
    # Pool neighbor preferences across every occurrence of each column.
    # Internal links never vote against moving their own column.
    for neighbors in (graph.incoming, graph.outgoing):
        pos = _relative_positions(min(candidates, key=score))
        votes: dict[str, list[float]] = {g: [] for g in declared}
        fallback: dict[str, list[float]] = {g: [] for g in declared}
        for key, group in groups.items():
            fallback[group].append(pos[key])
            votes[group].extend(
                pos[n]
                for n in neighbors[key]
                if isinstance(n, int) or groups[n] != group
            )
        priority = sorted(
            declared,
            key=lambda g: (
                sum(votes[g]) / len(votes[g])
                if votes[g]
                else sum(fallback[g]) / len(fallback[g])
            ),
        )
        candidate(priority)
    return sorted(candidates, key=score)


def _relative_positions(graph: LayerGraph) -> dict[Vertex, float]:
    return {
        key: (i + 0.5) / len(row) for row in graph.layers for i, key in enumerate(row)
    }


def _fit_offsets(targets: list[float], room: float) -> list[float]:
    """Fit nondecreasing offsets by pooling adjacent out-of-order blocks."""
    blocks: list[tuple[float, int]] = []
    for total in targets:
        count = 1
        while blocks and blocks[-1][0] / blocks[-1][1] > total / count:
            previous, size = blocks.pop()
            total += previous
            count += size
        blocks.append((total, count))
    return [
        max(0.0, min(room, total / count))
        for total, count in blocks
        for _ in range(count)
    ]


def _align(
    graph: LayerGraph, breadth: Mapping[Vertex, Length], gap: Length
) -> dict[Vertex, Length]:
    """Move nodes toward their neighbors within the widest layer's span."""
    base = {}
    widths = []
    for layer in graph.layers:
        cursor = 0.0
        for key in layer:
            base[key] = cursor + breadth[key].points / 2
            cursor += breadth[key].points + gap.points
        widths.append(cursor - gap.points)
    span = max(widths)
    cross = {
        k: base[k] + (span - width) / 2
        for layer, width in zip(graph.layers, widths)
        for k in layer
    }
    neighbors = {k: graph.incoming[k] + graph.outgoing[k] for k in cross}

    # In a tightly packed layer, shifting a node right requires at least
    # the same shift for every following node. Fit those shifts together.
    rows = list(zip(graph.layers, widths))
    for _ in range(4):
        for layer, width in rows:
            if width == span:
                continue
            targets = []
            for key in layer:
                adjacent = neighbors[key]
                target = (
                    sum(cross[n] for n in adjacent) / len(adjacent)
                    if adjacent
                    else cross[key]
                )
                targets.append(target - base[key])
            for key, offset in zip(layer, _fit_offsets(targets, span - width)):
                cross[key] = base[key] + offset
        rows.reverse()
    return {k: pt(x) for k, x in cross.items()}


def _straighten(
    graph: LayerGraph,
    cross: dict[Vertex, Length],
    breadth: Mapping[Vertex, Length],
    gap: Length,
) -> None:
    """Use a single track if it clears the neighbors in every skipped layer."""
    slots = {
        key: (row, i)
        for row in graph.layers
        for i, key in enumerate(row)
        if isinstance(key, int)
    }
    origin = min(cross[key] - breadth[key] / 2 for key in cross)
    span = max(cross[key] + breadth[key] / 2 for key in cross)
    for indices in graph.guides.values():
        if len(indices) < 2:
            continue
        left, right = origin, span
        for key in indices:
            row, i = slots[key]
            if i:
                previous = row[i - 1]
                left = max(left, cross[previous] + breadth[previous] / 2 + gap)
            if i + 1 < len(row):
                following = row[i + 1]
                right = min(right, cross[following] - breadth[following] / 2 - gap)
        if left <= right:
            target = sum((cross[k] for k in indices), pt(0)) / len(indices)
            for key in indices:
                cross[key] = min(right, max(left, target))


def coordinates(
    graph: LayerGraph,
    breadth: Mapping[Vertex, Length],
    gap: Length,
    columns: Mapping[str, str],
    shifts: Mapping[str, Length],
    rows: Mapping[str, int],
    orders: list[list[tuple[str, str]]],
) -> tuple[LayerGraph, dict[Vertex, Length]]:
    """Order and fit measured rows, then straighten available guide tracks."""
    if columns:
        geometry = Columns.build(columns, shifts, breadth, gap)
        candidates = _column_orders(graph, columns, shifts, rows, orders)
        for trial in candidates:
            cross = _align(trial, breadth, gap)
            try:
                geometry.fit(trial.layers, cross)
            except ColumnConflict:
                if not any(v != pt(0) for v in shifts.values()):
                    raise
                continue
            graph = trial
            break
        else:
            layers = geometry.recover_order(candidates[0].layers, orders)
            graph = replace(graph, layers=layers)
            cross = _align(graph, breadth, gap)
            geometry.fit(layers, cross)
    else:
        graph = graph.orderings(orders)[0]
        cross = _align(graph, breadth, gap)
    if graph.guides:
        _straighten(graph, cross, breadth, gap)
    return graph, cross

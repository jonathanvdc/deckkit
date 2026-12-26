"""Keep selected centers and ports aligned while preserving measured clearances."""

from __future__ import annotations

from collections.abc import Mapping, Sequence

from ..units import Length, pt
from ._ordering import LayerGraph, Vertex, ordered


def _order_columns(
    graph: LayerGraph,
    columns: Mapping[str, str],
    shifts: Mapping[str, Length],
    rows: Mapping[str, int],
    orders: list[list[tuple[str, str]]],
    *,
    compact: bool,
) -> None:
    """Compare consistent column orders, keeping every hard precedence."""
    # Only equal coordinates are the same column for ordering. Ports at
    # different offsets can straddle another node or a routing channel.
    groups = {key: key for key in rows}
    representatives: dict[tuple[str, Length], str] = {}
    for key, column in columns.items():
        groups[key] = representatives.setdefault(
            (column, pt(0) if compact else shifts[key]), key
        )
    # Include precedence via unaligned nodes, e.g. a < b < c.
    pairs = [
        (groups[a], groups[b])
        for row in orders
        for a, b in row
        if groups[a] != groups[b]
    ]
    declared = list(dict.fromkeys(groups.values()))
    by_row: dict[int, list[str]] = {}
    for key in columns:
        by_row.setdefault(rows[key], []).append(key)
    repeated = {
        row
        for row, keys in by_row.items()
        if len({groups[k] for k in keys}) < len(keys)
    }

    if not compact:
        for keys in by_row.values():
            siblings: dict[str, list[str]] = {}
            for k in keys:
                siblings.setdefault(columns[k], []).append(k)
            for peers in siblings.values():
                peers.sort(key=shifts.__getitem__)
                pairs.extend(
                    (groups[a], groups[b])
                    for a, b in zip(peers, peers[1:])
                    if groups[a] != groups[b]
                )

    initial = graph.layers.copy()

    def candidate(priority: list[str]) -> tuple[int, int, float]:
        # Move the members of each column together, then let ordinary
        # sweeps place unaligned vertices and routing guides around them.
        feasible = ordered(priority, pairs)
        index = {group: i for i, group in enumerate(feasible)}
        fixed = [row.copy() for row in orders]
        for row, shared in by_row.items():
            keys = sorted(shared, key=lambda k: (index[groups[k]], shifts[k]))
            fixed[row].extend(zip(keys, keys[1:]))
        graph.layers = initial.copy()
        graph.reduce_crossings(fixed)
        # Separate ports on one parent can fix the positions of several
        # siblings. Keep them together so no guide splits a rigid block.
        for row in repeated:
            blocks: dict[Vertex, list[Vertex]] = {}
            for v in graph.layers[row]:
                group = groups[v] if isinstance(v, str) else v
                blocks.setdefault(group, []).append(v)
            constraints: list[tuple[Vertex, Vertex]] = [
                (groups[a], groups[b]) for a, b in fixed[row] if groups[a] != groups[b]
            ]
            graph.layers[row] = [
                v for g in ordered(list(blocks), constraints) for v in blocks[g]
            ]
        # Relative horizontal travel estimates edge length before sizing.
        pos = _relative_positions(graph)
        travel = sum(abs(pos[k] - pos[n]) for k in pos for n in graph.outgoing[k])
        turns = sum(
            pos[a] != pos[b]
            for path in graph.guides.values()
            for a, b in zip(path, path[1:])
        )
        return graph.crossings(), turns, travel

    score = candidate(declared)
    if all(len(shared) < 2 for shared in by_row.values()):
        return
    best = graph.layers
    # Pool neighbor preferences across every occurrence of each column.
    # Internal links never vote against moving their own column.
    for neighbors in (graph.incoming, graph.outgoing):
        pos = _relative_positions(graph)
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
        trial = candidate(priority)
        if trial < score:
            score = trial
            best = graph.layers
        graph.layers = best


def _relative_positions(graph: LayerGraph) -> dict[Vertex, float]:
    return {
        key: (i + 0.5) / len(row) for row in graph.layers for i, key in enumerate(row)
    }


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


def _place_columns(
    layers: Sequence[Sequence[Vertex]],
    columns: Mapping[str, str],
    shifts: Mapping[str, Length],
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
    # Each node center has a fixed displacement from its column origin.
    # The two extents can differ when a member is off center.
    shift = {k: shifts.get(k, pt(0)) if isinstance(k, str) else pt(0) for k in cross}
    before = {k: breadth[k] / 2 - shift[k] for k in cross}
    beyond = {k: breadth[k] / 2 + shift[k] for k in cross}
    after: dict[Vertex, list[tuple[Vertex, Length]]] = {k: [] for k in members}
    pairs = []
    for row in layers:
        for left, right in zip(row, row[1:]):
            a, b = group[left], group[right]
            distance = beyond[left] + before[right] + gap
            if a == b:
                if shift[left] == shift[right] or distance.points > 1e-8:
                    raise ValueError(
                        f"Alignment requires {left!r} and {right!r} in different layers "
                        "or enough separation to preserve node spacing"
                    )
                continue
            after[a].append((b, distance))
            pairs.append((a, b))
    earliest = {k: max(before[v] for v in nodes) for k, nodes in members.items()}
    extent = {k: max(beyond[v] for v in nodes) for k, nodes in members.items()}
    try:
        sequence = ordered(list(members), pairs)
    except ValueError:
        # Interleaving creates cycles in the collapsed order. Their signed
        # distances, rather than their existence, determine feasibility.
        _relax(earliest, after)
        span = max(earliest[k] + extent[k] for k in members)
        reverse: dict[Vertex, list[tuple[Vertex, Length]]] = {k: [] for k in members}
        for a, links in after.items():
            for b, d in links:
                reverse[b].append((a, d))
        _relax(extent, reverse)
        # Both extremes satisfy the inequalities, as does their midpoint.
        for key, column in group.items():
            cross[key] = (earliest[column] + span - extent[column]) / 2 + shift[key]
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
        target = sum((cross[v] - shift[v] for v in nodes), pt(0)) / len(nodes)
        center = max(earliest[a], min(latest[a], target))
        for key in nodes:
            cross[key] = center + shift[key]
        for b, distance in after[a]:
            earliest[b] = max(earliest[b], center + distance)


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
    span = max(cross[key] + breadth[key] / 2 for key in cross)
    for indices in graph.guides.values():
        if len(indices) < 2:
            continue
        left, right = pt(0), span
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
) -> dict[Vertex, Length]:
    """Order and fit measured rows, then straighten available guide tracks."""
    if columns:
        initial = graph.layers.copy()

        def fit(compact: bool) -> dict[Vertex, Length]:
            graph.layers = initial.copy()
            _order_columns(graph, columns, shifts, rows, orders, compact=compact)
            preferred = _align(graph, breadth, gap)
            _place_columns(graph.layers, columns, shifts, preferred, breadth, gap)
            return preferred

        try:
            cross = fit(False)
        except ValueError as error:
            if not any(v != pt(0) for v in shifts.values()):
                raise
            # A movable guide or unrelated sibling may be too wide to fit
            # between the pins. Try it outside, honoring every authored order.
            try:
                cross = fit(True)
            except ValueError:
                raise error from None
    else:
        graph.reduce_crossings(orders)
        cross = _align(graph, breadth, gap)
    if graph.guides:
        _straighten(graph, cross, breadth, gap)
    return cross

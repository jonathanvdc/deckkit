"""Assign the earliest feasible rank after collapsing equalities."""

from __future__ import annotations

from collections.abc import Mapping

from ._constraints import Constraints, cycle
from .layout import GraphLayoutContext


def ranks(context: GraphLayoutContext, constraints: Constraints) -> dict[str, int]:
    groups = constraints.ranks
    children: dict[str, list[tuple[str, int]]] = {k: [] for k in groups.values()}
    incoming = dict.fromkeys(children, 0)
    links = [(edge.source, edge.target, 1) for edge in context.edges]
    links.extend(constraints.distances)
    for a, b, distance in links:
        parent, child = groups[a], groups[b]
        children[parent].append((child, distance))
        incoming[child] += 1
    ready = [k for k in children if not incoming[k]]
    depth = dict.fromkeys(children, 0)
    for parent in ready:
        for child, distance in children[parent]:
            depth[child] = max(depth[child], depth[parent] + distance)
            incoming[child] -= 1
            if not incoming[child]:
                ready.append(child)
    if len(ready) != len(children):
        raise _conflict(groups, links)
    return {key: depth[group] for key, group in groups.items()}


def _conflict(
    groups: Mapping[str, str], links: list[tuple[str, str, int]]
) -> ValueError:
    # Expand each collapsed arc back to its authored nodes and show only
    # the cycle. Downstream nodes blocked by it are not part of the conflict.
    arcs = {(groups[a], groups[b]): (a, b, d) for a, b, d in links}
    chain = cycle(list(arcs))
    steps = [arcs[pair] for pair in zip(chain, chain[1:])]
    for i, (a, _, _) in enumerate(steps):
        end = steps[i - 1][1]
        if a != end:
            steps = steps[i:] + steps[:i]
            path = repr(a)
            for j, (source, target, _) in enumerate(steps):
                if j and source != steps[j - 1][1]:
                    path += f" = {source!r}"
                path += f" → {target!r}"
            distance = sum(d for _, _, d in steps)
            return ValueError(
                f"LayeredLayout cycle: SameLayer groups {a!r} and {end!r}, "
                f"but {path} requires at least {distance} layer steps"
            )
    path = " → ".join(repr(x) for x in chain)
    return ValueError(
        f"LayeredLayout found a cycle {path}. Check LayerGap constraints "
        "or move feedback edges to Graph annotations"
    )

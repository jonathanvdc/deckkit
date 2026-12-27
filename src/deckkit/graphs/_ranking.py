"""Assign the earliest feasible rank after collapsing equalities."""

from __future__ import annotations

from collections.abc import Mapping

from ._constraints import ConflictPath, Constraints
from .layout import GraphLayoutContext


def ranks(context: GraphLayoutContext, constraints: Constraints) -> dict[str, int]:
    groups = constraints.ranks
    children: dict[str, list[tuple[str, int]]] = {k: [] for k in groups.values()}
    incoming = dict.fromkeys(children, 0)
    links = [(edge.source, edge.target, 1) for edge in context.topology]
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
    conflict = ConflictPath.find(groups, links)
    if conflict.start != conflict.end:
        return ValueError(
            f"LayeredLayout cycle: SameLayer groups {conflict.start!r} and {conflict.end!r}, "
            f"but {conflict.path} requires at least {conflict.distance} layer steps"
        )
    return ValueError(
        f"LayeredLayout found a cycle {conflict.path}. Check LayerGap constraints "
        "or set constrain=False on feedback edges"
    )

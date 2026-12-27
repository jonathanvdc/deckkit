"""Assign endpoint slots without changing authored edges or annotation order."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from itertools import groupby

from ..geometry import Point
from ..layout import AnchorGeometry
from ..layout.policies.annotations import (
    AnchorTarget,
    ResolvedAnchor,
    ResolvedConnector,
)
from ..units import Length
from .layout import LayoutEdge
from .port import Distributed

_End = tuple[str, bool]


@dataclass(frozen=True)
class Incident:
    end: _End
    toward: Length
    fixed: Length | None = None


def positions(
    start: Length, size: Length, policy: Distributed, links: Sequence[Incident]
) -> dict[_End, Length]:
    """Fit ordered runs between pinned endpoints, relaxing pitch when necessary."""
    end = start + size
    ordered = (
        sorted(links, key=lambda p: p.toward)
        if policy.order == "geometry"
        else list(links)
    )
    fixed = sorted(
        (p.fixed, i)
        for i, p in enumerate(ordered)
        if p.fixed is not None and start < p.fixed < end
    )
    cuts = [start, *sorted({x for x, _ in fixed}), end]
    runs: list[list[Incident]] = [[] for _ in cuts[1:]]
    # Choose the interval with the fewest inversions against fixed links.
    # Moving across a pin adds one crossing or removes one. The resulting
    # interval assignments are monotone in the desired endpoint order.
    for i, p in enumerate(ordered):
        if p.fixed is not None:
            continue
        best = score = slot = 0
        for j, (_, pins) in enumerate(groupby(fixed, key=lambda item: item[0]), 1):
            score += sum(-1 if rank < i else 1 for _, rank in pins)
            if score < best:
                best, slot = score, j
        runs[slot].append(p)
    result = {}
    for lo, hi, run in zip(cuts, cuts[1:], runs):
        if not run:
            continue
        # Keep an open interval even when the requested insets cannot fit.
        inset = min(policy.inset, (hi - lo) / (2 + len(run)))
        a = lo + inset if lo == start else lo
        b = hi - inset if hi == end else hi
        pitch = (b - a) / len(run)
        if policy.spacing is not None:
            pitch = min(pitch, policy.spacing)
        for j, p in enumerate(run):
            result[p.end] = (a + b) / 2 + pitch * (j - (len(run) - 1) / 2)
    return result


def distribute_ports(
    links: Sequence[LayoutEdge],
    connections: Mapping[str, ResolvedConnector],
    bounds: Mapping[AnchorTarget, AnchorGeometry],
    guides: Mapping[str, tuple[Point, ...]],
) -> dict[str, ResolvedConnector]:
    """Resolve both ends against the same snapshot of the measured graph."""
    result = dict(connections)
    if not any(link.distributed for link in links):
        return result
    sides: dict[tuple[AnchorTarget, str], list[Incident]] = {}
    policies: dict[tuple[AnchorTarget, str], Distributed] = {}
    for link in links:
        edge = connections.get(link.key)
        if edge is None:
            continue
        for source, port, anchor, other in (
            (True, link.source_port, edge.start, edge.end),
            (False, link.target_port, edge.end, edge.start),
        ):
            if not port or not port.side:
                continue
            key: tuple[AnchorTarget, str] = (anchor.target, port.side)
            horizontal = port.side in ("top", "bottom")
            fixed = None
            if isinstance(port.attachment, Distributed):
                if policies.setdefault(key, port.attachment) != port.attachment:
                    raise ValueError(
                        f"Conflicting distribution policies on {port.node!r} {port.side} side"
                    )
            else:
                point = anchor.endpoint(bounds[anchor.target]).point
                fixed = point.x if horizontal else point.y
            path = guides.get(link.key) or edge.waypoints
            toward = path[0 if source else -1] if path else other
            if not isinstance(toward, Point) and toward.target not in bounds:
                toward = other
            point = (
                toward
                if isinstance(toward, Point)
                else toward.endpoint(bounds[toward.target]).point
            )
            sides.setdefault(key, []).append(
                Incident((link.key, source), point.x if horizontal else point.y, fixed)
            )

    for key, policy in policies.items():
        box = bounds[key[0]].bounds
        horizontal = policy.side in ("top", "bottom")
        start, size = (box.x, box.width) if horizontal else (box.y, box.height)
        slots = positions(start, size, policy, sides[key])
        for (name, source), pos in slots.items():
            edge = result[name]
            anchor = edge.start if source else edge.end
            assert isinstance(anchor, ResolvedAnchor)
            shift = pos - (start + size / 2)
            moved = (
                replace(anchor, offset_x=shift)
                if horizontal
                else replace(anchor, offset_y=shift)
            )
            result[name] = (
                replace(edge, start=moved) if source else replace(edge, end=moved)
            )
    return result

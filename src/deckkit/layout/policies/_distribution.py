"""Weighted allocation for stacks and growing tracks."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from math import fsum
from typing import TypeVar

from ...units import pt
from ..dimensions import LayoutDimension

_T = TypeVar("_T")


def distribute(
    total: LayoutDimension,
    weights: Mapping[int, float],
    respond: Callable[[int, LayoutDimension], tuple[LayoutDimension, _T]],
) -> dict[int, _T]:
    """Propose proportional shares and retain each recipient's final response.

    The response pairs actual consumption with a result, such as a child
    measurement or a resolved column width. Each round settles at least one
    recipient, even for responses that don't follow a simple clamping rule.
    """
    active = dict(weights)
    settled: list[LayoutDimension] = []
    results: dict[int, _T] = {}
    while active:
        remaining = total
        if settled:
            used = LayoutDimension.total(total.axis, settled)
            remaining = (total - used).clamped(minimum=pt(0))

        # Normalize before summing. Tiny weights can regain significance
        # after the largest recipient reaches its maximum.
        scale = max(active.values())
        weight = fsum(w / scale for w in active.values())
        larger: dict[int, LayoutDimension] = {}
        smaller: dict[int, LayoutDimension] = {}
        differences = []
        for i, w in active.items():
            offer = remaining * ((w / scale) / weight)
            used, results[i] = respond(i, offer)
            difference = used.value.points - offer.value.points
            if difference:
                differences.append(difference)
                (larger if difference > 0 else smaller)[i] = used

        # If the proposed split costs too much, the length per weight must
        # decrease. Only the lower limits are then certain to bind. Conversely
        # if clamping frees space only the upper limits are safe to pin.
        cost = fsum(differences)
        if not cost:
            break
        pinned = larger if cost > 0 else smaller
        settled.extend(pinned.values())
        for i in pinned:
            del active[i]
    return results

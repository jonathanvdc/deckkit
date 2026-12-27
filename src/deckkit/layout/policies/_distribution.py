"""Divide a proposal among weighted recipients with hard lower and upper limits."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from math import fsum

from ...units import pt
from ..dimensions import LayoutDimension


@dataclass(frozen=True)
class Share:
    weight: float
    minimum: LayoutDimension | None = None
    maximum: LayoutDimension | None = None


def distribute(
    total: LayoutDimension, shares: Mapping[int, Share]
) -> dict[int, LayoutDimension]:
    """Choose a common length per weight, honoring each limit where it binds.

    Below the feasible range all minimums win. Above it all maximums win.
    Inputs have positive finite weights and ordered, nonnegative limits.
    """
    active = dict(shares)
    fixed: dict[int, LayoutDimension] = {}
    remaining = total
    while active:
        # Normalize before summing. Very small weights may regain significance
        # when the largest recipient reaches its maximum.
        scale = max(item.weight for item in active.values())
        weight = fsum(item.weight / scale for item in active.values())
        proposed = {
            i: remaining * ((item.weight / scale) / weight)
            for i, item in active.items()
        }
        below = {}
        above = {}
        for i, item in active.items():
            length = proposed[i].value
            if item.minimum is not None and length < item.minimum.value:
                below[i] = item.minimum
            elif item.maximum is not None and length > item.maximum.value:
                above[i] = item.maximum
        if not below and not above:
            fixed.update(proposed)
            break

        # If clamping costs space, the final length per weight can only
        # decrease. Only the lower limits are then certain to bind. Conversely
        # if clamping frees space only the upper limits are safe to pin.
        cost = fsum(
            limit.value.points - proposed[i].value.points
            for group in (below, above)
            for i, limit in group.items()
        )
        pinned = below if cost >= 0 else above
        fixed.update(pinned)
        for i in pinned:
            del active[i]
        if active:
            used = LayoutDimension.total(total.axis, tuple(fixed.values()))
            remaining = (total - used).clamped(minimum=pt(0))

    return fixed

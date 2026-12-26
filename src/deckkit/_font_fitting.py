"""Candidate sizes and search policy for adaptive typography."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from decimal import Decimal
from math import ceil

from .layout import (
    Axes,
    LayoutOverflow,
    LayoutPlan,
    MeasurementKey,
    ProposedSize,
    validate_axes,
)
from .units import Length, pt, require_length


def _positive(value: Length) -> None:
    if value <= pt(0):
        raise ValueError("Font size must be positive")


FontSize = MeasurementKey("font-size", Length, _positive)
SharedFontSize = MeasurementKey("shared-font-size", Length, _positive)


@dataclass(frozen=True)
class FontCandidates:
    maximum: Length
    last: int
    minimum: Decimal = Decimal(0)
    step: Decimal = Decimal(0)
    sizes: tuple[Length, ...] = ()

    @classmethod
    def resolve(
        cls,
        minimum: Length | None,
        maximum: Length | None,
        step: Length | None,
        sizes: Sequence[Length] | None,
        axes: Axes,
    ) -> FontCandidates:
        validate_axes(axes)
        if sizes is not None:
            if any(v is not None for v in (minimum, maximum, step)):
                raise ValueError(
                    "Choose sizes or a minimum and maximum with optional step"
                )
            for size in sizes:
                require_length(size)
            values = tuple(sorted(set(sizes)))
            if not values or values[0] <= pt(0):
                raise ValueError("sizes must contain positive lengths")
            return cls(values[-1], len(values) - 1, sizes=values)
        if minimum is None or maximum is None:
            raise ValueError("Font fitting requires both minimum and maximum")
        step = pt(0.1) if step is None else step
        for size in (minimum, maximum, step):
            require_length(size)
        if not pt(0) < minimum <= maximum:
            raise ValueError("Font fitting requires 0 < minimum <= maximum")
        if step <= pt(0):
            raise ValueError("Font fitting step must be positive")
        # Keep decimal point increments exact and include both endpoints,
        # even when the interval is not a multiple of the step.
        low, high, delta = (Decimal(str(v.points)) for v in (minimum, maximum, step))
        return cls(maximum, ceil((high - low) / delta), low, delta)

    def at(self, index: int) -> Length:
        if index == self.last:
            return self.maximum
        if self.sizes:
            return self.sizes[index]
        return pt(float(self.minimum + index * self.step))

    def select(
        self,
        probe: Callable[[Length], LayoutPlan],
        proposal: ProposedSize,
        axes: Axes,
        *,
        monotone: bool,
    ) -> LayoutPlan:
        def candidate(index: int) -> LayoutPlan | None:
            try:
                plan = probe(self.at(index))
            except LayoutOverflow:
                return None
            return plan if plan.fits(proposal, axes) else None

        if self.last:
            largest = candidate(self.last)
            if largest is not None:
                return largest
        if not monotone:
            # Wrapping, alternative selection and user layouts can create
            # multiple disjoint intervals of feasible sizes.
            for index in range(self.last - 1, 0, -1):
                trial = candidate(index)
                if trial is not None:
                    return trial
        # A failing minimum must retain its normal bounds or diagnostic.
        best = probe(self.at(0))
        if monotone and best.fits(proposal, axes):
            low, high = 0, self.last
            while high - low > 1:
                mid = (low + high) // 2
                trial = candidate(mid)
                if trial is None:
                    high = mid
                else:
                    low, best = mid, trial
        return best

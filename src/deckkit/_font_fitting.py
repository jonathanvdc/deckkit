"""Candidate sizes and search policy for adaptive typography."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal
from math import ceil
from typing import overload

from .fitting import LargestFitDecision
from .layout import MeasurementKey
from .units import Length, pt, require_length


def _positive(value: Length) -> None:
    if value <= pt(0):
        raise ValueError("Font size must be positive")


FontSize = MeasurementKey("font-size", Length, _positive)
SharedFontSize = MeasurementKey("shared-font-size", Length, _positive)


@dataclass(frozen=True)
class FontSizeRange(Sequence[Length]):
    """Ascending, inclusive sizes. The maximum is always a candidate."""

    minimum: Length
    maximum: Length
    step: Length = pt(0.1)

    def __post_init__(self) -> None:
        for size in (self.minimum, self.maximum, self.step):
            require_length(size)
        if not pt(0) < self.minimum <= self.maximum:
            raise ValueError("Font fitting requires 0 < minimum <= maximum")
        if self.step <= pt(0):
            raise ValueError("Font fitting step must be positive")

    def __len__(self) -> int:
        # Exact decimal increments avoid extra endpoints from float roundoff.
        low, high, delta = (
            Decimal(str(v.points)) for v in (self.minimum, self.maximum, self.step)
        )
        return ceil((high - low) / delta) + 1

    @overload
    def __getitem__(self, index: int) -> Length: ...
    @overload
    def __getitem__(self, index: slice) -> tuple[Length, ...]: ...
    def __getitem__(self, index: int | slice) -> Length | tuple[Length, ...]:
        count = len(self)
        if isinstance(index, slice):
            return tuple(self[i] for i in range(count)[index])
        i = range(count)[index]
        if i == count - 1:
            return self.maximum
        return pt(
            float(
                Decimal(str(self.minimum.points)) + i * Decimal(str(self.step.points))
            )
        )


@dataclass(frozen=True, init=False)
class FontSizeSet(Sequence[Length]):
    """A snapshot of the distinct allowed font sizes, in ascending order."""

    sizes: tuple[Length, ...]

    def __init__(self, sizes: Sequence[Length]) -> None:
        supplied = tuple(sizes)
        for size in supplied:
            require_length(size)
        values = tuple(sorted(set(supplied)))
        if not values or values[0] <= pt(0):
            raise ValueError("sizes must contain positive lengths")
        object.__setattr__(self, "sizes", values)

    def __len__(self) -> int:
        return len(self.sizes)

    @overload
    def __getitem__(self, index: int) -> Length: ...
    @overload
    def __getitem__(self, index: slice) -> tuple[Length, ...]: ...
    def __getitem__(self, index: int | slice) -> Length | tuple[Length, ...]:
        return self.sizes[index]


def font_sizes(
    minimum: Length | None,
    maximum: Length | None,
    step: Length | None,
    sizes: Sequence[Length] | None,
) -> FontSizeRange | FontSizeSet:
    if sizes is not None:
        if any(v is not None for v in (minimum, maximum, step)):
            raise ValueError("Choose sizes or a minimum and maximum with optional step")
        if isinstance(sizes, (FontSizeRange, FontSizeSet)):
            return sizes
        return FontSizeSet(sizes)
    if minimum is None or maximum is None:
        raise ValueError("Font fitting requires both minimum and maximum")
    return FontSizeRange(minimum, maximum, pt(0.1) if step is None else step)


@dataclass(frozen=True)
class FontFitDecision(LargestFitDecision[Length]):
    sizes: FontSizeRange | FontSizeSet

    def detached(self) -> LargestFitDecision[object]:
        if (
            type(self) is FontFitDecision
            and type(self.sizes) in (FontSizeRange, FontSizeSet)
            and self._has_snapshot_values()
        ):
            return self
        return super().detached()

    @property
    def selected_size(self) -> Length:
        return self.selected.value

    @classmethod
    def from_search(
        cls, search: LargestFitDecision[Length], sizes: FontSizeRange | FontSizeSet
    ) -> FontFitDecision:
        return cls(
            search.axes,
            search.candidates,
            search.selected_index,
            search.strategy,
            search.ranks,
            sizes,
        )

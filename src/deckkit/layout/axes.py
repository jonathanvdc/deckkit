"""Axis selection, rotation and alignment names."""

from __future__ import annotations

from dataclasses import dataclass
from typing import (
    Literal,
    Union,
)

Axes = Union[Literal["width", "height", "both"], "AxisSet"]


def validate_axes(axes: Axes) -> None:
    if isinstance(axes, AxisSet) and axes:
        return
    if axes not in ("width", "height", "both"):
        raise ValueError("axes must be 'width', 'height' or 'both'")


@dataclass(frozen=True)
class AxisSet:
    """Dimensions affected by a sizing operation, constraint or transformation."""

    width: bool = False
    height: bool = False

    @classmethod
    def of(cls, axes: Axes) -> AxisSet:
        validate_axes(axes)
        return (
            axes
            if isinstance(axes, AxisSet)
            else cls(axes != "height", axes != "width")
        )

    def __and__(self, other: AxisSet) -> AxisSet:
        return AxisSet(self.width and other.width, self.height and other.height)

    def on(self, axes: Axes) -> AxisSet:
        return self & AxisSet.of(axes)

    def rotated(self, degrees: float) -> AxisSet:
        if not self or not degrees % 180:
            return self
        if degrees % 180 == 90:
            return AxisSet(self.height, self.width)
        return AxisSet(True, True)

    def __or__(self, other: AxisSet) -> AxisSet:
        return AxisSet(self.width or other.width, self.height or other.height)

    def __bool__(self) -> bool:
        return self.width or self.height


Dimension = Literal["width", "height"]
DIMENSIONS: tuple[Dimension, ...] = ("width", "height")


FitMeasurement = Literal["ideal", "proposed"]
StackAxis = Literal["horizontal", "vertical"]

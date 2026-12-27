"""Named chart attachments evaluated on the final scale ranges."""

from __future__ import annotations

from collections.abc import Callable, Hashable
from dataclasses import dataclass
from math import isfinite
from typing import Literal, Union

from ..geometry import Bounds, PathGeometry
from ..units import Length, pt
from .context import ChartContext
from .scales import BandScale

PlotAnchor = Callable[[ChartContext], Union[Bounds, PathGeometry, None]]


@dataclass(frozen=True)
class PlotFraction:
    """A position along a final scale range, from left to right or bottom to top."""

    value: float

    def __post_init__(self) -> None:
        if not 0 <= self.value <= 1:
            raise ValueError("Plot fraction must be between zero and one")


def _coordinate(
    context: ChartContext, channel: Literal["x", "y"], value: Hashable
) -> Length | None:
    scale = context.x_scale if channel == "x" else context.y_scale
    if isinstance(value, PlotFraction):
        low, high = scale.output
        return low.interpolate(high, value.value)
    if not isinstance(scale, BandScale):
        if not isinstance(value, (float, int)):
            raise TypeError(f"Plot {channel} coordinate must be numeric")
        if not isfinite(value):
            raise ValueError(f"Plot {channel} coordinate must be finite")
    if not context.contains(channel, value):
        return None
    return context.center(channel, value)


@dataclass(frozen=True)
class PlotPoint:
    """A data point, category center or fractional position in the chart."""

    x: Hashable
    y: Hashable

    def __call__(self, context: ChartContext) -> Bounds | None:
        x = _coordinate(context, "x", self.x)
        y = _coordinate(context, "y", self.y)
        if x is None or y is None:
            return None
        return Bounds(x, y, pt(0), pt(0))

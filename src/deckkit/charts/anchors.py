"""Named chart attachments evaluated on the final scale ranges."""

from __future__ import annotations

from collections.abc import Callable, Hashable
from dataclasses import dataclass
from math import isfinite
from typing import Literal, Union

from ..geometry import Bounds, PathGeometry
from ..units import Length, exceeds, pt
from .context import ChartContext
from .scales import BandScale

PlotAnchor = Callable[[ChartContext], Union[Bounds, PathGeometry, None]]


@dataclass(frozen=True)
class PlotFraction:
    """A position along a final scale range, from left to right or bottom to top."""

    value: float

    def __post_init__(self) -> None:
        if isinstance(self.value, bool) or not isinstance(self.value, (int, float)):
            raise TypeError("Plot fraction must be an int or float")
        if not 0 <= self.value <= 1:
            raise ValueError("Plot fraction must be between zero and one")


def plot_coordinate(
    context: ChartContext,
    channel: Literal["x", "y"],
    value: Hashable,
    *,
    clamp: bool = False,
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
        if clamp:
            value = max(scale.domain[0], min(scale.domain[1], value))
    if not context.contains(channel, value):
        return None
    return context.center(channel, value)


@dataclass(frozen=True)
class PlotPoint:
    """A data point, category center or fractional position in the chart."""

    x: Hashable
    y: Hashable

    def __call__(self, context: ChartContext) -> Bounds | None:
        x = plot_coordinate(context, "x", self.x)
        y = plot_coordinate(context, "y", self.y)
        if x is None or y is None:
            return None
        return Bounds(x, y, pt(0), pt(0))


_Range = tuple[Hashable, Hashable]


def _span(
    context: ChartContext, channel: Literal["x", "y"], interval: _Range | None
) -> tuple[Length, Length] | None:
    scale = context.x_scale if channel == "x" else context.y_scale
    low, high = sorted(scale.output)
    if interval is None:
        return low, high
    edges: list[Length] = []
    for value in interval:
        center = plot_coordinate(context, channel, value, clamp=True)
        if center is None:
            return None
        if isinstance(scale, BandScale) and not isinstance(value, PlotFraction):
            start = scale(value)
            edges.extend((start, start + scale.bandwidth))
        else:
            edges.append(center)
    start, end = max(low, min(edges)), min(high, max(edges))
    return (start, end) if exceeds(end, start) else None


@dataclass(frozen=True)
class PlotRegion:
    """The visible part of a data rectangle. Omitted axes span the entire range."""

    x: _Range | None = None
    y: _Range | None = None

    def __post_init__(self) -> None:
        for channel, interval in (("x", self.x), ("y", self.y)):
            if interval is not None and (
                not isinstance(interval, tuple) or len(interval) != 2
            ):
                raise TypeError(f"PlotRegion.{channel} must be a pair of coordinates")

    def __call__(self, context: ChartContext) -> Bounds | None:
        x = _span(context, "x", self.x)
        y = _span(context, "y", self.y)
        if x is None or y is None:
            return None
        return Bounds(x[0], y[0], x[1] - x[0], y[1] - y[0])

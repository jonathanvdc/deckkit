from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from math import isfinite
from typing import Literal

from ..canvas import Line, Rect, Stroke
from ..geometry import Point
from ..theme import AccentColor, ColorStyle
from ._marks import _DEFAULT_LINE_STROKE, PositionValue
from .anchors import PlotFraction, PlotRegion, plot_coordinate
from .content import DomainContribution, MarkLayout, MarkPlan, PreparedChartContent
from .context import ChartContext


def _references(
    channel: Literal["x", "y"], *values: PositionValue
) -> Iterable[DomainContribution]:
    data = tuple(value for value in values if not isinstance(value, PlotFraction))
    if data:
        yield DomainContribution(channel, None, data, role="reference")


@dataclass(frozen=True)
class RuleMark(PreparedChartContent):
    """Draw a vertical (x) or horizontal (y) reference across the plot."""

    x: PositionValue | None = None
    y: PositionValue | None = None
    stroke: Stroke = _DEFAULT_LINE_STROKE
    key: str | None = None
    include_in_domain: bool = True

    def __post_init__(self) -> None:
        if (self.x is None) == (self.y is None):
            raise ValueError("RuleMark requires exactly one of x or y")
        if not isinstance(self.stroke, Stroke):
            raise TypeError("RuleMark.stroke must be a Stroke")

    def domain_contributions(self) -> Iterable[DomainContribution]:
        if self.include_in_domain:
            if self.x is not None:
                yield from _references("x", self.x)
            elif self.y is not None:
                yield from _references("y", self.y)

    def plan(self, context: ChartContext) -> MarkPlan:
        return MarkPlan(self.layout)

    def layout(self, context: ChartContext) -> MarkLayout:
        plot = context.data_bounds
        if self.x is not None:
            x = plot_coordinate(context, "x", self.x)
            if x is None:
                return MarkLayout.unavailable(self.key)
            start, end = Point(x, plot.y), Point(x, plot.y + plot.height)
        else:
            assert self.y is not None
            y = plot_coordinate(context, "y", self.y)
            if y is None:
                return MarkLayout.unavailable(self.key)
            start, end = Point(plot.x, y), Point(plot.x + plot.width, y)
        return MarkLayout([Line(start, end, self.stroke, key=self.key)])


@dataclass(frozen=True)
class RegionMark(PreparedChartContent):
    """Shade the visible part of a data region behind axes, marks and labels."""

    region: PlotRegion
    fill: ColorStyle = AccentColor
    fill_opacity: float = 0.12
    key: str | None = None
    include_in_domain: bool = True

    def __post_init__(self) -> None:
        if not isinstance(self.region, PlotRegion):
            raise TypeError("RegionMark requires a PlotRegion")
        if not isfinite(self.fill_opacity) or not 0 <= self.fill_opacity <= 1:
            raise ValueError("RegionMark fill opacity must be between zero and one")

    def domain_contributions(self) -> Iterable[DomainContribution]:
        if self.include_in_domain:
            if self.region.x is not None:
                yield from _references("x", *self.region.x)
            if self.region.y is not None:
                yield from _references("y", *self.region.y)

    def plan(self, context: ChartContext) -> MarkPlan:
        return MarkPlan(self.layout)

    def layout(self, context: ChartContext) -> MarkLayout:
        bounds = self.region(context)
        if bounds is None:
            return MarkLayout.unavailable(self.key)
        return MarkLayout(
            background=[
                Rect(
                    bounds, fill=self.fill, fill_opacity=self.fill_opacity, key=self.key
                )
            ]
        )

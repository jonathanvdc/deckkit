"""Values and resolved styling for consumers of a chart's underlying data."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
from typing import Literal, Union

from ..fonts import ResolvedFont
from ..units import Length
from .bounds import Bounds
from .group import DrawableGroup


@dataclass(frozen=True)
class LineSeries:
    name: str
    points: tuple[tuple[float, float], ...]
    color: str
    width: Length
    dash: tuple[Length, ...]
    opacity: float
    line_cap: Literal["butt", "round", "square"]
    line_join: Literal["miter", "bevel", "round"]


@dataclass(frozen=True)
class LinePlot:
    series: tuple[LineSeries, ...]


@dataclass(frozen=True)
class BarValue:
    index: int
    value: float
    color: str


@dataclass(frozen=True)
class BarSeries:
    name: str
    bars: tuple[BarValue, ...]
    color: str | None


@dataclass(frozen=True)
class BarLabels:
    inside: bool
    prefix: str
    suffix: str


@dataclass(frozen=True)
class BarPlot:
    categories: tuple[str, ...]
    series: tuple[BarSeries, ...]
    horizontal: bool
    group_gap: float
    bar_gap: float
    labels: BarLabels | None


PlotData = Union[LinePlot, BarPlot]


@dataclass(frozen=True)
class ChartAxis:
    domain: tuple[float, float] | None
    visible: bool
    title: str | None
    grid: bool
    interval: float | None
    rotation: float = 0
    all_categories: bool = False


@dataclass(frozen=True)
class ChartText:
    font: ResolvedFont
    size: Length
    color: str
    explicit_typeface: bool


@dataclass(frozen=True)
class ChartData:
    plot: PlotData
    x: ChartAxis
    y: ChartAxis
    legend: Literal["top", "bottom", "right"] | None
    ticks: ChartText | None
    titles: ChartText | None
    legend_text: ChartText | None
    label_text: ChartText | None
    axis_color: str
    grid_color: str
    axis_width: Length
    grid_width: Length
    data_bounds: Bounds


@dataclass(frozen=True)
class DrawableChart(DrawableGroup):
    model: ChartData | str = "has no data"

    def editable_fonts(self) -> Iterator[ResolvedFont]:
        # A native chart can display ticks omitted by the preview.
        if self.native_error is None:
            data = self.data
            for style in (data.ticks, data.titles, data.legend_text, data.label_text):
                if style is not None:
                    yield style.font

    @property
    def native_error(self) -> str | None:
        return self.model if isinstance(self.model, str) else None

    @property
    def data(self) -> ChartData:
        if isinstance(self.model, str):
            raise TypeError(self.model)
        return self.model

"""Values and resolved styling for consumers of a chart's underlying data."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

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
class ChartAxis:
    domain: tuple[float, float]
    visible: bool
    title: str | None
    grid: bool
    interval: float | None


@dataclass(frozen=True)
class ChartText:
    font: ResolvedFont
    size: Length
    color: str


@dataclass(frozen=True)
class ChartData:
    plot: LinePlot
    x: ChartAxis
    y: ChartAxis
    legend: Literal["top", "bottom", "right"] | None
    ticks: ChartText | None
    titles: ChartText | None
    legend_text: ChartText | None
    axis_color: str
    grid_color: str
    grid_width: Length
    data_bounds: Bounds


@dataclass(frozen=True)
class DrawableChart(DrawableGroup):
    data: ChartData | None = None
    native_error: str | None = None

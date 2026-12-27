"""Retain resolved chart semantics without capturing author callbacks."""

from __future__ import annotations

from dataclasses import dataclass
from math import isfinite

from ..canvas import CanvasElement, CanvasItem, CanvasScene
from ..drawables import DrawableGroup
from ..drawables.chart import BarPlot, ChartAxis, ChartData, ChartText, DrawableChart
from ..theme import (
    ChartAxisColor,
    ChartAxisTitleTextStyle,
    ChartDataLabelTextStyle,
    ChartGridColor,
    ChartLegendTextStyle,
    ChartTickTextStyle,
    PrimaryColor,
    Typography,
)
from .axes import GRID_WIDTH, Axis
from .content import MarkPlan
from .context import ChartContext, ResolvedPositionScale
from .legends import Legend
from .scales import BandScale, LogScale


def _axis(scale: ResolvedPositionScale, spec: Axis | None) -> ChartAxis:
    if isinstance(scale, BandScale):
        if spec is None:
            return ChartAxis(None, False, None, False, None)
        return ChartAxis(None, True, spec.title, spec.grid, None, spec.label_rotation)
    if spec is None:
        return ChartAxis(scale.domain, False, None, False, None)
    ticks = scale.ticks(spec.tick_count)
    step = ticks[1] - ticks[0] if len(ticks) > 1 else 0
    interval = step if isfinite(step) and step > 0 else None
    return ChartAxis(scale.domain, True, spec.title, spec.grid, interval)


def chart_data(
    plan: MarkPlan,
    context: ChartContext,
    x: Axis | None,
    y: Axis | None,
    legend: Legend | None,
) -> ChartData | str:
    for name, spec, scale in (("x", x, context.x_scale), ("y", y, context.y_scale)):
        if isinstance(scale, LogScale):
            return "requires linear numeric axes"
        if spec and (
            spec.ticks is not None
            or spec.formatter is not None
            or (
                spec.label_rotation
                and (not isinstance(scale, BandScale) or abs(spec.label_rotation) > 90)
            )
        ):
            return f"uses custom {name}-axis ticks, formatting or rotation"
    if plan.plot_data is None:
        return "requires a supported single plot"
    plot = plan.plot_data(context)
    if isinstance(plot, str):
        return plot
    canvas = context.canvas
    position = None
    if legend:
        if legend.title:
            return (
                "uses a custom legend heading. Set Legend(title='') to omit the heading"
            )
        assert legend.entries
        actual = tuple(
            (e.label, canvas.color(e.color).hex, e.symbol) for e in legend.entries
        )
        symbol = "square" if isinstance(plot, BarPlot) else "line"
        expected = tuple((s.name, s.color, symbol) for s in plot.series)
        if actual != expected:
            return "requires one matching legend entry per series in plot order"
        position = legend.position
    env = canvas.environment
    ink = canvas.color(ChartAxisColor).hex

    def text(style: Typography, color: str) -> ChartText:
        return ChartText(canvas.font_resolver.resolve(style.font), style.size, color)

    return ChartData(
        plot,
        _axis(context.x_scale, x),
        _axis(context.y_scale, y),
        position,
        text(env[ChartTickTextStyle], ink) if x or y else None,
        text(env[ChartAxisTitleTextStyle], ink)
        if (x and x.title) or (y and y.title)
        else None,
        text(env[ChartLegendTextStyle], canvas.color().hex) if legend else None,
        text(env[ChartDataLabelTextStyle], canvas.color(PrimaryColor).hex)
        if isinstance(plot, BarPlot) and plot.labels
        else None,
        ink,
        canvas.color(ChartGridColor).hex,
        GRID_WIDTH,
        context.data_bounds,
    )


@dataclass(frozen=True, init=False)
class ChartScene(CanvasScene):
    chart: ChartData | str

    def __init__(
        self, chart: ChartData | str, *elements: CanvasElement | CanvasItem
    ) -> None:
        super().__init__(*elements)
        object.__setattr__(self, "chart", chart)

    def make_group(self, group: DrawableGroup, *, fragmented: bool) -> DrawableChart:
        chart = "uses inline cutouts" if fragmented else self.chart
        return DrawableChart(
            group.identity,
            group.bounds,
            group.metadata,
            group.children,
            chart if isinstance(chart, ChartData) else None,
            chart if isinstance(chart, str) else None,
        )

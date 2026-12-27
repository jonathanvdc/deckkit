"""Retain resolved chart semantics without capturing author callbacks."""

from __future__ import annotations

from collections.abc import Hashable, Mapping
from dataclasses import dataclass, replace
from math import isclose, isfinite

from .._font_metrics import missing_clusters
from ..canvas import CanvasElement, CanvasItem, CanvasScene, CanvasText
from ..drawables import DrawableGroup, DrawableText
from ..drawables.chart import BarPlot, ChartAxis, ChartData, ChartText, DrawableChart
from ..layout import LocalAnchor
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
from .axes import AXIS_WIDTH, DEFAULT_AXIS, GRID_WIDTH, Axis, AxisDrawing
from .content import MarkPlan
from .context import ChartContext, ResolvedPositionScale
from .legends import Legend
from .scales import BandScale, LogScale


def _interval(values: tuple[Hashable, ...]) -> float | None:
    # The final label-selection pass can thin ticks unevenly. A single
    # major unit cannot describe that grid, so let Office choose one.
    ticks = [v for v in values if isinstance(v, (int, float))]
    if len(ticks) < 2:
        return None
    step = ticks[1] - ticks[0]
    if (
        step > 0
        and isfinite(step)
        and all(isclose(b - a, step) for a, b in zip(ticks, ticks[1:]))
    ):
        return step
    return None


def _axis(
    scale: ResolvedPositionScale, spec: Axis | None, ticks: tuple[Hashable, ...]
) -> ChartAxis:
    if isinstance(scale, BandScale):
        if spec is None:
            return ChartAxis(None, False, None, False, None)
        return ChartAxis(
            None,
            True,
            spec.title,
            spec.grid,
            None,
            spec.label_rotation,
            all_categories=spec.label_policy == "all",
        )
    if spec is None:
        return ChartAxis(scale.domain, False, None, False, None)
    return ChartAxis(scale.domain, True, spec.title, spec.grid, _interval(ticks))


def chart_data(
    plan: MarkPlan,
    context: ChartContext,
    x: Axis | None,
    y: Axis | None,
    legend: Legend | None,
    drawing: AxisDrawing,
    label_count: int,
) -> ChartData | str:
    for name, spec, scale in (("x", x, context.x_scale), ("y", y, context.y_scale)):
        if isinstance(scale, LogScale):
            return "requires linear numeric axes"
        if spec and (
            spec.line != DEFAULT_AXIS.line
            or spec.tick_mark != DEFAULT_AXIS.tick_mark
            or spec.label_policy == "none"
            or spec.ticks is not None
            or spec.formatter is not None
            or (
                spec.label_rotation
                and (not isinstance(scale, BandScale) or abs(spec.label_rotation) > 90)
            )
        ):
            return f"uses custom {name}-axis strokes, ticks, formatting or rotation"
    if plan.plot_data is None:
        return "requires a supported single plot"
    plot = plan.plot_data(context)
    if isinstance(plot, str):
        return plot
    if isinstance(plot, BarPlot) and plot.labels:
        expected_count = sum(len(s.bars) for s in plot.series)
        if label_count != expected_count:
            return "omits bar labels that do not fit"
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
        if isinstance(plot, BarPlot) and len(plot.series) == len(actual):
            # A blank column has no painted values to supply its swatch.
            # Consult the resolved key only when it is actually displayed.
            plot = replace(
                plot,
                series=tuple(
                    series if series.bars else replace(series, color=entry[1])
                    for series, entry in zip(plot.series, actual)
                ),
            )
        symbol = "square" if isinstance(plot, BarPlot) else "line"
        expected = tuple((s.name, s.color, symbol) for s in plot.series)
        if actual != expected:
            return "requires one matching legend entry per series in plot order"
        position = legend.position
    env = canvas.environment
    ink = canvas.color(ChartAxisColor).hex

    def text(style: Typography, color: str) -> ChartText:
        return ChartText(
            canvas.font_resolver.resolve(style.font),
            style.size,
            color,
            explicit_typeface=bool(style.fallback_fonts),
        )

    ticks = text(env[ChartTickTextStyle], ink) if x or y else None
    # Office chooses its own tick density. Even categories hidden by the
    # preview's collision pass can appear when the chart is resized.
    if (
        isinstance(plot, BarPlot)
        and (y if plot.horizontal else x)
        and ticks is not None
        and ticks.explicit_typeface
    ):
        for label in plot.categories:
            if missing_clusters(label, ticks.font)[1]:
                return f"cannot preserve font fallback for category {label!r}"

    return ChartData(
        plot=plot,
        x=_axis(context.x_scale, x, drawing.x_ticks),
        y=_axis(context.y_scale, y, drawing.y_ticks),
        legend=position,
        ticks=ticks,
        titles=text(env[ChartAxisTitleTextStyle], ink)
        if (x and x.title) or (y and y.title)
        else None,
        legend_text=text(env[ChartLegendTextStyle], canvas.color().hex)
        if legend
        else None,
        label_text=text(env[ChartDataLabelTextStyle], canvas.color(PrimaryColor).hex)
        if isinstance(plot, BarPlot) and plot.labels
        else None,
        axis_color=ink,
        grid_color=canvas.color(ChartGridColor).hex,
        axis_width=AXIS_WIDTH,
        grid_width=GRID_WIDTH,
        data_bounds=context.data_bounds,
    )


@dataclass(frozen=True, init=False)
class ChartScene(CanvasScene):
    chart: ChartData | str

    def __init__(
        self,
        chart: ChartData | str,
        *elements: CanvasElement | CanvasItem,
        anchors: Mapping[str, LocalAnchor],
    ) -> None:
        super().__init__(*elements, anchors=anchors)
        object.__setattr__(self, "chart", chart)

    def _resolved_data(self, group: DrawableGroup) -> ChartData | str:
        """Check the actual painted faces against each native text style."""
        data = self.chart
        if isinstance(data, str):
            return data
        styles = {
            ChartTickTextStyle: data.ticks,
            ChartAxisTitleTextStyle: data.titles,
            ChartLegendTextStyle: data.legend_text,
            ChartDataLabelTextStyle: data.label_text,
        }
        # Without cutouts each visible canvas element emits one child.
        # A declared fallback chain is harmless until a run uses it.
        elements = (item.element for item in self.items if item.visible)
        for element, child in zip(elements, group.children):
            if not isinstance(element, CanvasText):
                continue
            style = (
                None
                if isinstance(element.typography, Typography)
                else styles.get(element.typography)
            )
            if style is None:
                return "uses unsupported chart text styling"
            if any(
                isinstance(run, DrawableText) and run.font != style.font
                for run in child.walk()
            ):
                return f"uses a fallback font in {element.text!r}"
        return data

    def make_group(self, group: DrawableGroup, *, fragmented: bool) -> DrawableChart:
        chart = "uses inline cutouts" if fragmented else self._resolved_data(group)
        return DrawableChart(
            group.identity,
            group.bounds,
            group.metadata,
            group.children,
            chart,
        )

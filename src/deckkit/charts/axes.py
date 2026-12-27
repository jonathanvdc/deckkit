from __future__ import annotations

from collections.abc import Callable, Hashable
from dataclasses import dataclass
from math import ceil, isfinite
from typing import Literal

from ..canvas import CanvasContext, CanvasElement, CanvasText, Line, Stroke
from ..drawables import Bounds
from ..geometry import Point
from ..theme import (
    ChartAxisColor,
    ChartAxisTitleTextStyle,
    ChartGridColor,
    ChartTickTextStyle,
)
from ..units import Length, pt
from .context import ResolvedPositionScale
from .scales import BandScale
from .ticks import check_tick_count


@dataclass(frozen=True)
class Axis:
    title: str | None = None
    tick_count: int = 5
    ticks: tuple[Hashable, ...] | None = None
    formatter: Callable[[object], str] | None = None
    grid: bool = True
    label_policy: Literal["automatic", "all"] = "automatic"
    label_rotation: float = 0.0

    def __post_init__(self) -> None:
        check_tick_count(self.tick_count)
        if self.formatter is not None and not callable(self.formatter):
            raise TypeError("Axis formatter must be callable")
        if self.label_policy not in ("automatic", "all"):
            raise ValueError("Axis label policy must be automatic or all")
        if not isfinite(self.label_rotation):
            raise ValueError("Axis label rotation must be finite")


DEFAULT_AXIS = Axis()


def required_axis_space(
    canvas: CanvasContext,
    x_scale: ResolvedPositionScale,
    y_scale: ResolvedPositionScale,
    x_axis: Axis | None,
    y_axis: Axis | None,
) -> tuple[Length, Length]:
    bottom = pt(0)
    left = pt(0)
    # The final plot can have a different label stride once both axes fit.
    # Reserve space for any tick that could be selected.
    if x_axis is not None:
        bottom = max(
            (b.height for _, _, b in _measure_ticks(canvas, x_scale, x_axis)),
            default=pt(0),
        )
        bottom += pt(8)
        if x_axis.title:
            bottom += _measure_title(canvas, x_axis.title).height + pt(4)
    if y_axis is not None:
        left = max(
            (b.width for _, _, b in _measure_ticks(canvas, y_scale, y_axis)),
            default=pt(0),
        )
        left += pt(8)
        if y_axis.title:
            left += _measure_title(canvas, y_axis.title).height + pt(4)
    return bottom, left


def lower_axes(
    canvas: CanvasContext,
    plot: Bounds,
    x_scale: ResolvedPositionScale,
    y_scale: ResolvedPositionScale,
    x_axis: Axis | None,
    y_axis: Axis | None,
) -> tuple[CanvasElement, ...]:
    result: list[CanvasElement] = []
    axis_stroke = Stroke(ChartAxisColor, pt(1))
    grid_stroke = Stroke(ChartGridColor, pt(0.5))
    if x_axis is not None:
        baseline = plot.y + plot.height
        result.append(
            Line(
                Point(plot.x, baseline),
                Point(plot.x + plot.width, baseline),
                axis_stroke,
            )
        )
        ticks = _tick_items(canvas, x_scale, x_axis, "x")
        for value, label, bounds in ticks:
            x = _position(x_scale, value)
            if x_axis.grid and plot.x < x < plot.x + plot.width:
                result.append(Line(Point(x, plot.y), Point(x, baseline), grid_stroke))
            result.append(
                Line(Point(x, baseline), Point(x, baseline + pt(4)), axis_stroke)
            )
            result.append(
                CanvasText(
                    label,
                    Point(x, baseline + pt(6) + bounds.height / 2),
                    typography=ChartTickTextStyle,
                    color=ChartAxisColor,
                    horizontal_alignment="center",
                    vertical_alignment="center",
                    rotation=x_axis.label_rotation,
                )
            )
        if x_axis.title:
            tick_height = max((b.height for _, _, b in ticks), default=pt(0))
            result.append(
                CanvasText(
                    x_axis.title,
                    Point(
                        plot.x + plot.width / 2,
                        baseline + pt(8) + tick_height + pt(4),
                    ),
                    typography=ChartAxisTitleTextStyle,
                    color=ChartAxisColor,
                    horizontal_alignment="center",
                )
            )
    if y_axis is not None:
        result.append(
            Line(
                Point(plot.x, plot.y),
                Point(plot.x, plot.y + plot.height),
                axis_stroke,
            )
        )
        ticks = _tick_items(canvas, y_scale, y_axis, "y")
        for value, label, bounds in ticks:
            y = _position(y_scale, value)
            if y_axis.grid and plot.y < y < plot.y + plot.height:
                result.append(
                    Line(Point(plot.x, y), Point(plot.x + plot.width, y), grid_stroke)
                )
            result.append(Line(Point(plot.x - pt(4), y), Point(plot.x, y), axis_stroke))
            result.append(
                CanvasText(
                    label,
                    Point(plot.x - pt(6) - bounds.width / 2, y),
                    typography=ChartTickTextStyle,
                    color=ChartAxisColor,
                    horizontal_alignment="center",
                    vertical_alignment="center",
                    rotation=y_axis.label_rotation,
                )
            )
        if y_axis.title:
            label_width = max((b.width for _, _, b in ticks), default=pt(0))
            result.append(
                CanvasText(
                    y_axis.title,
                    Point(
                        plot.x
                        - label_width
                        - pt(12)
                        - _measure_title(canvas, y_axis.title).height / 2,
                        plot.y + plot.height / 2,
                    ),
                    typography=ChartAxisTitleTextStyle,
                    color=ChartAxisColor,
                    horizontal_alignment="center",
                    vertical_alignment="center",
                    rotation=-90,
                )
            )
    return tuple(result)


def _ticks(scale: ResolvedPositionScale, axis: Axis) -> tuple[float | Hashable, ...]:
    if axis.ticks is not None:
        if isinstance(scale, BandScale):
            return tuple(v for v in axis.ticks if v in scale.domain)
        if any(not isinstance(v, (int, float)) or not isfinite(v) for v in axis.ticks):
            raise ValueError("Quantitative axis ticks must be finite numbers")
        return tuple(
            v
            for v in axis.ticks
            if isinstance(v, (int, float)) and scale.domain[0] <= v <= scale.domain[1]
        )
    if isinstance(scale, BandScale):
        return scale.domain
    return scale.ticks(axis.tick_count)


def _labels(
    scale: ResolvedPositionScale, axis: Axis, values: tuple[Hashable, ...]
) -> tuple[str, ...]:
    if axis.formatter is not None:
        return tuple(axis.formatter(v) for v in values)
    if isinstance(scale, BandScale):
        return tuple(str(v) for v in values)
    # Start compact. Raise precision for the whole axis until distinct
    # positions have distinct labels. 17 digits round-trip binary64.
    distinct = len(set(values))
    for precision in range(6, 18):
        labels = tuple(f"{v:.{precision}g}" for v in values)
        if len(set(labels)) == distinct:
            return labels
    return tuple(str(v) for v in values)


def _measure_ticks(
    canvas: CanvasContext, scale: ResolvedPositionScale, axis: Axis
) -> tuple[tuple[float | Hashable, str, Bounds], ...]:
    items = []
    values = _ticks(scale, axis)
    for value, label in zip(values, _labels(scale, axis, values)):
        bounds = CanvasText(
            label,
            Point(pt(0), pt(0)),
            typography=ChartTickTextStyle,
            rotation=axis.label_rotation,
        ).measured_anchor_bounds(canvas)
        items.append((value, label, bounds))
    return tuple(items)


def _tick_items(
    canvas: CanvasContext,
    scale: ResolvedPositionScale,
    axis: Axis,
    channel: Literal["x", "y"],
) -> tuple[tuple[float | Hashable, str, Bounds], ...]:
    items = _measure_ticks(canvas, scale, axis)
    if (
        axis.ticks is not None
        or not isinstance(scale, BandScale)
        or axis.label_policy == "all"
        or not items
    ):
        return items
    extent = max(b.width if channel == "x" else b.height for _, _, b in items)
    if scale.step <= pt(0):
        return items
    stride = max(1, ceil((extent + pt(6)).points / scale.step.points))
    return items[::stride]


def _position(scale: ResolvedPositionScale, value: float | Hashable) -> Length:
    if not isinstance(scale, BandScale):
        assert isinstance(value, (int, float))
        return scale(float(value))
    return scale.center(value)


def _measure_title(canvas: CanvasContext, text: str) -> Bounds:
    return CanvasText(
        text, Point(pt(0), pt(0)), typography=ChartAxisTitleTextStyle
    ).measured_anchor_bounds(canvas)

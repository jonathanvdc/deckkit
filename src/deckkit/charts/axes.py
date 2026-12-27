from __future__ import annotations

from collections.abc import Callable, Hashable
from dataclasses import dataclass, replace
from math import isfinite
from typing import Literal, NamedTuple

from ..canvas import CanvasContext, CanvasElement, CanvasSize, CanvasText, Line, Stroke
from ..drawables import Bounds
from ..geometry import Point
from ..theme import (
    ChartAxisColor,
    ChartAxisTitleTextStyle,
    ChartGridColor,
    ChartTickTextStyle,
)
from ..units import Length, exceeds, pt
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
GRID_WIDTH = pt(0.5)
AXIS_WIDTH = pt(1)


@dataclass(frozen=True)
class MeasuredAxis:
    spec: Axis
    channel: Literal["x", "y"]
    limits: tuple[Length, Length]
    ticks: tuple[tuple[Hashable, str, Bounds], ...]
    title: Bounds

    @classmethod
    def measure(
        cls,
        canvas: CanvasContext,
        scale: ResolvedPositionScale,
        axis: Axis | None,
        channel: Literal["x", "y"],
        limits: tuple[Length, Length],
    ) -> MeasuredAxis | None:
        if axis is None:
            return None
        title = (
            _measure_title(canvas, axis.title)
            if axis.title
            else Bounds(pt(0), pt(0), pt(0), pt(0))
        )
        ticks = _measure_ticks(canvas, scale, axis)
        return cls(axis, channel, limits, ticks, title)

    @property
    def minimum_length(self) -> Length:
        required = self.title.width
        if self.spec.ticks is not None or self.spec.label_policy == "all":
            required = max(
                (
                    required,
                    *(
                        b.width if self.channel == "x" else b.height
                        for _, _, b in self.ticks
                    ),
                )
            )
        return required

    def require_space(self, size: CanvasSize) -> None:
        extent = size.width if self.channel == "x" else size.height
        minimum = extent - (self.limits[1] - self.limits[0]) + self.minimum_length
        size.require(
            width=minimum if self.channel == "x" else pt(0),
            height=minimum if self.channel == "y" else pt(0),
            reason=f"Chart {self.channel}-axis text cannot fit the frame",
        )

    def title_center(self, preferred: Length) -> Length:
        half = self.title.width / 2
        return max(self.limits[0] + half, min(preferred, self.limits[1] - half))

    @property
    def thickness(self) -> Length:
        tick = max(
            (b.height if self.channel == "x" else b.width for _, _, b in self.ticks),
            default=pt(0),
        )
        return pt(8) + tick + (self.title.height + pt(4) if self.spec.title else pt(0))


@dataclass(frozen=True)
class AxisDrawing:
    elements: tuple[CanvasElement, ...]
    x_ticks: tuple[Hashable, ...]
    y_ticks: tuple[Hashable, ...]


@dataclass(frozen=True)
class AxisLayout:
    plot: Bounds
    horizontal: MeasuredAxis | None
    vertical: MeasuredAxis | None

    @classmethod
    def fit(
        cls,
        size: CanvasSize,
        area: Bounds,
        horizontal: MeasuredAxis | None,
        vertical: MeasuredAxis | None,
    ) -> AxisLayout:
        bottom = horizontal.thickness if horizontal else pt(0)
        left = vertical.thickness if vertical else pt(0)
        size.require(
            width=size.width - area.width + left + pt(1),
            height=size.height - area.height + bottom + pt(1),
            reason="Chart insets, axes and legend leave no room for the plot",
        )
        plot = Bounds(area.x + left, area.y, area.width - left, area.height - bottom)
        if horizontal and vertical:
            # Give the corner to the x labels if the y title and mandatory
            # ticks can fit above it. Otherwise keep the x text to the right.
            top, limit = vertical.limits
            corner = plot.y + plot.height + pt(4)
            if vertical.minimum_length > corner - top:
                start, end = horizontal.limits
                horizontal = replace(
                    horizontal, limits=(max(start, plot.x - pt(4)), end)
                )
            elif horizontal.title_center(
                plot.center.x
            ) - horizontal.title.width / 2 < plot.x - pt(4):
                vertical = replace(vertical, limits=(top, min(limit, corner)))
        for axis in (horizontal, vertical):
            if axis is not None:
                axis.require_space(size)
        return cls(plot, horizontal, vertical)

    def draw(
        self, x_scale: ResolvedPositionScale, y_scale: ResolvedPositionScale
    ) -> AxisDrawing:
        return _lower_axes(self.plot, x_scale, y_scale, self.horizontal, self.vertical)


def _lower_axes(
    plot: Bounds,
    x_scale: ResolvedPositionScale,
    y_scale: ResolvedPositionScale,
    horizontal: MeasuredAxis | None,
    vertical: MeasuredAxis | None,
) -> AxisDrawing:
    result: list[CanvasElement] = []
    axis_stroke = Stroke(ChartAxisColor, AXIS_WIDTH)
    x_values: tuple[Hashable, ...] = ()
    y_values: tuple[Hashable, ...] = ()
    grid_stroke = Stroke(ChartGridColor, GRID_WIDTH)
    if horizontal is not None:
        x_axis = horizontal.spec
        baseline = plot.y + plot.height
        result.append(
            Line(
                Point(plot.x, baseline),
                Point(plot.x + plot.width, baseline),
                axis_stroke,
            )
        )
        ticks = _tick_items(horizontal, x_scale)
        x_values = tuple(t.value for t in ticks)
        if vertical is not None and any(
            exceeds(plot.x - pt(4), t.center - t.bounds.width / 2) for t in ticks
        ):
            # A wide x tick occupies the lower-left corner. Keep the bottom
            # y tick above it, without shifting either grid line.
            top, bottom = vertical.limits
            vertical = replace(vertical, limits=(top, min(bottom, baseline + pt(4))))
        for x, center, label, bounds, _ in ticks:
            if x_axis.grid and plot.x < x < plot.x + plot.width:
                result.append(Line(Point(x, plot.y), Point(x, baseline), grid_stroke))
            result.append(
                Line(Point(x, baseline), Point(x, baseline + pt(4)), axis_stroke)
            )
            result.append(
                CanvasText(
                    label,
                    Point(center, baseline + pt(6) + bounds.height / 2),
                    typography=ChartTickTextStyle,
                    color=ChartAxisColor,
                    horizontal_alignment="center",
                    vertical_alignment="center",
                    rotation=x_axis.label_rotation,
                )
            )
        if x_axis.title:
            tick_height = max((t.bounds.height for t in ticks), default=pt(0))
            result.append(
                CanvasText(
                    x_axis.title,
                    Point(
                        horizontal.title_center(plot.x + plot.width / 2),
                        baseline + pt(8) + tick_height + pt(4),
                    ),
                    typography=ChartAxisTitleTextStyle,
                    color=ChartAxisColor,
                    horizontal_alignment="center",
                )
            )
    if vertical is not None:
        y_axis = vertical.spec
        result.append(
            Line(
                Point(plot.x, plot.y),
                Point(plot.x, plot.y + plot.height),
                axis_stroke,
            )
        )
        ticks = _tick_items(vertical, y_scale)
        y_values = tuple(t.value for t in ticks)
        for y, center, label, bounds, _ in ticks:
            if y_axis.grid and plot.y < y < plot.y + plot.height:
                result.append(
                    Line(Point(plot.x, y), Point(plot.x + plot.width, y), grid_stroke)
                )
            result.append(Line(Point(plot.x - pt(4), y), Point(plot.x, y), axis_stroke))
            result.append(
                CanvasText(
                    label,
                    Point(plot.x - pt(6) - bounds.width / 2, center),
                    typography=ChartTickTextStyle,
                    color=ChartAxisColor,
                    horizontal_alignment="center",
                    vertical_alignment="center",
                    rotation=y_axis.label_rotation,
                )
            )
        if y_axis.title:
            label_width = max((t.bounds.width for t in ticks), default=pt(0))
            result.append(
                CanvasText(
                    y_axis.title,
                    Point(
                        plot.x - label_width - pt(12) - vertical.title.height / 2,
                        vertical.title_center(plot.y + plot.height / 2),
                    ),
                    typography=ChartAxisTitleTextStyle,
                    color=ChartAxisColor,
                    horizontal_alignment="center",
                    vertical_alignment="center",
                    rotation=-90,
                )
            )
    return AxisDrawing(tuple(result), x_values, y_values)


def _ticks(scale: ResolvedPositionScale, axis: Axis) -> tuple[float | Hashable, ...]:
    if axis.ticks is not None:
        if isinstance(scale, BandScale):
            return tuple(v for v in axis.ticks if v in scale)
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


class _Tick(NamedTuple):
    position: Length
    center: Length
    label: str
    bounds: Bounds
    value: Hashable


def _tick_items(
    measured: MeasuredAxis, scale: ResolvedPositionScale
) -> tuple[_Tick, ...]:
    axis = measured.spec
    automatic = axis.ticks is None and axis.label_policy == "automatic"
    horizontal = measured.channel == "x"
    low, high = measured.limits
    items = []
    spans = []
    for value, label, bounds in measured.ticks:
        position = _position(scale, value)
        extent = bounds.width if horizontal else bounds.height
        if automatic and extent > high - low:
            continue
        # Shift only the label when centered text would escape the frame.
        # Keep tick marks and grid lines on the shared data scale.
        half = extent / 2
        center = (
            max(low + half, min(position, high - half))
            if extent <= high - low
            else position
        )
        items.append(_Tick(position, center, label, bounds, value))
        ordered = center if horizontal else -center
        spans.append((ordered - half, ordered + half))
    if not automatic or len(items) < 2:
        return tuple(items)
    # Select in domain order, keeping both extremes whenever they fit.
    selected = [items[0]]
    cursor = spans[0][1] + pt(6)
    if cursor <= spans[-1][0]:
        for item, (start, end) in zip(items[1:-1], spans[1:-1]):
            if cursor <= start and end + pt(6) <= spans[-1][0]:
                selected.append(item)
                cursor = end + pt(6)
        selected.append(items[-1])
    return tuple(selected)


def _position(scale: ResolvedPositionScale, value: float | Hashable) -> Length:
    if not isinstance(scale, BandScale):
        assert isinstance(value, (int, float))
        return scale(float(value))
    return scale.center(value)


def _measure_title(canvas: CanvasContext, text: str) -> Bounds:
    return CanvasText(
        text, Point(pt(0), pt(0)), typography=ChartAxisTitleTextStyle
    ).measured_anchor_bounds(canvas)

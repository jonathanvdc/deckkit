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

GRID_WIDTH = pt(0.5)
AXIS_WIDTH = pt(1)
_AXIS_STROKE = Stroke(ChartAxisColor, AXIS_WIDTH)
_TICK_LENGTH = pt(4)
_LABEL_GAP = pt(2)
_LABEL_CLEARANCE = pt(6)
_CORNER = _LABEL_CLEARANCE - _LABEL_GAP
_TITLE_GAP = pt(6)


@dataclass(frozen=True)
class Axis:
    title: str | None = None
    tick_count: int = 5
    ticks: tuple[Hashable, ...] | None = None
    formatter: Callable[[object], str] | None = None
    grid: bool = True
    label_policy: Literal["automatic", "all", "none"] = "automatic"
    label_rotation: float = 0.0
    line: Stroke | None = _AXIS_STROKE
    tick_mark: Stroke | None = _AXIS_STROKE

    def __post_init__(self) -> None:
        check_tick_count(self.tick_count)
        if not isinstance(self.grid, bool):
            raise TypeError("Axis.grid must be a boolean")
        if self.formatter is not None and not callable(self.formatter):
            raise TypeError("Axis formatter must be callable")
        for name, stroke in (("line", self.line), ("tick_mark", self.tick_mark)):
            if stroke is not None and not isinstance(stroke, Stroke):
                raise TypeError(f"Axis.{name} must be a Stroke or None")
        if self.label_policy not in ("automatic", "all", "none"):
            raise ValueError("Axis label policy must be automatic, all or none")
        if not isfinite(self.label_rotation):
            raise ValueError("Axis label rotation must be finite")


DEFAULT_AXIS = Axis()


def _cap(stroke: Stroke | None) -> Length:
    return stroke.width / 2 if stroke and stroke.line_cap != "butt" else pt(0)


@dataclass(frozen=True)
class MeasuredAxis:
    spec: Axis
    channel: Literal["x", "y"]
    limits: tuple[Length, Length]
    ticks: tuple[tuple[Hashable, str, Bounds], ...]
    title: Bounds
    corner_ink: Length = pt(0)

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
    def tick_length(self) -> Length:
        if not self.spec.tick_mark or not self.ticks:
            return pt(0)
        # Keep the exposed length constant when the baseline grows thicker.
        return _TICK_LENGTH + max(pt(0), self.line_depth - AXIS_WIDTH / 2)

    @property
    def end_ink(self) -> Length:
        """Space along the axis for the line caps and outermost tick strokes."""
        tick = self.spec.tick_mark
        return max(
            _cap(self.spec.line), tick.width / 2 if tick and self.ticks else pt(0)
        )

    @property
    def line_depth(self) -> Length:
        return self.spec.line.width / 2 if self.spec.line else pt(0)

    @property
    def tick_depth(self) -> Length:
        return self.tick_length + (_cap(self.spec.tick_mark) if self.ticks else pt(0))

    @property
    def inward_depth(self) -> Length:
        return max(self.line_depth, _cap(self.spec.tick_mark) if self.ticks else pt(0))

    @property
    def label_offset(self) -> Length:
        outside = max(self.tick_depth, self.line_depth, self.corner_ink)
        return max(_LABEL_CLEARANCE, outside + _LABEL_GAP)

    def title_offset(self, label_depth: Length) -> Length:
        if label_depth > pt(0):
            return self.label_offset + label_depth + _TITLE_GAP
        return self.label_offset

    @property
    def thickness(self) -> Length:
        tick = max(
            (b.height if self.channel == "x" else b.width for _, _, b in self.ticks),
            default=pt(0),
        )
        if self.spec.title:
            return self.title_offset(tick) + self.title.height
        return (
            self.label_offset + tick + _LABEL_GAP if tick > pt(0) else self.tick_depth
        )


@dataclass(frozen=True)
class _AxisSpace:
    """Insets in one dimension, measured from the origin toward the far edge."""

    near: Length
    far: Length
    minimum: Length

    @classmethod
    def fit(
        cls,
        axis: MeasuredAxis | None,
        end_ink: Length,
        near_margin: Length,
        far_margin: Length,
    ) -> _AxisSpace:
        # The baseline and perpendicular stroke ends can use existing chart
        # margins. Labels and tick marks stay inside the author’s plot insets.
        outside = max(end_ink, axis.line_depth if axis else pt(0))
        near = max(axis.thickness if axis else pt(0), outside - near_margin)
        far = max(pt(0), end_ink - far_margin)
        inside = axis.inward_depth if axis else pt(0)
        return cls(near, far, near + max(far + pt(1), inside - far_margin))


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
        frame: Bounds,
        horizontal: MeasuredAxis | None,
        vertical: MeasuredAxis | None,
    ) -> AxisLayout:
        x_ink = horizontal.end_ink if horizontal else pt(0)
        y_ink = vertical.end_ink if vertical else pt(0)
        if horizontal and vertical:
            horizontal = replace(horizontal, corner_ink=y_ink)
            vertical = replace(vertical, corner_ink=x_ink)
        left = area.x - frame.x
        top = area.y - frame.y
        x = _AxisSpace.fit(vertical, x_ink, left, frame.width - area.width - left)
        y = _AxisSpace.fit(horizontal, y_ink, frame.height - area.height - top, top)
        size.require(
            width=size.width - area.width + x.minimum,
            height=size.height - area.height + y.minimum,
            reason="Chart insets, axes and legend leave no room for the plot",
        )
        plot = Bounds(
            area.x + x.near,
            area.y + y.far,
            area.width - x.near - x.far,
            area.height - y.near - y.far,
        )
        if horizontal and vertical:
            # Give the corner to the x labels if the y title and mandatory
            # ticks can fit above it. Otherwise keep the x text to the right.
            top, limit = vertical.limits
            corner = plot.y + plot.height + _CORNER
            if vertical.minimum_length > corner - top:
                start, end = horizontal.limits
                horizontal = replace(
                    horizontal, limits=(max(start, plot.x - _CORNER), end)
                )
            elif (
                horizontal.title_center(plot.center.x) - horizontal.title.width / 2
                < plot.x - _CORNER
            ):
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
    x_ticks = _tick_items(horizontal, x_scale) if horizontal else ()
    if horizontal:
        result.extend(_draw_axis(plot, horizontal, x_ticks))
    if vertical and any(
        exceeds(plot.x - _CORNER, t.center - t.bounds.width / 2) for t in x_ticks
    ):
        # Give a wide x tick the lower-left corner without shifting any data.
        top, bottom = vertical.limits
        vertical = replace(
            vertical, limits=(top, min(bottom, plot.y + plot.height + _CORNER))
        )
    y_ticks = _tick_items(vertical, y_scale) if vertical else ()
    if vertical:
        result.extend(_draw_axis(plot, vertical, y_ticks))
    return AxisDrawing(
        tuple(result), tuple(t.value for t in x_ticks), tuple(t.value for t in y_ticks)
    )


def _draw_axis(
    plot: Bounds, axis: MeasuredAxis, ticks: tuple[_Tick, ...]
) -> list[CanvasElement]:
    """Draw in axis coordinates. Positive distances point out of the plot."""
    spec = axis.spec
    horizontal = axis.channel == "x"
    start, end, depth = (
        (plot.x, plot.x + plot.width, plot.height)
        if horizontal
        else (plot.y, plot.y + plot.height, plot.width)
    )

    def point(along: Length, outside: Length = pt(0)) -> Point:
        return (
            Point(along, plot.y + plot.height + outside)
            if horizontal
            else Point(plot.x - outside, along)
        )

    grid = Stroke(ChartGridColor, GRID_WIDTH)
    result: list[CanvasElement] = []
    if spec.line:
        result.append(Line(point(start), point(end), spec.line))
    label_depth = pt(0)
    for tick in ticks:
        pos = tick.position
        if spec.grid and start < pos < end:
            result.append(Line(point(pos, -depth), point(pos), grid))
        if spec.tick_mark:
            result.append(
                Line(point(pos), point(pos, axis.tick_length), spec.tick_mark)
            )
        if spec.label_policy == "none":
            continue
        size = tick.bounds.height if horizontal else tick.bounds.width
        label_depth = max(label_depth, size)
        result.append(
            CanvasText(
                tick.label,
                point(tick.center, axis.label_offset + size / 2),
                typography=ChartTickTextStyle,
                color=ChartAxisColor,
                horizontal_alignment="center",
                vertical_alignment="center",
                rotation=spec.label_rotation,
            )
        )
    if spec.title:
        center = axis.title_center((start + end) / 2)
        result.append(
            CanvasText(
                spec.title,
                point(center, axis.title_offset(label_depth) + axis.title.height / 2),
                typography=ChartAxisTitleTextStyle,
                color=ChartAxisColor,
                horizontal_alignment="center",
                vertical_alignment="center",
                rotation=0 if horizontal else -90,
            )
        )
    return result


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
    if axis.label_policy == "none":
        empty = Bounds(pt(0), pt(0), pt(0), pt(0))
        return tuple((value, "", empty) for value in values)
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

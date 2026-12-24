from __future__ import annotations

from collections.abc import Callable, Hashable, Iterable
from dataclasses import dataclass
from itertools import groupby
from typing import Generic, Literal, TypeVar, Union, cast

from ..canvas import (
    CanvasContext,
    CanvasElement,
    CanvasText,
    Ellipse,
    LineTo,
    MoveTo,
    Path,
    Rect,
    Stroke,
)
from ..drawables import Bounds
from ..geometry import Point
from ..theme import AccentColor, ChartDataLabelTextStyle, ColorStyle, PrimaryColor
from ..units import Length, pt, require_length
from .content import ChartContent, ChartOverflow, DomainContribution, DomainKind, Value
from .context import ChartContext

Datum = TypeVar("Datum")
PositionValue = Union[float, Hashable]
StyleValue = Union[ColorStyle, Callable[[Datum], ColorStyle]]
RadiusValue = Union[Length, Callable[[Datum], Length]]
_DEFAULT_LINE_STROKE = Stroke(AccentColor, pt(1.5), line_cap="round", line_join="round")
_BAR_LABEL_GAP = pt(4)
_POINT_LABEL_GAP = pt(10)


def _label_bounds(canvas: CanvasContext, text: str) -> Bounds:
    return CanvasText(
        text, Point(pt(0), pt(0)), typography=ChartDataLabelTextStyle
    ).measured_anchor_bounds(canvas)


@dataclass(frozen=True)
class PointMark(ChartContent, Generic[Datum]):
    """Plot observations, optionally labeling selected points in their fill color.

    The label accessor returns one line of text or None to skip a point.
    """

    data: tuple[Datum, ...]
    x: Value[Datum, PositionValue]
    y: Value[Datum, PositionValue]
    color: Value[Datum, Hashable] | None = None
    fill: StyleValue[Datum] = AccentColor
    radius: RadiusValue[Datum] = pt(3)
    key: Callable[[Datum], str | int] | None = None
    series: str | None = None
    x_kind: DomainKind | None = None
    y_kind: DomainKind | None = None
    label: Callable[[Datum], str | None] | None = None

    def __init__(
        self,
        data: Iterable[Datum],
        *,
        x: Value[Datum, PositionValue],
        y: Value[Datum, PositionValue],
        color: Value[Datum, Hashable] | None = None,
        fill: StyleValue[Datum] = AccentColor,
        radius: RadiusValue[Datum] = pt(3),
        key: Callable[[Datum], str | int] | None = None,
        series: str | None = None,
        x_kind: DomainKind | None = None,
        y_kind: DomainKind | None = None,
        label: Callable[[Datum], str | None] | None = None,
    ) -> None:
        object.__setattr__(self, "data", tuple(data))
        object.__setattr__(self, "x", x)
        object.__setattr__(self, "y", y)
        object.__setattr__(self, "color", color)
        object.__setattr__(self, "fill", fill)
        object.__setattr__(self, "radius", radius)
        object.__setattr__(self, "key", key)
        object.__setattr__(self, "series", series or y.label)
        object.__setattr__(self, "x_kind", x_kind)
        object.__setattr__(self, "y_kind", y_kind)
        object.__setattr__(self, "label", label)
        if not callable(x) or not callable(y):
            raise TypeError("PointMark x and y values must be callable")
        if key is not None and not callable(key):
            raise TypeError("PointMark key must be callable")
        if label is not None and not callable(label):
            raise TypeError("PointMark label must be callable")
        if not callable(radius):
            require_length(radius)
            if radius <= pt(0):
                raise ValueError("PointMark radius must be positive")

    def domain_contributions(self) -> tuple[DomainContribution, ...]:
        x_values = tuple(self.x(datum) for datum in self.data)
        y_values = tuple(self.y(datum) for datum in self.data)
        position = (
            _contribution("x", x_values, self.x_kind),
            _contribution("y", y_values, self.y_kind),
        )
        if self.color is None:
            return position
        return (
            *position,
            DomainContribution.categorical(
                "color",
                (self.color(datum) for datum in self.data),
                label=self.color.label,
            ),
        )

    def _radius(self, datum: Datum) -> Length:
        radius = self.radius(datum) if callable(self.radius) else self.radius
        require_length(radius)
        if radius <= pt(0):
            raise ValueError("PointMark radius must be positive")
        return radius

    def overflow(self) -> ChartOverflow:
        radius = max(map(self._radius, self.data), default=pt(0))
        return ChartOverflow(radius, radius, radius, radius)

    def measured_overflow(self, canvas: CanvasContext) -> ChartOverflow:
        if self.label is None:
            return self.overflow()
        left = right = vertical = pt(0)
        for datum in self.data:
            radius = self._radius(datum)
            left = max(left, radius)
            right = max(right, radius)
            vertical = max(vertical, radius)
            label = self.label(datum)
            if label is not None:
                bounds = _label_bounds(canvas, label)
                right = max(right, radius + _POINT_LABEL_GAP + bounds.width)
                vertical = max(vertical, bounds.height / 2)
        return ChartOverflow(vertical, right, vertical, left)

    def lower(self, context: ChartContext) -> Iterable[CanvasElement]:
        result: list[CanvasElement] = []
        labels: list[CanvasText] = []
        for datum in self.data:
            radius = self._radius(datum)
            fill = (
                context.color(self.color(datum))
                if self.color is not None
                else self.fill(datum)
                if callable(self.fill)
                else self.fill
            )
            center_x = context.center("x", self.x(datum))
            center_y = context.center("y", self.y(datum))
            key = (
                _datum_key(self.series or self.y.label, self.key(datum))
                if self.key
                else None
            )
            result.append(
                Ellipse(
                    Bounds(
                        center_x - radius,
                        center_y - radius,
                        radius * 2,
                        radius * 2,
                    ),
                    fill=fill,
                    key=key,
                )
            )
            label = self.label(datum) if self.label is not None else None
            if label is not None:
                labels.append(
                    CanvasText(
                        label,
                        Point(center_x + radius + _POINT_LABEL_GAP, center_y),
                        typography=ChartDataLabelTextStyle,
                        color=fill,
                        vertical_alignment="center",
                        key=f"label:{key}" if key else None,
                    )
                )
        return (*result, *labels)


@dataclass(frozen=True)
class LineMark(ChartContent, Generic[Datum]):
    """Connect observations in input order, breaking the line at missing y values."""

    data: tuple[Datum, ...]
    x: Value[Datum, PositionValue]
    y: Value[Datum, float | None]
    stroke: Stroke
    point_radius: Length
    key: Callable[[Datum], str | int] | None
    series: str | None
    x_kind: DomainKind | None

    def __init__(
        self,
        data: Iterable[Datum],
        *,
        x: Value[Datum, PositionValue],
        y: Value[Datum, float | None],
        stroke: Stroke = _DEFAULT_LINE_STROKE,
        point_radius: Length = pt(2),
        key: Callable[[Datum], str | int] | None = None,
        series: str | None = None,
        x_kind: DomainKind | None = None,
    ) -> None:
        if not callable(x) or not callable(y):
            raise TypeError("LineMark x and y values must be callable")
        if not isinstance(stroke, Stroke):
            raise TypeError("LineMark.stroke must be a Stroke")
        require_length(point_radius)
        if point_radius < pt(0):
            raise ValueError("LineMark point radius must be nonnegative")
        if key is not None and not callable(key):
            raise TypeError("LineMark key must be callable")
        object.__setattr__(self, "data", tuple(data))
        object.__setattr__(self, "x", x)
        object.__setattr__(self, "y", y)
        object.__setattr__(self, "stroke", stroke)
        object.__setattr__(self, "point_radius", point_radius)
        object.__setattr__(self, "key", key)
        object.__setattr__(self, "series", series)
        object.__setattr__(self, "x_kind", x_kind)

    def domain_contributions(self) -> tuple[DomainContribution, ...]:
        return (
            _contribution(
                "x", tuple(self.x(datum) for datum in self.data), self.x_kind
            ),
            _contribution(
                "y",
                tuple(
                    observation
                    for datum in self.data
                    if (observation := self.y(datum)) is not None
                ),
                "quantitative",
            ),
        )

    def overflow(self) -> ChartOverflow:
        inset = max(self.stroke.width / 2, self.point_radius)
        return ChartOverflow(inset, inset, inset, inset)

    def lower(self, context: ChartContext) -> Iterable[CanvasElement]:
        inset = self.overflow().left
        plot = context.plot_bounds
        if min(plot.width, plot.height) <= inset * 2:
            return
        observations = ((i, datum, self.y(datum)) for i, datum in enumerate(self.data))
        for present, group in groupby(observations, lambda item: item[2] is not None):
            if not present:
                continue
            run = tuple(group)
            index, first_datum, _ = run[0]
            points = tuple(
                Point(
                    context.center("x", self.x(datum)), context.position("y", ordinate)
                )
                for _, datum, ordinate in run
                if ordinate is not None
            )
            cluster_key = None
            if self.key is not None or self.series is not None:
                anchor = self.key(first_datum) if self.key is not None else index
                cluster_key = f"series:{self.series or self.y.label}/run:{anchor}"
            if len(points) > 1:
                yield Path(
                    (MoveTo(points[0]), *(LineTo(point) for point in points[1:])),
                    stroke=self.stroke,
                    key=cluster_key,
                )
            elif self.point_radius > pt(0):
                point = points[0]
                radius = self.point_radius
                yield Ellipse(
                    Bounds(point.x - radius, point.y - radius, radius * 2, radius * 2),
                    fill=self.stroke.style,
                    fill_opacity=self.stroke.opacity,
                    key=cluster_key,
                )


@dataclass(frozen=True)
class BarMark(ChartContent, Generic[Datum]):
    data: tuple[Datum, ...]
    x: Value[Datum, PositionValue]
    y: Value[Datum, PositionValue]
    color: Value[Datum, Hashable] | None
    orientation: Literal["vertical", "horizontal"]
    baseline: float
    fill: StyleValue[Datum]
    key: Callable[[Datum], str | int] | None
    series: str
    label: Callable[[Datum], str] | None

    def __init__(
        self,
        data: Iterable[Datum],
        *,
        x: Value[Datum, PositionValue],
        y: Value[Datum, PositionValue],
        color: Value[Datum, Hashable] | None = None,
        orientation: Literal["vertical", "horizontal"] = "vertical",
        baseline: float = 0,
        fill: StyleValue[Datum] = AccentColor,
        key: Callable[[Datum], str | int] | None = None,
        series: str | None = None,
        label: Callable[[Datum], str] | None = None,
    ) -> None:
        if orientation not in ("vertical", "horizontal"):
            raise ValueError("BarMark orientation must be vertical or horizontal")
        object.__setattr__(self, "data", tuple(data))
        object.__setattr__(self, "x", x)
        object.__setattr__(self, "y", y)
        object.__setattr__(self, "color", color)
        object.__setattr__(self, "orientation", orientation)
        object.__setattr__(self, "baseline", float(baseline))
        object.__setattr__(self, "fill", fill)
        object.__setattr__(self, "key", key)
        object.__setattr__(self, "label", label)
        object.__setattr__(
            self,
            "series",
            series or (y.label if orientation == "vertical" else x.label),
        )
        if key is not None and not callable(key):
            raise TypeError("BarMark key must be callable")
        if label is not None and not callable(label):
            raise TypeError("BarMark label must be callable")

    def domain_contributions(self) -> tuple[DomainContribution, ...]:
        x_values = tuple(self.x(datum) for datum in self.data)
        y_values = tuple(self.y(datum) for datum in self.data)
        if self.orientation == "vertical":
            position = (
                _contribution("x", x_values, "categorical"),
                _quantitative_with_baseline("y", y_values, self.baseline),
            )
        else:
            position = (
                _quantitative_with_baseline("x", x_values, self.baseline),
                _contribution("y", y_values, "categorical"),
            )
        if self.color is None:
            return position
        return (
            *position,
            DomainContribution.categorical(
                "color",
                (self.color(datum) for datum in self.data),
                label=self.color.label,
            ),
        )

    def lower(self, context: ChartContext) -> Iterable[CanvasElement]:
        result: list[CanvasElement] = []
        for datum in self.data:
            fill = (
                context.color(self.color(datum))
                if self.color is not None
                else self.fill(datum)
                if callable(self.fill)
                else self.fill
            )
            if self.orientation == "vertical":
                x = context.position("x", self.x(datum))
                width = context.bandwidth("x")
                value = context.position("y", self.y(datum))
                baseline = context.position("y", self.baseline)
                bounds = Bounds(
                    x, min(value, baseline), width, _distance(value, baseline)
                )
            else:
                y = context.position("y", self.y(datum))
                height = context.bandwidth("y")
                value = context.position("x", self.x(datum))
                baseline = context.position("x", self.baseline)
                bounds = Bounds(
                    min(value, baseline), y, _distance(value, baseline), height
                )
            result.append(
                Rect(
                    bounds,
                    fill=fill,
                    key=_datum_key(self.series, self.key(datum)) if self.key else None,
                )
            )
            if self.label is not None:
                if self.orientation == "vertical":
                    position = Point(
                        x + width / 2, min(value, baseline) - _BAR_LABEL_GAP
                    )
                    horizontal_alignment: Literal["left", "center", "right"] = "center"
                    vertical_alignment: Literal["top", "center", "bottom"] = "bottom"
                else:
                    position = Point(
                        max(value, baseline) + _BAR_LABEL_GAP, y + height / 2
                    )
                    horizontal_alignment = "left"
                    vertical_alignment = "center"
                result.append(
                    CanvasText(
                        self.label(datum),
                        position,
                        typography=ChartDataLabelTextStyle,
                        color=PrimaryColor,
                        horizontal_alignment=horizontal_alignment,
                        vertical_alignment=vertical_alignment,
                    )
                )
        return tuple(result)

    def overflow(self) -> ChartOverflow:
        if self.label is None:
            return ChartOverflow()
        return (
            ChartOverflow(top=pt(18))
            if self.orientation == "vertical"
            else ChartOverflow(right=pt(48))
        )

    def measured_overflow(self, canvas: CanvasContext) -> ChartOverflow:
        minimum = self.overflow()
        if self.label is None:
            return minimum
        labels = (self.label(datum) for datum in self.data)
        sizes = (_label_bounds(canvas, label) for label in labels)
        if self.orientation == "vertical":
            height = max((b.height for b in sizes), default=pt(0))
            return ChartOverflow(top=max(minimum.top, height + _BAR_LABEL_GAP))
        width = max((b.width for b in sizes), default=pt(0))
        return ChartOverflow(right=max(minimum.right, width + _BAR_LABEL_GAP))


def _contribution(
    channel: Literal["x", "y"],
    values: tuple[PositionValue, ...],
    kind: DomainKind | None,
) -> DomainContribution:
    resolved_kind = kind or (
        "quantitative"
        if all(isinstance(item, (int, float)) for item in values)
        else "categorical"
    )
    if resolved_kind == "quantitative":
        if not all(isinstance(item, (int, float)) for item in values):
            raise TypeError(f"Quantitative chart {channel} values must be numeric")
        return DomainContribution.quantitative(
            channel, (float(cast(float, item)) for item in values)
        )
    return DomainContribution.categorical(channel, values)


def _datum_key(series: str, key: str | int) -> str:
    return f"series:{series}/datum:{key}"


def _quantitative_with_baseline(
    channel: Literal["x", "y"], values: tuple[PositionValue, ...], baseline: float
) -> DomainContribution:
    contribution = _contribution(channel, values, "quantitative")
    return DomainContribution.quantitative(
        channel,
        (*(float(cast(float, value)) for value in contribution.values), baseline),
        include_zero=baseline == 0,
    )


def _distance(first: Length, second: Length) -> Length:
    return first - second if first >= second else second - first

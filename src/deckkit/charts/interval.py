"""A point estimate with lower and upper bounds on a chart."""

from __future__ import annotations

from collections.abc import Callable, Hashable, Iterable
from dataclasses import dataclass
from math import isfinite
from typing import Generic, Literal, TypeVar

from ..canvas import CanvasElement, Ellipse, Line, Stroke
from ..drawables import Bounds
from ..geometry import Point
from ..theme import AccentColor, ColorStyle, PrimaryColor
from ..units import Length, pt, require_length
from ._marks import check_channels
from .content import (
    ChartContent,
    ChartOverflow,
    DomainContribution,
    MarkLayout,
    MarkPlan,
    PreparedChartContent,
    Value,
)
from .context import ChartContext
from .keys import (
    SeriesKeys,
    interval_key,
    interval_parts,
    validate_observation_keys,
    validate_series_name,
)

Datum = TypeVar("Datum")
_Axis = Literal["x", "y"]
_DEFAULT_STROKE = Stroke(AccentColor, pt(1.5))


@dataclass(frozen=True)
class IntervalMark(ChartContent, Generic[Datum]):
    """Show a point estimate and interval for each category."""

    data: tuple[Datum, ...]
    category: Value[Datum, Hashable]
    estimate: Value[Datum, float | None]
    lower_bound: Value[Datum, float | None]
    upper_bound: Value[Datum, float | None]
    orientation: Literal["horizontal", "vertical"]
    stroke: Stroke
    point_fill: ColorStyle
    point_radius: Length
    cap_length: Length
    key: Callable[[Datum], str | int] | None
    series: str
    visible: Callable[[Datum], bool] | None

    def __init__(
        self,
        data: Iterable[Datum],
        *,
        category: Value[Datum, Hashable],
        estimate: Value[Datum, float | None],
        lower: Value[Datum, float | None],
        upper: Value[Datum, float | None],
        orientation: Literal["horizontal", "vertical"] = "horizontal",
        stroke: Stroke = _DEFAULT_STROKE,
        point_fill: ColorStyle = PrimaryColor,
        point_radius: Length = pt(2.5),
        cap_length: Length = pt(6),
        key: Callable[[Datum], str | int] | None = None,
        series: str | None = None,
        visible: Callable[[Datum], bool] | None = None,
    ) -> None:
        if orientation not in ("horizontal", "vertical"):
            raise ValueError("IntervalMark orientation must be horizontal or vertical")
        check_channels(category=category, estimate=estimate, lower=lower, upper=upper)
        if not isinstance(stroke, Stroke):
            raise TypeError("IntervalMark.stroke must be a Stroke")
        if key is not None and not callable(key):
            raise TypeError("IntervalMark key must be callable")
        for length in (point_radius, cap_length):
            require_length(length)
            if length < pt(0):
                raise ValueError(
                    "IntervalMark point radius and cap length must be nonnegative"
                )
        if visible is not None and not callable(visible):
            raise TypeError("IntervalMark visible must be callable")
        object.__setattr__(self, "visible", visible)
        object.__setattr__(self, "data", tuple(data))
        object.__setattr__(self, "category", category)
        object.__setattr__(self, "estimate", estimate)
        object.__setattr__(self, "lower_bound", lower)
        object.__setattr__(self, "upper_bound", upper)
        object.__setattr__(self, "orientation", orientation)
        object.__setattr__(self, "stroke", stroke)
        object.__setattr__(self, "point_fill", point_fill)
        object.__setattr__(self, "point_radius", point_radius)
        object.__setattr__(self, "cap_length", cap_length)
        object.__setattr__(self, "key", key)
        if series is not None:
            validate_series_name(series)
        object.__setattr__(self, "series", series or estimate.label)

    def _interval(self, datum: Datum) -> tuple[float, float, float] | None:
        estimate, lower, upper = (
            self.estimate(datum),
            self.lower_bound(datum),
            self.upper_bound(datum),
        )
        if estimate is None or lower is None or upper is None:
            return None
        if not all(isfinite(number) for number in (estimate, lower, upper)):
            raise ValueError("IntervalMark values must be finite")
        if lower > upper:
            raise ValueError("IntervalMark lower bounds must not exceed upper bounds")
        return estimate, lower, upper

    def prepare(self) -> PreparedChartContent:
        keys = SeriesKeys(self.series)
        data = tuple(
            _Interval(
                keys.datum(self.key(row)) if self.key is not None else None,
                self.category(row),
                self._interval(row),
                self.visible is None or self.visible(row),
            )
            for row in self.data
        )
        if self.key is not None:
            validate_observation_keys((None, item.prefix) for item in data)
        return _Intervals(self, data)


@dataclass(frozen=True)
class _Interval:
    prefix: str | None
    category: Hashable
    values: tuple[float, float, float] | None
    visible: bool


@dataclass(frozen=True)
class _Intervals(PreparedChartContent, Generic[Datum]):
    mark: IntervalMark[Datum]
    data: tuple[_Interval, ...]

    def domain_contributions(self) -> tuple[DomainContribution, ...]:
        magnitude, category = self._axes()
        return (
            DomainContribution.quantitative(
                magnitude,
                (number for item in self.data for number in item.values or ()),
            ),
            DomainContribution.categorical(
                category, (item.category for item in self.data)
            ),
        )

    def _axes(self) -> tuple[_Axis, _Axis]:
        return ("x", "y") if self.mark.orientation == "horizontal" else ("y", "x")

    def plan(self, context: ChartContext) -> MarkPlan:
        along = max(self.mark.point_radius, self.mark.stroke.width / 2)
        across = max(
            self.mark.point_radius,
            self.mark.cap_length / 2 + self.mark.stroke.width / 2,
        )
        if self.mark.orientation == "horizontal":
            return MarkPlan(
                self.layout,
                ChartOverflow(top=across, bottom=across, left=along, right=along),
            )
        return MarkPlan(
            self.layout,
            ChartOverflow(top=along, bottom=along, left=across, right=across),
        )

    def layout(self, context: ChartContext) -> MarkLayout:
        _, category = self._axes()
        result = MarkLayout()
        for item in self.data:
            if item.values is None or not context.contains(category, item.category):
                continue
            center = context.center(category, item.category)
            for element in self._elements(context, item.prefix, center, item.values):
                result.add(element, visible=item.visible)
        if self.mark.key is not None:
            result.declare(
                name
                for item in self.data
                if item.prefix is not None
                for name in interval_parts(item.prefix)
            )
        return result

    def _elements(
        self,
        context: ChartContext,
        prefix: str | None,
        center: Length,
        offsets: tuple[float, float, float],
    ) -> Iterable[CanvasElement]:
        horizontal = self.mark.orientation == "horizontal"
        magnitude, _ = self._axes()

        def point(along: Length, across: Length) -> Point:
            return Point(along, across) if horizontal else Point(across, along)

        estimate, lower, upper = (
            context.position(magnitude, value) for value in offsets
        )
        if lower != upper:
            yield Line(
                point(lower, center),
                point(upper, center),
                self.mark.stroke,
                key=interval_key(prefix, "interval") if prefix is not None else None,
            )
        if self.mark.cap_length > pt(0):
            caps: tuple[tuple[Length, Literal["lower", "upper"]], ...] = (
                ((lower, "lower"), (upper, "upper"))
                if lower != upper
                else ((lower, "lower"),)
            )
            for edge, name in caps:
                yield Line(
                    point(edge, center - self.mark.cap_length / 2),
                    point(edge, center + self.mark.cap_length / 2),
                    self.mark.stroke,
                    key=interval_key(prefix, name) if prefix is not None else None,
                )
        if self.mark.point_radius > pt(0) and context.contains(magnitude, offsets[0]):
            radius = self.mark.point_radius
            dot = point(estimate, center)
            yield Ellipse(
                Bounds(dot.x - radius, dot.y - radius, radius * 2, radius * 2),
                fill=self.mark.point_fill,
                key=interval_key(prefix, "estimate") if prefix is not None else None,
            )

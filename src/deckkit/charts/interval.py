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
from .content import (
    ChartContent,
    ChartOverflow,
    DomainContribution,
    MarkLayout,
    MarkMeasurement,
    Value,
)
from .context import ChartContext

Datum = TypeVar("Datum")
_Axis = Literal["x", "y"]
_DEFAULT_STROKE = Stroke(AccentColor, pt(1.5))


@dataclass(frozen=True)
class IntervalMark(ChartContent, Generic[Datum]):
    """Show a point estimate and interval for each category."""

    data: tuple[Datum, ...]
    category: Value[Datum, Hashable]
    estimate: Value[Datum, float]
    lower_bound: Value[Datum, float]
    upper_bound: Value[Datum, float]
    orientation: Literal["horizontal", "vertical"]
    stroke: Stroke
    point_fill: ColorStyle
    point_radius: Length
    cap_length: Length
    key: Callable[[Datum], str | int] | None
    series: str

    def __init__(
        self,
        data: Iterable[Datum],
        *,
        category: Value[Datum, Hashable],
        estimate: Value[Datum, float],
        lower: Value[Datum, float],
        upper: Value[Datum, float],
        orientation: Literal["horizontal", "vertical"] = "horizontal",
        stroke: Stroke = _DEFAULT_STROKE,
        point_fill: ColorStyle = PrimaryColor,
        point_radius: Length = pt(2.5),
        cap_length: Length = pt(6),
        key: Callable[[Datum], str | int] | None = None,
        series: str | None = None,
    ) -> None:
        if orientation not in ("horizontal", "vertical"):
            raise ValueError("IntervalMark orientation must be horizontal or vertical")
        if not all(callable(channel) for channel in (category, estimate, lower, upper)):
            raise TypeError("IntervalMark channels must be callable")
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
        object.__setattr__(self, "series", series or estimate.label)

    def _interval(self, datum: Datum) -> tuple[float, float, float]:
        estimate, lower, upper = (
            self.estimate(datum),
            self.lower_bound(datum),
            self.upper_bound(datum),
        )
        if not all(isfinite(number) for number in (estimate, lower, upper)):
            raise ValueError("IntervalMark values must be finite")
        if lower > upper:
            raise ValueError("IntervalMark lower bounds must not exceed upper bounds")
        return estimate, lower, upper

    def domain_contributions(self) -> tuple[DomainContribution, ...]:
        magnitude, category = self._axes()
        return (
            DomainContribution.quantitative(
                magnitude,
                (number for item in self.data for number in self._interval(item)),
            ),
            DomainContribution.categorical(
                category, (self.category(item) for item in self.data)
            ),
        )

    def _axes(self) -> tuple[_Axis, _Axis]:
        return ("x", "y") if self.orientation == "horizontal" else ("y", "x")

    def measure(self, context: ChartContext) -> MarkMeasurement:
        along = max(self.point_radius, self.stroke.width / 2)
        across = max(self.point_radius, self.cap_length / 2 + self.stroke.width / 2)
        if self.orientation == "horizontal":
            return MarkMeasurement(
                ChartOverflow(top=across, bottom=across, left=along, right=along)
            )
        return MarkMeasurement(
            ChartOverflow(top=along, bottom=along, left=across, right=across)
        )

    def layout(self, context: ChartContext) -> MarkLayout:
        return MarkLayout(list(self._elements(context)))

    def _elements(self, context: ChartContext) -> Iterable[CanvasElement]:
        horizontal = self.orientation == "horizontal"
        magnitude, category = self._axes()

        def point(along: Length, across: Length) -> Point:
            return Point(along, across) if horizontal else Point(across, along)

        for datum in self.data:
            if not context.contains(category, self.category(datum)):
                continue
            offsets = self._interval(datum)
            estimate, lower, upper = (
                context.position(magnitude, value) for value in offsets
            )
            center = context.center(category, self.category(datum))
            prefix = (
                f"series:{self.series}/datum:{self.key(datum)}" if self.key else None
            )
            if lower != upper:
                yield Line(
                    point(lower, center),
                    point(upper, center),
                    self.stroke,
                    key=f"{prefix}/interval" if prefix is not None else None,
                )
            if self.cap_length > pt(0):
                caps = (
                    ((lower, "lower"), (upper, "upper"))
                    if lower != upper
                    else ((lower, "lower"),)
                )
                for edge, name in caps:
                    yield Line(
                        point(edge, center - self.cap_length / 2),
                        point(edge, center + self.cap_length / 2),
                        self.stroke,
                        key=f"{prefix}/{name}" if prefix is not None else None,
                    )
            if self.point_radius > pt(0) and context.contains(magnitude, offsets[0]):
                radius = self.point_radius
                dot = point(estimate, center)
                yield Ellipse(
                    Bounds(dot.x - radius, dot.y - radius, radius * 2, radius * 2),
                    fill=self.point_fill,
                    key=f"{prefix}/estimate" if prefix is not None else None,
                )

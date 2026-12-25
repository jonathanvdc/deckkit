from __future__ import annotations

from collections.abc import Callable, Hashable, Iterable
from dataclasses import dataclass
from typing import Generic, Literal, cast

from ..canvas import (
    CanvasContext,
    CanvasElement,
    CanvasText,
    Rect,
)
from ..drawables import Bounds
from ..geometry import Point
from ..theme import AccentColor, ChartDataLabelTextStyle, PrimaryColor
from ..units import Length, pt
from ._marks import (
    _BAR_LABEL_GAP,
    Datum,
    PositionValue,
    StyleValue,
    _contribution,
    _datum_key,
    _label_bounds,
)
from .content import ChartContent, ChartOverflow, DomainContribution, Value
from .context import ChartContext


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

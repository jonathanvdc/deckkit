from __future__ import annotations

from collections.abc import Callable, Hashable, Iterable
from dataclasses import dataclass
from typing import Generic

from ..canvas import (
    CanvasElement,
    CanvasText,
    Ellipse,
)
from ..drawables import Bounds
from ..geometry import Point
from ..theme import AccentColor, ChartDataLabelTextStyle
from ..units import Length, pt, require_length
from ._marks import (
    _POINT_LABEL_GAP,
    Datum,
    PositionValue,
    RadiusValue,
    StyleValue,
    _contribution,
    _datum_key,
    _label_bounds,
)
from .content import (
    ChartContent,
    ChartOverflow,
    DomainContribution,
    DomainKind,
    MarkLayout,
    MarkMeasurement,
    Value,
)
from .context import ChartContext
from .labels import LabelRequest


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
                symbol="point",
            ),
        )

    def _radius(self, datum: Datum) -> Length:
        radius = self.radius(datum) if callable(self.radius) else self.radius
        require_length(radius)
        if radius <= pt(0):
            raise ValueError("PointMark radius must be positive")
        return radius

    def measure(self, context: ChartContext) -> MarkMeasurement:
        radius = max(map(self._radius, self.data), default=pt(0))
        geometry = ChartOverflow(radius, radius, radius, radius)
        if self.label is None:
            return MarkMeasurement(geometry)
        canvas = context.canvas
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
        return MarkMeasurement(geometry, ChartOverflow(vertical, right, vertical, left))

    def layout(self, context: ChartContext) -> MarkLayout:
        result: list[CanvasElement] = []
        labels: list[LabelRequest] = []
        for datum in self.data:
            if not context.contains("x", self.x(datum)) or not context.contains(
                "y", self.y(datum)
            ):
                continue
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
            bounds = Bounds(
                center_x - radius, center_y - radius, radius * 2, radius * 2
            )
            result.append(Ellipse(bounds, fill=fill, key=key))
            label = self.label(datum) if self.label is not None else None
            if label is not None:
                labels.append(
                    LabelRequest(
                        CanvasText(
                            label,
                            Point(center_x + radius + _POINT_LABEL_GAP, center_y),
                            typography=ChartDataLabelTextStyle,
                            color=fill,
                            vertical_alignment="center",
                            key=f"label:{key}" if key else None,
                        ),
                        bounds,
                    )
                )
        return MarkLayout(result, labels)

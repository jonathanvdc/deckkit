from __future__ import annotations

from collections.abc import Callable, Hashable, Iterable
from dataclasses import dataclass
from typing import Generic

from ..canvas import Ellipse
from ..drawables import Bounds
from ..theme import AccentColor
from ..units import Length, pt, require_length
from ._marks import (
    Datum,
    PositionValue,
    RadiusValue,
    StyleValue,
    _point_label,
    _point_label_overflow,
    _series_key,
    _with_color,
)
from .content import (
    ChartOverflow,
    DomainContribution,
    DomainKind,
    MarkLayout,
    MarkMeasurement,
    PreparedChartContent,
    Value,
)
from .context import ChartContext
from .labels import DataLabel, LabelSpec, resolve_label


@dataclass(frozen=True)
class PointMark(PreparedChartContent, Generic[Datum]):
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
    label: DataLabel[Datum] | None = None
    visible: Callable[[Datum], bool] | None = None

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
        label: LabelSpec[Datum] | None = None,
        visible: Callable[[Datum], bool] | None = None,
    ) -> None:
        object.__setattr__(self, "data", tuple(data))
        if visible is not None and not callable(visible):
            raise TypeError("PointMark visible must be callable")
        object.__setattr__(self, "visible", visible)
        object.__setattr__(self, "x", x)
        object.__setattr__(self, "y", y)
        object.__setattr__(self, "color", color)
        object.__setattr__(self, "fill", fill)
        object.__setattr__(self, "radius", radius)
        object.__setattr__(self, "key", key)
        object.__setattr__(self, "x_kind", x_kind)
        object.__setattr__(self, "y_kind", y_kind)
        object.__setattr__(self, "label", resolve_label(label))
        if not callable(x) or not callable(y):
            raise TypeError("PointMark x and y values must be callable")
        object.__setattr__(self, "series", series or y.label)
        if key is not None and not callable(key):
            raise TypeError("PointMark key must be callable")
        if not callable(radius):
            require_length(radius)
            if radius <= pt(0):
                raise ValueError("PointMark radius must be positive")

    def domain_contributions(self) -> tuple[DomainContribution, ...]:
        x_values = tuple(v for datum in self.data if (v := self.x(datum)) is not None)
        y_values = tuple(v for datum in self.data if (v := self.y(datum)) is not None)
        position = (
            DomainContribution("x", self.x_kind, x_values),
            DomainContribution("y", self.y_kind, y_values),
        )
        return _with_color(position, self.data, self.color, "point")

    def _radius(self, datum: Datum) -> Length:
        radius = self.radius(datum) if callable(self.radius) else self.radius
        require_length(radius)
        if radius <= pt(0):
            raise ValueError("PointMark radius must be positive")
        return radius

    def _in_domain(self, context: ChartContext) -> Iterable[Datum]:
        for row in self.data:
            x, y = self.x(row), self.y(row)
            if (
                x is not None
                and y is not None
                and context.contains("x", x)
                and context.contains("y", y)
            ):
                yield row

    def _text(self, row: Datum) -> str | None:
        if self.label is None:
            return None
        return self.label.text(row) if self.label.text else str(self.y(row))

    def measure(self, context: ChartContext) -> MarkMeasurement:
        items = [
            (self._radius(row), self._text(row)) for row in self._in_domain(context)
        ]
        radius = max((r for r, _ in items), default=pt(0))
        return MarkMeasurement(
            ChartOverflow(radius, radius, radius, radius),
            _point_label_overflow(context, items),
        )

    def layout(self, context: ChartContext) -> MarkLayout:
        result = MarkLayout()
        for datum in self._in_domain(context):
            visible = self.visible is None or self.visible(datum)
            radius = self._radius(datum)
            category = self.color(datum) if self.color else None
            fill = (
                context.color(category)
                if self.color is not None
                else self.fill(datum)
                if callable(self.fill)
                else self.fill
            )
            center_x = context.center("x", self.x(datum))
            center_y = context.center("y", self.y(datum))
            prefix = _series_key(
                self.series or self.y.label, category, self.color is not None
            )
            key = f"{prefix}/datum:{self.key(datum)}" if self.key else None
            bounds = Bounds(
                center_x - radius, center_y - radius, radius * 2, radius * 2
            )
            result.add(Ellipse(bounds, fill=fill, key=key), visible=visible)
            text = self._text(datum)
            if self.label is not None and text is not None:
                result.labels.append(
                    _point_label(
                        bounds, text, self.label.paint(datum, fill, fill), key, visible
                    )
                )
        return result

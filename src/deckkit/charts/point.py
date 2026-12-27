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
    Observation,
    PositionValue,
    RadiusValue,
    StyleValue,
    _point_label,
    _point_label_overflow,
    check_positions,
    datum_parts,
    observe,
    with_color,
)
from .content import (
    ChartContent,
    ChartOverflow,
    DomainContribution,
    DomainKind,
    MarkLayout,
    MarkPlan,
    PreparedChartContent,
    Value,
)
from .context import ChartContext
from .keys import validate_groups, validate_series_name
from .labels import DataLabel, LabelSpec, resolve_label


@dataclass(frozen=True)
class PointMark(ChartContent, Generic[Datum]):
    """Plot observations, optionally labeling selected points in their fill color.

    The label accessor returns one line of text or None to skip a point.
    """

    series: str
    data: tuple[Datum, ...]
    x: Value[Datum, PositionValue]
    y: Value[Datum, PositionValue]
    color: Value[Datum, Hashable] | None = None
    fill: StyleValue[Datum] = AccentColor
    radius: RadiusValue[Datum] = pt(3)
    key: Callable[[Datum], str | int] | None = None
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
        check_positions(x, y, color)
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
        if series is not None:
            validate_series_name(series)
        object.__setattr__(self, "series", series or y.label)
        if key is not None and not callable(key):
            raise TypeError("PointMark key must be callable")
        if not callable(radius):
            require_length(radius)
            if radius <= pt(0):
                raise ValueError("PointMark radius must be positive")

    def prepare(self) -> PreparedChartContent:
        data = observe(
            self.data, self.x, self.y, self.color, self.visible, key=self.key
        )
        if self.key is not None and self.color is not None:
            validate_groups(item.group for item in data)
        return _Points(self, data)


@dataclass(frozen=True)
class _Symbol(Generic[Datum]):
    point: Observation[Datum, PositionValue]
    radius: Length
    text: str | None


@dataclass(frozen=True)
class _Points(PreparedChartContent, Generic[Datum]):
    mark: PointMark[Datum]
    data: tuple[Observation[Datum, PositionValue], ...]

    def domain_contributions(self) -> tuple[DomainContribution, ...]:
        position = (
            DomainContribution(
                "x", self.mark.x_kind, tuple(p.x for p in self.data if p.x is not None)
            ),
            DomainContribution(
                "y", self.mark.y_kind, tuple(p.y for p in self.data if p.y is not None)
            ),
        )
        return with_color(position, self.data, self.mark.color, "point")

    def _in_domain(
        self, context: ChartContext
    ) -> Iterable[Observation[Datum, PositionValue]]:
        for point in self.data:
            if (
                point.x is not None
                and point.y is not None
                and context.contains("x", point.x)
                and context.contains("y", point.y)
            ):
                yield point

    def _radius(self, datum: Datum) -> Length:
        spec = self.mark.radius
        radius = spec(datum) if callable(spec) else spec
        require_length(radius)
        if radius <= pt(0):
            raise ValueError("PointMark radius must be positive")
        return radius

    def _text(self, point: Observation[Datum, PositionValue]) -> str | None:
        label = self.mark.label
        if label is None:
            return None
        return label.resolve_text(point.row, lambda: str(point.y))

    def plan(self, context: ChartContext) -> MarkPlan:
        symbols = tuple(
            _Symbol(p, self._radius(p.row), self._text(p))
            for p in self._in_domain(context)
        )
        radius = max((s.radius for s in symbols), default=pt(0))
        return MarkPlan(
            lambda final: self._layout(final, symbols),
            ChartOverflow(radius, radius, radius, radius),
            _point_label_overflow(context, ((s.radius, s.text) for s in symbols)),
        )

    def _layout(
        self, context: ChartContext, symbols: tuple[_Symbol[Datum], ...]
    ) -> MarkLayout:
        result = MarkLayout()
        mark = self.mark
        for symbol in symbols:
            point, radius, text = symbol.point, symbol.radius, symbol.text
            datum, visible = point.row, point.visible
            category = point.color
            fill = (
                context.color(category)
                if mark.color is not None
                else mark.fill(datum)
                if callable(mark.fill)
                else mark.fill
            )
            center_x = context.center("x", point.x)
            center_y = context.center("y", point.y)
            key = point.datum_key(mark.series, mark.color is not None)
            bounds = Bounds(
                center_x - radius, center_y - radius, radius * 2, radius * 2
            )
            result.add(Ellipse(bounds, fill=fill, key=key), visible=visible)
            if mark.label is not None and text is not None:
                result.labels.append(
                    _point_label(
                        bounds, text, mark.label.paint(datum, fill, fill), key, visible
                    )
                )
        if mark.key is not None:
            result.declare(
                name
                for p in self.data
                for name in datum_parts(
                    p.datum_key(mark.series, mark.color is not None),
                    label=mark.label is not None,
                    leader=True,
                )
            )
        return result

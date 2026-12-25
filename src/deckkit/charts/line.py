from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass
from itertools import groupby
from typing import Generic

from ..canvas import (
    CanvasElement,
    Ellipse,
    LineTo,
    MoveTo,
    Path,
    Stroke,
)
from ..drawables import Bounds
from ..geometry import Point
from ..units import Length, pt, require_length
from ._marks import (
    _DEFAULT_LINE_STROKE,
    Datum,
    PositionValue,
    _contribution,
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

    def measure(self, context: ChartContext) -> MarkMeasurement:
        inset = max(self.stroke.width / 2, self.point_radius)
        return MarkMeasurement(ChartOverflow(inset, inset, inset, inset))

    def layout(self, context: ChartContext) -> MarkLayout:
        return MarkLayout(list(self._elements(context)))

    def _elements(self, context: ChartContext) -> Iterable[CanvasElement]:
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
                if not context.contains(
                    "x", self.x(first_datum)
                ) or not context.contains("y", self.y(first_datum)):
                    continue
                point = points[0]
                radius = self.point_radius
                yield Ellipse(
                    Bounds(point.x - radius, point.y - radius, radius * 2, radius * 2),
                    fill=self.stroke.style,
                    fill_opacity=self.stroke.opacity,
                    key=cluster_key,
                )

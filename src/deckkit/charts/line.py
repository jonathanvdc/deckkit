from __future__ import annotations

from collections.abc import Callable, Hashable, Iterable, Sequence
from dataclasses import dataclass, field, replace
from itertools import groupby
from typing import Generic

from ..canvas import CanvasElement, Ellipse, LineTo, MoveTo, Path, Stroke
from ..drawables import Bounds
from ..geometry import Point
from ..units import Length, pt, require_length
from ._marks import (
    _DEFAULT_LINE_STROKE,
    Datum,
    PositionValue,
    SeriesGroups,
    StrokeValue,
    _contribution,
    _series_key,
    _with_color,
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
from .scales import BandScale


@dataclass(frozen=True)
class LineMark(ChartContent, Generic[Datum]):
    """Connect observations in input order within each group (defaults to color).

    Missing or hidden observations break only their own line. All rows still
    contribute to the scales. A stroke callback receives the first row of
    each series, and the color scale overrides the resulting stroke color.
    """

    data: tuple[Datum, ...]
    group: Value[Datum, Hashable] | None
    group_domain: tuple[Hashable, ...] | None
    _groups: SeriesGroups[Datum] = field(init=False, repr=False, compare=False)
    x: Value[Datum, PositionValue]
    y: Value[Datum, float | None]
    color: Value[Datum, Hashable] | None
    visible: Callable[[Datum], bool] | None
    stroke: StrokeValue[Datum]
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
        color: Value[Datum, Hashable] | None = None,
        group: Value[Datum, Hashable] | None = None,
        group_domain: Sequence[Hashable] | None = None,
        visible: Callable[[Datum], bool] | None = None,
        stroke: StrokeValue[Datum] = _DEFAULT_LINE_STROKE,
        point_radius: Length = pt(2),
        key: Callable[[Datum], str | int] | None = None,
        series: str | None = None,
        x_kind: DomainKind | None = None,
    ) -> None:
        if not callable(x) or not callable(y):
            raise TypeError("LineMark x and y values must be callable")
        if color is not None and not isinstance(color, Value):
            raise TypeError("LineMark color must be a Value")
        if visible is not None and not callable(visible):
            raise TypeError("LineMark visible must be callable")
        if not isinstance(stroke, Stroke) and not callable(stroke):
            raise TypeError("LineMark.stroke must be a Stroke or callable")
        require_length(point_radius)
        if point_radius < pt(0):
            raise ValueError("LineMark point radius must be nonnegative")
        if key is not None and not callable(key):
            raise TypeError("LineMark key must be callable")
        rows = tuple(data)
        object.__setattr__(self, "data", rows)
        object.__setattr__(self, "group", group)
        object.__setattr__(
            self,
            "group_domain",
            tuple(group_domain) if group_domain is not None else None,
        )
        object.__setattr__(
            self,
            "_groups",
            SeriesGroups.resolve(rows, group or color, self.group_domain),
        )
        object.__setattr__(self, "x", x)
        object.__setattr__(self, "y", y)
        object.__setattr__(self, "color", color)
        object.__setattr__(self, "visible", visible)
        object.__setattr__(self, "stroke", stroke)
        object.__setattr__(self, "point_radius", point_radius)
        object.__setattr__(self, "key", key)
        object.__setattr__(self, "series", series)
        object.__setattr__(self, "x_kind", x_kind)

    def domain_contributions(self) -> tuple[DomainContribution, ...]:
        position = (
            _contribution(
                "x",
                tuple(x for datum in self.data if (x := self.x(datum)) is not None),
                self.x_kind,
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
        return _with_color(position, self.data, self.color, "line")

    def _stroke(self, first: Datum) -> Stroke:
        stroke = self.stroke(first) if callable(self.stroke) else self.stroke
        if not isinstance(stroke, Stroke):
            raise TypeError("LineMark stroke callback must return a Stroke")
        return stroke

    def _present(
        self, context: ChartContext, datum: Datum, *, include_hidden: bool = False
    ) -> bool:
        x = self.x(datum)
        return (
            x is not None
            and (not isinstance(context.x_scale, BandScale) or context.contains("x", x))
            and (include_hidden or self.visible is None or self.visible(datum))
        )

    def measure(self, context: ChartContext) -> MarkMeasurement:
        width = max(
            (self._stroke(rows[0]).width for _, rows in self._groups.groups),
            default=pt(0),
        )
        inset = max(width / 2, self.point_radius)
        return MarkMeasurement(ChartOverflow(inset, inset, inset, inset))

    def layout(self, context: ChartContext) -> MarkLayout:
        result = MarkLayout()
        for category, rows in self._groups.groups:
            stroke = self._stroke(rows[0])
            prefix = _series_key(
                self.series or self.y.label, category, self._groups.grouped
            )
            if self.color is not None:
                color = self.color(rows[0])
                if any(self.color(row) != color for row in rows):
                    raise ValueError(
                        "Each line group must have a single color category"
                    )
                stroke = replace(stroke, style=context.color(color))
            hidden = self.visible is not None and not any(
                self.visible(row) for row in rows
            )
            for element in self._series_elements(
                context, rows, stroke, prefix, include_hidden=hidden
            ):
                result.add(element, visible=not hidden)
        return result

    def _series_elements(
        self,
        context: ChartContext,
        rows: Sequence[Datum],
        stroke: Stroke,
        prefix: str,
        *,
        include_hidden: bool,
    ) -> Iterable[CanvasElement]:
        observations = (
            (
                i,
                datum,
                self.y(datum)
                if self._present(context, datum, include_hidden=include_hidden)
                else None,
            )
            for i, datum in enumerate(rows)
        )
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
                cluster_key = f"{prefix}/run:{anchor}"
            if len(points) > 1:
                yield Path(
                    (MoveTo(points[0]), *(LineTo(point) for point in points[1:])),
                    stroke=stroke,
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
                    fill=stroke.style,
                    fill_opacity=stroke.opacity,
                    key=cluster_key,
                )

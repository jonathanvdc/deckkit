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
    _point_label,
    _point_label_overflow,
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
from .labels import DataLabel, LabelSpec, resolve_label
from .scales import BandScale


@dataclass(frozen=True)
class _LineLabel:
    index: int
    ordinate: float
    text: str
    visible: bool


@dataclass(frozen=True)
class LineMark(ChartContent, Generic[Datum]):
    """Connect observations in input order within each group (defaults to color).

    Missing or hidden observations break only their own line. All rows still
    contribute to the scales. A stroke callback receives the first row of
    each series, and the color scale overrides the resulting stroke color.

    Set label=True to name each series at its last visible observation, or
    pass a function of that row returning custom text or None to omit it.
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
    label: DataLabel[Datum] | None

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
        label: LabelSpec[Datum] | None = None,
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
        object.__setattr__(self, "label", resolve_label(label))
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

    def _endpoint(
        self, context: ChartContext, rows: Sequence[Datum], *, include_hidden: bool
    ) -> tuple[int, float] | None:
        def ordinate(index: int) -> float | None:
            row = rows[index]
            if not self._present(context, row, include_hidden=include_hidden):
                return None
            return self.y(row)

        for index in reversed(range(len(rows))):
            y = ordinate(index)
            if (
                y is None
                or not context.contains("y", y)
                or not context.contains("x", self.x(rows[index]))
            ):
                continue
            # A zero radius suppresses isolated observations. In that case
            # the endpoint must belong to a connected run.
            if self.point_radius == pt(0) and (
                (index == 0 or ordinate(index - 1) is None)
                and (index + 1 == len(rows) or ordinate(index + 1) is None)
            ):
                continue
            return index, y
        return None

    def _end_label(
        self, context: ChartContext, category: Hashable | None, rows: Sequence[Datum]
    ) -> _LineLabel | None:
        if self.label is None:
            return None
        endpoint = self._endpoint(context, rows, include_hidden=False)
        visible = endpoint is not None
        if not visible and self.visible is not None:
            # Reserve the final position while a series is waiting to appear.
            endpoint = self._endpoint(context, rows, include_hidden=True)
        if endpoint is None:
            return None

        index, y = endpoint
        if self.label.text is not None:
            text = self.label.text(rows[index])
            if text is None:
                return None
        elif self._groups.grouped:
            text = str(category)
        else:
            text = self.series or self.y.label
        return _LineLabel(index, y, text, visible)

    def measure(self, context: ChartContext) -> MarkMeasurement:
        width = max(
            (self._stroke(rows[0]).width for _, rows in self._groups.groups),
            default=pt(0),
        )
        inset = max(width / 2, self.point_radius)
        ends = (
            self._end_label(context, category, rows)
            for category, rows in self._groups.groups
        )
        labels = ((self.point_radius, end.text) for end in ends if end is not None)
        return MarkMeasurement(
            ChartOverflow(inset, inset, inset, inset),
            _point_label_overflow(context, labels),
        )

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
            end = self._end_label(context, category, rows)
            hidden = self.visible is not None and not any(
                self.visible(row) for row in rows
            )
            for element in self._series_elements(
                context, rows, stroke, prefix, end, include_hidden=hidden
            ):
                result.add(element, visible=not hidden)
            if end is None:
                continue
            x = context.center("x", self.x(rows[end.index]))
            y = context.position("y", end.ordinate)
            key = (
                f"{prefix}/end"
                if self.key is not None or self.series is not None
                else None
            )
            r = self.point_radius
            bounds = Bounds(x - r, y - r, r * 2, r * 2)
            if r > pt(0):
                result.add(
                    Ellipse(
                        bounds, fill=stroke.style, fill_opacity=stroke.opacity, key=key
                    ),
                    visible=end.visible,
                )
            assert self.label is not None
            paint = self.label.paint(rows[end.index], stroke.style, stroke.style)
            result.labels.append(
                _point_label(bounds, end.text, paint, key, end.visible)
            )
        return result

    def _series_elements(
        self,
        context: ChartContext,
        rows: Sequence[Datum],
        stroke: Stroke,
        prefix: str,
        end: _LineLabel | None,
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
            elif self.point_radius > pt(0) and (end is None or index != end.index):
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

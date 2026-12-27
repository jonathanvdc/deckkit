from __future__ import annotations

from collections.abc import Callable, Hashable, Iterable, Sequence
from dataclasses import dataclass, replace
from itertools import groupby
from typing import Generic, Union

from ..canvas import Ellipse, LineTo, MoveTo, Path, Stroke
from ..drawables import Bounds
from ..drawables.chart import LinePlot, LineSeries
from ..geometry import Point
from ..units import Length, pt, require_length
from ._marks import (
    _DEFAULT_LINE_STROKE,
    Datum,
    Observation,
    PositionValue,
    StrokeValue,
    _point_label,
    _point_label_overflow,
    check_positions,
    datum_parts,
    group_domain,
    observe,
    series_keys,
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
        check_positions(x, y, color, group, group_domain)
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
        object.__setattr__(self, "x", x)
        object.__setattr__(self, "y", y)
        object.__setattr__(self, "color", color)
        object.__setattr__(self, "visible", visible)
        object.__setattr__(self, "stroke", stroke)
        object.__setattr__(self, "point_radius", point_radius)
        object.__setattr__(self, "key", key)
        if series is not None:
            validate_series_name(series)
        object.__setattr__(self, "series", series)
        object.__setattr__(self, "x_kind", x_kind)

    def prepare(self) -> PreparedChartContent:
        data = observe(
            self.data,
            self.x,
            self.y,
            self.color,
            self.visible,
            self.group,
            key=self.key,
        )
        if (self.key is not None or self.series is not None) and (
            self.group is not None or self.color is not None
        ):
            validate_groups((item.group for item in data), self.group_domain or ())
        buckets: dict[Hashable, list[_Sample[Datum]]] = {}
        for point in data:
            buckets.setdefault(point.group, []).append(point)
        series = []
        for category in group_domain(data, self.group_domain):
            if category not in buckets:
                continue
            points = tuple(buckets[category])
            first = points[0]
            if any(point.color != first.color for point in points):
                raise ValueError("Each line group must have a single color category")
            stroke = self.stroke(first.row) if callable(self.stroke) else self.stroke
            if not isinstance(stroke, Stroke):
                raise TypeError("LineMark stroke callback must return a Stroke")
            series.append(_Series(category, points, stroke))
        return _Lines(self, data, tuple(series))


_Sample = Observation[Datum, Union[float, None]]


@dataclass(frozen=True)
class _Series(Generic[Datum]):
    category: Hashable
    points: tuple[_Sample[Datum], ...]
    stroke: Stroke


@dataclass(frozen=True)
class _Lines(PreparedChartContent, Generic[Datum]):
    mark: LineMark[Datum]
    data: tuple[_Sample[Datum], ...]
    series: tuple[_Series[Datum], ...]

    @property
    def grouped(self) -> bool:
        return self.mark.group is not None or self.mark.color is not None

    def domain_contributions(self) -> tuple[DomainContribution, ...]:
        position = (
            DomainContribution(
                "x", self.mark.x_kind, tuple(p.x for p in self.data if p.x is not None)
            ),
            DomainContribution.quantitative(
                "y", (p.y for p in self.data if p.y is not None)
            ),
        )
        return with_color(position, self.data, self.mark.color, "line")

    def _series_name(self, category: Hashable | None) -> str:
        return str(category) if self.grouped else self.mark.series or self.mark.y.label

    def _stroke(self, context: ChartContext, line: _Series[Datum]) -> Stroke:
        if self.mark.color is not None:
            return replace(line.stroke, style=context.color(line.points[0].color))
        return line.stroke

    def _plot_data(self, context: ChartContext) -> LinePlot | str:
        if isinstance(context.x_scale, BandScale) or isinstance(
            context.y_scale, BandScale
        ):
            return "requires numeric line axes"
        if self.mark.label is not None:
            return "uses direct line labels"
        lines = []
        for line in self.series:
            stroke = self._stroke(context, line)
            points = []
            for item in line.points:
                if (
                    not item.visible
                    or item.y is None
                    or not isinstance(item.x, (int, float))
                ):
                    return "requires visible, complete numeric line data"
                if not context.contains("x", item.x) or not context.contains(
                    "y", item.y
                ):
                    return "uses clipped line data"
                points.append((float(item.x), float(item.y)))
            if len(points) < 2:
                return "requires at least two points per line"
            name = self._series_name(line.category)
            lines.append(
                LineSeries(
                    name,
                    tuple(points),
                    context.canvas.color(stroke.style).hex,
                    stroke.width,
                    stroke.dash,
                    stroke.opacity,
                    stroke.line_cap,
                    stroke.line_join,
                )
            )
        return LinePlot(tuple(lines)) if lines else "requires at least one line"

    def _present(
        self,
        context: ChartContext,
        datum: _Sample[Datum],
        *,
        include_hidden: bool = False,
    ) -> bool:
        x = datum.x
        return (
            x is not None
            and (not isinstance(context.x_scale, BandScale) or context.contains("x", x))
            and (include_hidden or datum.visible)
        )

    def _endpoint(
        self,
        context: ChartContext,
        rows: Sequence[_Sample[Datum]],
        *,
        include_hidden: bool,
    ) -> tuple[int, float] | None:
        def ordinate(index: int) -> float | None:
            row = rows[index]
            if not self._present(context, row, include_hidden=include_hidden):
                return None
            return row.y

        for index in reversed(range(len(rows))):
            y = ordinate(index)
            if (
                y is None
                or not context.contains("y", y)
                or not context.contains("x", rows[index].x)
            ):
                continue
            # A zero radius suppresses isolated observations. In that case
            # the endpoint must belong to a connected run.
            if self.mark.point_radius == pt(0) and (
                (index == 0 or ordinate(index - 1) is None)
                and (index + 1 == len(rows) or ordinate(index + 1) is None)
            ):
                continue
            return index, y
        return None

    def _end_label(
        self,
        context: ChartContext,
        category: Hashable | None,
        rows: Sequence[_Sample[Datum]],
    ) -> _LineLabel | None:
        if self.mark.label is None:
            return None
        endpoint = self._endpoint(context, rows, include_hidden=False)
        visible = endpoint is not None
        if not visible and self.mark.visible is not None:
            # Reserve the final position while a series is waiting to appear.
            endpoint = self._endpoint(context, rows, include_hidden=True)
        if endpoint is None:
            return None

        index, y = endpoint
        text = self.mark.label.resolve_text(
            rows[index].row, lambda: self._series_name(category)
        )
        if text is None:
            return None
        return _LineLabel(index, y, text, visible)

    def plan(self, context: ChartContext) -> MarkPlan:
        width = max(
            (line.stroke.width for line in self.series),
            default=pt(0),
        )
        inset = max(width / 2, self.mark.point_radius)
        ends = tuple(
            self._end_label(context, line.category, line.points) for line in self.series
        )
        labels = ((self.mark.point_radius, end.text) for end in ends if end is not None)
        return MarkPlan(
            lambda final: self._layout(final, ends),
            ChartOverflow(inset, inset, inset, inset),
            _point_label_overflow(context, labels),
            plot_data=self._plot_data,
        )

    def _layout(
        self, context: ChartContext, ends: tuple[_LineLabel | None, ...]
    ) -> MarkLayout:
        result = MarkLayout()
        declared: list[str] = []
        for line, end in zip(self.series, ends):
            category, rows, stroke = (
                line.category,
                line.points,
                self._stroke(context, line),
            )
            keys = (
                series_keys(
                    self.mark.series or self.mark.y.label, category, self.grouped
                )
                if self.mark.key is not None or self.mark.series is not None
                else None
            )
            names = (
                tuple(
                    keys.run(row.key if row.key is not None else i)
                    for i, row in enumerate(rows)
                )
                if keys
                else ()
            )
            self._add_runs(result, context, rows, stroke, names, end)
            declared.extend(names)
            key = keys.end() if keys and self.mark.label is not None else None
            declared.extend(datum_parts(key, label=True, leader=True))
            if end is None:
                continue
            x = context.center("x", rows[end.index].x)
            y = context.position("y", end.ordinate)
            r = self.mark.point_radius
            bounds = Bounds(x - r, y - r, r * 2, r * 2)
            if r > pt(0):
                result.add(
                    Ellipse(
                        bounds, fill=stroke.style, fill_opacity=stroke.opacity, key=key
                    ),
                    visible=end.visible,
                )
            assert self.mark.label is not None
            paint = self.mark.label.paint(
                rows[end.index].row, stroke.style, stroke.style
            )
            result.labels.append(
                _point_label(bounds, end.text, paint, key, end.visible)
            )
        if declared:
            result.declare(declared)
        return result

    def _add_runs(
        self,
        result: MarkLayout,
        context: ChartContext,
        rows: Sequence[_Sample[Datum]],
        stroke: Stroke,
        names: Sequence[str],
        end: _LineLabel | None,
    ) -> None:
        def status(entry: tuple[int, _Sample[Datum]]) -> bool | None:
            _, datum = entry
            if datum.y is None or not self._present(
                context, datum, include_hidden=True
            ):
                return None
            return datum.visible

        for visible, entries in groupby(enumerate(rows), status):
            if visible is None:
                continue
            run = tuple(entries)
            index, first = run[0]
            points = tuple(
                Point(context.center("x", datum.x), context.position("y", datum.y))
                for _, datum in run
                if datum.y is not None
            )
            key = names[index] if names else None
            if len(points) > 1:
                result.add(
                    Path(
                        (MoveTo(points[0]), *(LineTo(p) for p in points[1:])),
                        stroke=stroke,
                        key=key,
                    ),
                    visible=visible,
                )
                continue
            radius = self.mark.point_radius
            if (
                radius == pt(0)
                or (end is not None and index == end.index)
                or not context.contains("x", first.x)
                or not context.contains("y", first.y)
            ):
                continue
            point = points[0]
            result.add(
                Ellipse(
                    Bounds(point.x - radius, point.y - radius, radius * 2, radius * 2),
                    fill=stroke.style,
                    fill_opacity=stroke.opacity,
                    key=key,
                ),
                visible=visible,
            )

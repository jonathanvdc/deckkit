from __future__ import annotations

from collections.abc import Callable, Hashable, Iterable, Sequence
from dataclasses import dataclass, replace
from itertools import groupby
from typing import Generic, Union

from ..canvas import CanvasItem, Ellipse, LineTo, MoveTo, Path, Stroke
from ..drawables import Bounds
from ..drawables.chart import LinePlot, LineSeries
from ..geometry import PathGeometry, Point
from ..layout import LocalAnchor
from ..units import Length, pt, require_length
from ._line_geometry import (
    LineSegment,
    Projection,
    Run,
    Site,
    Span,
    Vertex,
    last_endpoint,
    sites,
)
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
from .keys import SeriesKeys, validate_groups, validate_series_name
from .labels import DataLabel, LabelSpec, resolve_label
from .scales import BandScale

__all__ = ["LineMark", "LineSegment"]

_CONTINUOUS = LineSegment()


class _RunPath(Path):
    """A chart run only exports a key when it has a continuous arc."""

    def clip_anchor(
        self, shape: Bounds | PathGeometry, clip: Bounds
    ) -> PathGeometry | None:
        clipped = super().clip_anchor(shape, clip)
        return clipped if isinstance(clipped, PathGeometry) else None


def _draw_run(
    run: Run,
    result: MarkLayout,
    projection: Projection,
    key: str | None,
    radius: Length,
    end: _LineLabel | None,
) -> None:
    first = run.vertices[0]
    if len(run.vertices) > 1:
        if not any(
            projection.connects(a, b) for a, b in zip(run.vertices, run.vertices[1:])
        ):
            return
        points = tuple(projection.point(v) for v in run.vertices)
        result.add(
            _RunPath(
                (MoveTo(points[0]), *(LineTo(p) for p in points[1:])),
                stroke=run.stroke,
                key=key,
            ),
            visible=run.visible,
        )
    elif (
        radius.points
        and projection.contains(first)
        and (end is None or first != end.endpoint.vertex)
    ):
        result.add(
            _marker(projection.point(first), radius, run.stroke, key),
            visible=run.visible,
        )


def _marker(point: Point, radius: Length, stroke: Stroke, key: str | None) -> Ellipse:
    return Ellipse(
        Bounds(point.x - radius, point.y - radius, radius * 2, radius * 2),
        fill=stroke.style,
        fill_opacity=stroke.opacity,
        key=key,
    )


@dataclass(frozen=True)
class _LineLabel:
    endpoint: Site
    text: str | None
    visible: bool


@dataclass(frozen=True)
class _LinePlan:
    runs: tuple[Run, ...]
    locations: tuple[Site, ...]
    eventual: tuple[Site, ...]
    end: _LineLabel | None
    width: Length

    def export_vertices(
        self,
        result: MarkLayout,
        projection: Projection,
        keys: SeriesKeys,
        ids: Sequence[str | int],
        marker: Ellipse | None,
        radius: Length,
    ) -> None:
        # A vertex shared by a visible path and a hidden one is visible.
        # Isolated dots already export their own vertex keys as painted marks.
        anchors: dict[int, LocalAnchor] = {}
        for site in self.locations:
            if not projection.contains(site.vertex):
                continue
            if (
                marker is not None
                and self.end is not None
                and self.end.endpoint.vertex == site.vertex
            ):
                shape = CanvasItem(
                    marker, projection.context.plot_bounds
                ).anchor_geometry(projection.context.canvas)
            elif site.incident_stroke(projection, marker=False) is not None:
                point = projection.point(site.vertex)
                shape = Bounds(point.x, point.y, pt(0), pt(0))
            else:
                continue
            for index in range(site.first, site.vertex.index + 1):
                if index not in anchors or site.visible:
                    anchors[index] = LocalAnchor(
                        shape, visible=site.visible, obstacle=False
                    )
        # A markerless singleton may be waiting for a neighbour to appear.
        # Retain that future location without inventing a painted point.
        dots = {
            run.vertices[0].index
            for run in self.runs
            if len(run.vertices) == 1 and radius.points
        }
        for site in self.eventual:
            if (
                not projection.contains(site.vertex)
                or site.incident_stroke(projection, marker=False) is None
            ):
                continue
            for index in range(site.first, site.vertex.index + 1):
                if index not in anchors and index not in dots:
                    point = projection.point(site.vertex)
                    anchors[index] = LocalAnchor(
                        Bounds(point.x, point.y, pt(0), pt(0)),
                        visible=False,
                        obstacle=False,
                    )
        for index, anchor in anchors.items():
            result.anchor(keys.vertex(ids[index]), anchor)


@dataclass(frozen=True)
class LineMark(ChartContent, Generic[Datum]):
    """Connect observations in input order within each group (defaults to color).

    Missing or hidden observations break only their own line. All rows still
    contribute to the scales. A stroke callback receives the first row of
    each series, and the color scale overrides the resulting stroke color.

    An optional segment(a,b) chooses how to connect successive rows
    within a group, including rows awaiting a reveal. Return None to leave
    a gap, or LineSegment to draw it.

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
    segment: Callable[[Datum, Datum], LineSegment | None] | None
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
        segment: Callable[[Datum, Datum], LineSegment | None] | None = None,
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
        if segment is not None and not callable(segment):
            raise TypeError("LineMark.segment must be callable")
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
        object.__setattr__(self, "segment", segment)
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
        if self.mark.segment is not None:
            return "uses a line segment callback"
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

    def _spans(self, context: ChartContext, line: _Series[Datum]) -> Iterable[Span]:
        base = self._stroke(context, line)

        def available(entry: tuple[int, _Sample[Datum]]) -> bool:
            _, row = entry
            return (
                row.y is not None
                and row.x is not None
                and (
                    not isinstance(context.x_scale, BandScale)
                    or context.contains("x", row.x)
                )
            )

        def connection(a: Vertex, b: Vertex) -> LineSegment | None:
            if self.mark.segment is None:
                return _CONTINUOUS
            spec = self.mark.segment(line.points[a.index].row, line.points[b.index].row)
            if spec is None:
                return None
            if not isinstance(spec, LineSegment):
                raise TypeError("LineMark.segment must return LineSegment or None")
            if spec.stroke is not None and self.mark.color is not None:
                return replace(spec, stroke=replace(spec.stroke, style=base.style))
            return spec

        for present, entries in groupby(enumerate(line.points), available):
            if not present:
                continue
            vertices = tuple(
                Vertex(i, row.x, row.y, row.visible)
                for i, row in entries
                if row.x is not None and row.y is not None
            )
            yield Span(
                vertices,
                base,
                tuple(connection(a, b) for a, b in zip(vertices, vertices[1:])),
            )

    def _end_label(
        self,
        projection: Projection,
        line: _Series[Datum],
        locations: tuple[Site, ...],
        eventual: tuple[Site, ...],
    ) -> _LineLabel | None:
        spec = self.mark.label
        if spec is None:
            return None
        # A partially revealed series may have no connected path yet. In
        # that case measure the eventual label against the same observations.
        for visible, candidates in ((True, locations), (False, eventual)):
            end = last_endpoint(
                projection, candidates, marker=bool(self.mark.point_radius.points)
            )
            if end is not None:
                text = spec.resolve_text(
                    line.points[end.vertex.index].row,
                    lambda: self._series_name(line.category),
                )
                return _LineLabel(end, text, visible)
        return None

    def _plan(self, context: ChartContext, line: _Series[Datum]) -> _LinePlan:
        projection = Projection(context)
        spans = tuple(self._spans(context, line))
        runs = tuple(run for span in spans for run in span.runs())
        locations = (
            tuple(sites(runs))
            if self.mark.label is not None
            or self.mark.series is not None
            or self.mark.key is not None
            else ()
        )
        eventual: tuple[Site, ...] = ()
        if locations and any(not run.visible for run in runs):
            complete = tuple(
                run for span in spans for run in span.runs(reveal_all=True)
            )
            eventual = tuple(sites(complete))
        return _LinePlan(
            runs,
            locations,
            eventual,
            self._end_label(projection, line, locations, eventual),
            max((span.max_stroke_width(projection) for span in spans), default=pt(0)),
        )

    def plan(self, context: ChartContext) -> MarkPlan:
        plans = tuple(self._plan(context, line) for line in self.series)
        width = max(
            (plan.width for plan in plans),
            default=pt(0),
        )
        inset = max(width / 2, self.mark.point_radius)
        labels = (
            (self.mark.point_radius, plan.end.text)
            for plan in plans
            if plan.end is not None
        )
        return MarkPlan(
            lambda final: self._layout(final, plans),
            ChartOverflow(inset, inset, inset, inset),
            _point_label_overflow(context, labels),
            plot_data=self._plot_data,
        )

    def _layout(
        self, context: ChartContext, plans: tuple[_LinePlan, ...]
    ) -> MarkLayout:
        result = MarkLayout()
        declared: list[str] = []
        for line, plan in zip(self.series, plans):
            projection = Projection(context)
            category, rows, end = line.category, line.points, plan.end
            if (
                end is not None
                and not self.mark.point_radius.points
                and end.endpoint.incident_stroke(projection, marker=False) is None
            ):
                # The fitted label margin can collapse the last subpixel
                # connection. Keep the measured budget and reselect a row.
                end = self._end_label(projection, line, plan.locations, plan.eventual)
            if end is not None and end.text is None:
                end = None
            keys = (
                series_keys(
                    self.mark.series or self.mark.y.label, category, self.grouped
                )
                if self.mark.key is not None or self.mark.series is not None
                else None
            )
            ids = tuple(
                row.key if row.key is not None else i for i, row in enumerate(rows)
            )
            if keys:
                declared.extend(keys.run(k) for k in ids)
                declared.extend(keys.vertex(k) for k in ids)
            for run in plan.runs:
                name = None
                if keys:
                    first = ids[run.vertices[0].index]
                    name = (
                        keys.run(first) if len(run.vertices) > 1 else keys.vertex(first)
                    )
                _draw_run(run, result, projection, name, self.mark.point_radius, end)
            key = keys.end() if keys and self.mark.label is not None else None
            declared.extend(datum_parts(key, label=True, leader=True))
            marker = self._draw_end(projection, result, rows, end, key)
            if keys:
                plan.export_vertices(
                    result, projection, keys, ids, marker, self.mark.point_radius
                )
        if declared:
            result.declare(declared)
        return result

    def _draw_end(
        self,
        projection: Projection,
        result: MarkLayout,
        rows: tuple[_Sample[Datum], ...],
        end: _LineLabel | None,
        key: str | None,
    ) -> Ellipse | None:
        if end is None or end.text is None:
            return None
        endpoint = end.endpoint
        point = projection.point(endpoint.vertex)
        radius = self.mark.point_radius
        stroke = endpoint.incident_stroke(projection, marker=bool(radius.points))
        if stroke is None:
            return None
        owner: Bounds | Ellipse
        if radius.points:
            owner = _marker(point, radius, stroke, key)
            result.add(owner, visible=end.visible)
        else:
            owner = Bounds(point.x, point.y, pt(0), pt(0))
        assert self.mark.label is not None
        paint = self.mark.label.paint(
            rows[endpoint.vertex.index].row, stroke.style, stroke.style
        )
        result.labels.append(_point_label(owner, end.text, paint, key, end.visible))
        return owner if isinstance(owner, Ellipse) else None

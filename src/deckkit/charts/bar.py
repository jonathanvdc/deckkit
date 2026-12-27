from __future__ import annotations

from collections.abc import Callable, Hashable, Iterable, Sequence
from dataclasses import dataclass, replace
from typing import Generic, Literal

from ..canvas import CanvasText, Rect
from ..drawables import Bounds
from ..drawables.chart import BarLabels, BarPlot, BarSeries, BarValue
from ..geometry import Point
from ..layout import LocalAnchor
from ..theme import AccentColor, ChartDataLabelTextStyle, ColorStyle, PrimaryColor
from ..units import Length, pt
from ._marks import (
    _BAR_LABEL_GAP,
    Datum,
    Observation,
    PositionValue,
    StyleValue,
    _label_bounds,
    check_positions,
    datum_parts,
    group_domain,
    observe,
    with_color,
)
from .content import (
    ChartContent,
    ChartOverflow,
    DomainContribution,
    MarkLayout,
    MarkPlan,
    PreparedChartContent,
    Value,
)
from .context import ChartContext
from .keys import label_key, missing_key, validate_groups, validate_series_name
from .labels import DataLabel, LabelRequest, LabelSpec, resolve_label
from .scales import BandScale, BandScaleSpec, LinearScale

_GROUP_BANDS = BandScaleSpec[Hashable]()


@dataclass(frozen=True)
class BarMark(ChartContent, Generic[Datum]):
    """Draw bars, optionally grouping each category by group or color.

    A visibility predicate filters drawing only. Hidden rows still contribute
    to domains, legend entries and label measurements across builds.
    A missing magnitude (None) leaves its slot empty or shows missing_label.
    Bars stop at the scale limits. Set clipped_label=True to print the
    original magnitude at a clipped end, or supply a formatter for the row.
    """

    data: tuple[Datum, ...]
    group: Value[Datum, Hashable] | None
    group_domain: tuple[Hashable, ...] | None
    x: Value[Datum, PositionValue | None]
    y: Value[Datum, PositionValue | None]
    color: Value[Datum, Hashable] | None
    position: Literal["overlay", "grouped"]
    visible: Callable[[Datum], bool] | None
    orientation: Literal["vertical", "horizontal"]
    baseline: float
    fill: StyleValue[Datum]
    key: Callable[[Datum], str | int] | None
    series: str
    label: DataLabel[Datum] | None
    missing_label: str | None
    clipped_label: DataLabel[Datum] | bool | None

    def __init__(
        self,
        data: Iterable[Datum],
        *,
        x: Value[Datum, PositionValue | None],
        y: Value[Datum, PositionValue | None],
        color: Value[Datum, Hashable] | None = None,
        group: Value[Datum, Hashable] | None = None,
        group_domain: Sequence[Hashable] | None = None,
        position: Literal["overlay", "grouped"] = "overlay",
        visible: Callable[[Datum], bool] | None = None,
        orientation: Literal["vertical", "horizontal"] = "vertical",
        baseline: float = 0,
        fill: StyleValue[Datum] = AccentColor,
        key: Callable[[Datum], str | int] | None = None,
        series: str | None = None,
        label: LabelSpec[Datum] | None = None,
        missing_label: str | None = None,
        clipped_label: LabelSpec[Datum] | None = None,
    ) -> None:
        check_positions(x, y, color, group, group_domain)
        if orientation not in ("vertical", "horizontal"):
            raise ValueError("BarMark orientation must be vertical or horizontal")
        if position not in ("overlay", "grouped"):
            raise ValueError("BarMark position must be overlay or grouped")
        if position == "grouped" and color is None and group is None:
            raise ValueError("Grouped bars require a group or color channel")
        if visible is not None and not callable(visible):
            raise TypeError("BarMark visible must be callable")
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
        object.__setattr__(self, "position", position)
        object.__setattr__(self, "visible", visible)
        object.__setattr__(self, "orientation", orientation)
        object.__setattr__(self, "baseline", float(baseline))
        object.__setattr__(self, "fill", fill)
        object.__setattr__(self, "key", key)
        object.__setattr__(self, "label", resolve_label(label, bar=True))
        object.__setattr__(self, "missing_label", missing_label)
        object.__setattr__(
            self,
            "clipped_label",
            clipped_label
            if isinstance(clipped_label, bool)
            else resolve_label(clipped_label, bar=True),
        )
        if series is not None:
            validate_series_name(series)
        object.__setattr__(
            self,
            "series",
            series or (y.label if orientation == "vertical" else x.label),
        )
        if key is not None and not callable(key):
            raise TypeError("BarMark key must be callable")
        if missing_label is not None and not isinstance(missing_label, str):
            raise TypeError("BarMark missing_label must be a string")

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
        if self.key is not None and (self.group is not None or self.color is not None):
            validate_groups((item.group for item in data), self.group_domain or ())
        return _Bars(self, data, group_domain(data, self.group_domain))


@dataclass(frozen=True)
class _Bar(Generic[Datum]):
    item: Observation[Datum, PositionValue | None]
    category: PositionValue
    amount: float | None
    label: tuple[DataLabel[Datum], str] | None
    fill: ColorStyle | None = None


@dataclass(frozen=True)
class _Bars(PreparedChartContent, Generic[Datum]):
    mark: BarMark[Datum]
    data: tuple[Observation[Datum, PositionValue | None], ...]
    groups: tuple[Hashable, ...]

    def domain_contributions(self) -> tuple[DomainContribution, ...]:
        x_values = tuple(item.x for item in self.data)
        y_values = tuple(item.y for item in self.data)
        if self.mark.orientation == "vertical":
            position = (
                DomainContribution.categorical("x", x_values),
                _quantitative_with_baseline("y", y_values, self.mark.baseline),
            )
        else:
            position = (
                _quantitative_with_baseline("x", x_values, self.mark.baseline),
                DomainContribution.categorical("y", y_values),
            )
        return with_color(position, self.data, self.mark.color)

    def _values(
        self, item: Observation[Datum, PositionValue | None]
    ) -> tuple[PositionValue, float | None]:
        category, amount = (
            (item.x, item.y)
            if self.mark.orientation == "vertical"
            else (item.y, item.x)
        )
        if amount is not None and not isinstance(amount, (int, float)):
            raise TypeError("Bar magnitudes must be numeric")
        return category, amount

    def _outside(self, value: float, domain: tuple[float, float]) -> bool:
        # Retain values on a limit (including true zero bars), but not a
        # segment whose only point in the domain is the baseline.
        low, high = domain
        return (value < low and self.mark.baseline <= low) or (
            value > high and self.mark.baseline >= high
        )

    def _label(
        self, datum: Datum, raw: float, domain: tuple[float, float]
    ) -> tuple[DataLabel[Datum], str] | None:
        spec = self.mark.label
        if not domain[0] <= raw <= domain[1] and self.mark.clipped_label is not None:
            if self.mark.clipped_label is False:
                return None
            if self.mark.clipped_label is True:
                spec = replace(spec, text=None) if spec else DataLabel()
            else:
                spec = self.mark.clipped_label
        if spec is None:
            return None
        text = spec.resolve_text(
            datum,
            lambda: (
                str(int(raw)) if isinstance(raw, bool) else str(raw).removesuffix(".0")
            ),
        )
        return (spec, text) if text is not None else None

    def _layout(
        self, context: ChartContext, bars: tuple[_Bar[Datum], ...]
    ) -> MarkLayout:
        result = MarkLayout()
        vertical = self.mark.orientation == "vertical"
        band: Literal["x", "y"] = "x" if vertical else "y"
        scale = context.y_scale if vertical else context.x_scale
        assert not isinstance(scale, BandScale)
        lower, upper = scale.domain
        # Clip in data space so that the bar never enters the label margin.
        baseline = scale(max(lower, min(upper, self.mark.baseline)))
        width = context.bandwidth(band)
        # Each outer band contains the same inner scale, including empty slots.
        groups = None
        if self.mark.position == "grouped":
            groups = _GROUP_BANDS.resolve(self.groups, (pt(0), width))
            width = groups.bandwidth

        grouped = self.mark.group is not None or self.mark.color is not None
        for bar in bars:
            item, raw = bar.item, bar.amount
            datum, group, visible = item.row, item.group, item.visible
            start = context.position(band, bar.category)
            if groups is not None:
                start += groups(group)
            center = start + width / 2
            key = item.datum_key(self.mark.series, grouped)
            if raw is None:
                assert self.mark.missing_label is not None
                marker = self._missing_marker(
                    context, self.mark.missing_label, center, baseline, key
                )
                result.add(marker, visible=visible)
                continue

            value = scale(max(lower, min(upper, raw)))
            low, extent = min(value, baseline), _distance(value, baseline)
            bounds = (
                Bounds(start, low, width, extent)
                if vertical
                else Bounds(low, start, extent, width)
            )
            fill = bar.fill
            assert fill is not None
            symbol: Rect | Bounds
            if extent.points and width.points:
                symbol = Rect(bounds, fill=fill, key=key)
                result.add(symbol, visible=visible)
            else:
                # A zero is still an observation at the baseline, with a
                # label and a guide but no rectangle to send to the backend.
                symbol = bounds
                if key:
                    result.anchor(
                        key, LocalAnchor(bounds, visible=visible, obstacle=False)
                    )
            if bar.label is not None:
                spec, label = bar.label
                inside = spec.position == "inside"
                # Screen y increases downwards. Anchor the label at the free end,
                # including when the bar extends below or left of its baseline.
                before = (
                    raw >= self.mark.baseline if vertical else raw < self.mark.baseline
                )
                if inside:
                    before = not before
                edge = value - _BAR_LABEL_GAP if before else value + _BAR_LABEL_GAP
                horizontal_alignment: Literal["center", "left", "right"] = "center"
                vertical_alignment: Literal["center", "top", "bottom"] = "center"
                if vertical:
                    vertical_alignment = "bottom" if before else "top"
                else:
                    horizontal_alignment = "right" if before else "left"
                text = CanvasText(
                    label,
                    Point(center, edge) if vertical else Point(edge, center),
                    typography=ChartDataLabelTextStyle,
                    color=spec.paint(datum, fill, PrimaryColor),
                    horizontal_alignment=horizontal_alignment,
                    vertical_alignment=vertical_alignment,
                    key=label_key(key) if key else None,
                )
                result.labels.append(
                    LabelRequest(
                        text, symbol, "inside" if inside else "outside", visible=visible
                    )
                )
        if self.mark.key is not None:
            result.declare(
                name
                for row in self.data
                for name in datum_parts(
                    row.datum_key(self.mark.series, grouped),
                    label=self.mark.label is not None or bool(self.mark.clipped_label),
                    missing=self.mark.missing_label is not None,
                )
            )
        return result

    def _missing_marker(
        self,
        context: ChartContext,
        label: str,
        center: Length,
        baseline: Length,
        key: str | None,
    ) -> CanvasText:
        vertical = self.mark.orientation == "vertical"
        x, y = (center, baseline) if vertical else (baseline, center)
        plot = context.plot_bounds
        size = _label_bounds(context.canvas, label)
        # Baselines often coincide with the edge of the plot.
        x = max(plot.x + size.width / 2, min(x, plot.x + plot.width - size.width / 2))
        y = max(
            plot.y + size.height / 2, min(y, plot.y + plot.height - size.height / 2)
        )
        return CanvasText(
            label,
            Point(x, y),
            typography=ChartDataLabelTextStyle,
            color=PrimaryColor,
            horizontal_alignment="center",
            vertical_alignment="center",
            key=missing_key(key) if key else None,
        )

    def _plot_data(
        self, context: ChartContext, bars: tuple[_Bar[Datum], ...]
    ) -> BarPlot | str:
        horizontal = self.mark.orientation == "horizontal"
        band, scale = (
            (context.y_scale, context.x_scale)
            if horizontal
            else (context.x_scale, context.y_scale)
        )
        if not isinstance(band, BandScale) or not isinstance(scale, LinearScale):
            return "requires a band scale and a linear value scale"
        if self.mark.baseline != 0 or not scale.domain[0] <= 0 <= scale.domain[1]:
            return "requires a zero baseline in the value domain"
        if self.mark.missing_label or self.mark.clipped_label:
            return "uses missing or clipped bar annotations"
        spec = self.mark.label
        if spec is not None and (spec.text is not None or spec.color is not None):
            return "uses custom bar text or label colors"
        labels = (
            BarLabels(spec.position == "inside", spec.prefix, spec.suffix)
            if spec
            else None
        )
        grouped = self.mark.position == "grouped"
        groups = self.groups if grouped else (None,)
        if not all(item.visible for item in self.data):
            return "uses hidden bars"
        if sum(self._values(item)[1] is not None for item in self.data) != len(bars):
            return "uses filtered or clipped bars"
        # Keep sparse observations sparse through measurement and previews.
        # Only a workbook writer needs a rectangular array of cells.
        indices = {category: i for i, category in enumerate(band.domain)}
        cells: dict[Hashable, dict[int, BarValue]] = {}
        for bar in bars:
            group = bar.item.group if grouped else None
            index = indices[bar.category]
            row = cells.setdefault(group, {})
            if index in row:
                return "requires at most one bar per category and series"
            if (
                bar.amount is None
                or bar.fill is None
                or not scale.domain[0] <= bar.amount <= scale.domain[1]
            ):
                return "uses missing or clipped bar annotations"
            fill = context.canvas.color(bar.fill).hex
            row[index] = BarValue(index, float(bar.amount), fill)
        if not cells:
            return "requires at least one visible bar"

        def series_for(group: Hashable) -> BarSeries:
            name = str(group) if grouped else self.mark.series
            values = tuple(cells.get(group, {}).values())
            swatches = {v.color for v in values}
            return BarSeries(
                name, values, swatches.pop() if len(swatches) == 1 else None
            )

        # Both gaps are fractions of one bar's width. The outer gap
        # includes the half gutters of the two neighboring inner scales.
        padding = _GROUP_BANDS.padding_inner if grouped else 0
        inner_gap = padding / (1 - padding)
        outer_gap = len(groups) * band.padding_inner / (1 - band.padding_inner)
        return BarPlot(
            categories=tuple(map(str, band.domain)),
            series=tuple(series_for(group) for group in groups),
            horizontal=horizontal,
            group_gap=outer_gap / (1 - padding) + inner_gap,
            bar_gap=inner_gap,
            labels=labels,
        )

    def plan(self, context: ChartContext) -> MarkPlan:
        vertical = self.mark.orientation == "vertical"
        scale = context.y_scale if vertical else context.x_scale
        assert not isinstance(scale, BandScale)
        positive = negative = pt(0)
        bars: list[_Bar[Datum]] = []
        for item in self.data:
            category, raw = self._values(item)
            if not context.contains("x" if vertical else "y", category):
                continue
            if raw is None:
                if self.mark.missing_label is not None and context.contains(
                    "y" if vertical else "x", self.mark.baseline
                ):
                    bars.append(_Bar(item, category, None, None))
                continue
            if self._outside(raw, scale.domain):
                continue
            selected = self._label(item.row, raw, scale.domain)
            fill = (
                context.color(item.color)
                if self.mark.color is not None
                else self.mark.fill(item.row)
                if callable(self.mark.fill)
                else self.mark.fill
            )
            bars.append(_Bar(item, category, raw, selected, fill))
            if selected is None or selected[0].position == "inside":
                continue
            bounds = _label_bounds(context.canvas, selected[1])
            space = (bounds.height if vertical else bounds.width) + _BAR_LABEL_GAP
            if raw < self.mark.baseline:
                negative = max(negative, space)
            else:
                positive = max(positive, space)
        in_domain = tuple(bars)
        return MarkPlan(
            lambda final: self._layout(final, in_domain),
            plot_data=lambda final: self._plot_data(final, in_domain),
            labels=ChartOverflow(top=positive, bottom=negative)
            if vertical
            else ChartOverflow(left=negative, right=positive),
        )


def _quantitative_with_baseline(
    channel: Literal["x", "y"], values: tuple[PositionValue, ...], baseline: float
) -> DomainContribution:
    return DomainContribution(
        channel,
        "quantitative",
        (*(v for v in values if v is not None), baseline),
        include_zero=baseline == 0,
    )


def _distance(first: Length, second: Length) -> Length:
    return first - second if first >= second else second - first

from __future__ import annotations

from collections.abc import Callable, Hashable, Iterable
from dataclasses import dataclass
from typing import Generic, Literal, cast

from ..canvas import CanvasText, Rect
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
    _label_bounds,
    _series_key,
    _with_color,
)
from .content import (
    ChartContent,
    ChartOverflow,
    DomainContribution,
    MarkLayout,
    MarkMeasurement,
    Value,
)
from .context import ChartContext
from .labels import DataLabel, LabelRequest, LabelSpec, resolve_label
from .scales import BandScale


@dataclass(frozen=True)
class BarMark(ChartContent, Generic[Datum]):
    """Anchor data labels at the free ends of vertical or horizontal bars."""

    data: tuple[Datum, ...]
    x: Value[Datum, PositionValue]
    y: Value[Datum, PositionValue]
    color: Value[Datum, Hashable] | None
    orientation: Literal["vertical", "horizontal"]
    baseline: float
    fill: StyleValue[Datum]
    key: Callable[[Datum], str | int] | None
    series: str
    label: DataLabel[Datum] | None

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
        label: LabelSpec[Datum] | None = None,
    ) -> None:
        if not callable(x) or not callable(y):
            raise TypeError("BarMark x and y values must be callable")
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
        object.__setattr__(self, "label", resolve_label(label, bar=True))
        object.__setattr__(
            self,
            "series",
            series or (y.label if orientation == "vertical" else x.label),
        )
        if key is not None and not callable(key):
            raise TypeError("BarMark key must be callable")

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
        return _with_color(position, self.data, self.color)

    def _magnitude(self, datum: Datum) -> float:
        amount = self.y if self.orientation == "vertical" else self.x
        # The quantitative contribution has already checked each nonmissing value.
        return cast(float, amount(datum))

    def _label(self, datum: Datum, raw: float) -> tuple[DataLabel[Datum], str] | None:
        spec = self.label
        if spec is None:
            return None
        text = spec.text(datum) if spec.text else str(raw).removesuffix(".0")
        return (spec, text) if text is not None else None

    def layout(self, context: ChartContext) -> MarkLayout:
        result = MarkLayout()
        vertical = self.orientation == "vertical"
        band: Literal["x", "y"] = "x" if vertical else "y"
        scale = context.y_scale if vertical else context.x_scale
        assert not isinstance(scale, BandScale)
        category = self.x if vertical else self.y
        baseline = scale(self.baseline)
        width = context.bandwidth(band)
        for datum in self.data:
            if not context.contains(band, category(datum)):
                continue
            raw = self._magnitude(datum)
            start = context.position(band, category(datum))
            center = start + width / 2
            prefix = _series_key(self.series, None, False)
            key = f"{prefix}/datum:{self.key(datum)}" if self.key else None
            value = scale(raw)
            low, extent = min(value, baseline), _distance(value, baseline)
            bounds = (
                Bounds(start, low, width, extent)
                if vertical
                else Bounds(low, start, extent, width)
            )
            fill = (
                context.color(self.color(datum))
                if self.color is not None
                else self.fill(datum)
                if callable(self.fill)
                else self.fill
            )
            result.add(Rect(bounds, fill=fill, key=key))
            selected = self._label(datum, raw)
            if selected is not None:
                spec, label = selected
                inside = spec.position == "inside"
                # Screen y increases downwards. Anchor the label at the free end,
                # including when the bar extends below or left of its baseline.
                before = raw >= self.baseline if vertical else raw < self.baseline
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
                    key=f"label:{key}" if key else None,
                )
                result.labels.append(
                    LabelRequest(text, bounds, "inside" if inside else "outside")
                )
        return result

    def measure(self, context: ChartContext) -> MarkMeasurement:
        vertical = self.orientation == "vertical"
        positive = negative = pt(0)
        category = self.x if vertical else self.y
        if self.label is None:
            return MarkMeasurement()
        for datum in self.data:
            raw = self._magnitude(datum)
            if not context.contains("x" if vertical else "y", category(datum)):
                continue
            selected = self._label(datum, raw)
            if selected is None or selected[0].position == "inside":
                continue
            bounds = _label_bounds(context.canvas, selected[1])
            space = (bounds.height if vertical else bounds.width) + _BAR_LABEL_GAP
            if raw < self.baseline:
                negative = max(negative, space)
            else:
                positive = max(positive, space)
        return MarkMeasurement(
            labels=ChartOverflow(top=positive, bottom=negative)
            if vertical
            else ChartOverflow(left=negative, right=positive)
        )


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

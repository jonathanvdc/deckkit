"""Individual metrics and groups of related values."""

from __future__ import annotations

from dataclasses import dataclass, replace

from ...context import Context
from ...theme import (
    AccentColor,
    BodyTextStyle,
    CaptionTextStyle,
    Color,
    MetricTextStyle,
    PrimaryColor,
    SpacingUnit,
    Typography,
)
from ...tokens import DesignToken, TokenAssignment, TokenResolver
from ...units import Length, fr
from ..grid import Grid, GridRow
from ..view import View, _as_view
from ..vstack import VStack
from .semantic_view import StyledSemanticView


@dataclass(frozen=True, init=False)
class Metric(StyledSemanticView["Metric.Style"]):
    """Emphasize a value together with a short descriptive label.

    Both slots accept strings or views. The default recipe stacks the value
    above the label and uses the theme's metric font and accent color for it.

    Args:
        value: The primary value or visualization to emphasize.
        label: Supporting content that explains the value.
    """

    @dataclass(frozen=True)
    class Style:
        value_font: Typography
        value_color: Color
        label_font: Typography
        spacing: Length

    @staticmethod
    def _default_style(values: TokenResolver) -> Style:
        return Metric.Style(
            values[MetricTextStyle],
            values[AccentColor],
            values[CaptionTextStyle],
            values[SpacingUnit] * 2,
        )

    style_token = DesignToken[Style](
        "component.metric",
        lambda values: Metric._default_style(values),
        value_type=Style,
    )

    value: View
    label: View

    def __init__(self, value: str | View, label: str | View) -> None:
        object.__setattr__(self, "value", _as_view(value, "Metric.value"))
        object.__setattr__(self, "label", _as_view(label, "Metric.label"))

    def body(self, context: Context) -> View:
        """Stack and style the value and label using the default recipe."""
        style = context.environment[self.style_token]
        return VStack(
            self.value.defaults(font=style.value_font, foreground=style.value_color),
            self.label.defaults(font=style.label_font),
            spacing=style.spacing,
        )


@dataclass(frozen=True, init=False)
class MetricGroup(StyledSemanticView["MetricGroup.Style"]):
    """Arrange related metrics in equal-width columns, filling each row in order.

    Omit columns for a single row or set it to 1 for a vertical stack.
    Set highlight to the zero-based index of the accent value across the
    whole group. Each Metric can override its own style.
    """

    @dataclass(frozen=True)
    class Style:
        spacing: Length
        value_font: Typography
        label_font: Typography

    @staticmethod
    def _default_style(values: TokenResolver) -> Style:
        value = values[MetricTextStyle]
        size = value.size * 1.2
        return MetricGroup.Style(
            spacing=values[SpacingUnit] * 6,
            value_font=replace(
                value,
                font=replace(value.font, weight="bold"),
                size=size,
                line_height=value.line_height or size * value.line_spacing,
            ),
            label_font=values[BodyTextStyle],
        )

    style_token = DesignToken[Style](
        "component.metric-group",
        lambda values: MetricGroup._default_style(values),
        value_type=Style,
    )

    metrics: tuple[Metric, ...]
    columns: int | None
    highlight: int | None

    def __init__(
        self, *metrics: Metric, columns: int | None = None, highlight: int | None = None
    ) -> None:
        if not metrics:
            raise ValueError("MetricGroup requires at least one metric")
        if not all(isinstance(metric, Metric) for metric in metrics):
            raise TypeError("MetricGroup children must be Metric instances")
        if columns is not None:
            if type(columns) is not int:
                raise TypeError("MetricGroup columns must be an integer")
            if columns < 1:
                raise ValueError("MetricGroup columns must be positive")
        if highlight is not None:
            if type(highlight) is not int:
                raise TypeError("MetricGroup highlight must be an integer index")
            if not 0 <= highlight < len(metrics):
                raise ValueError("MetricGroup highlight must select a metric")
        object.__setattr__(self, "metrics", metrics)
        object.__setattr__(self, "columns", columns)
        object.__setattr__(self, "highlight", highlight)

    def body(self, context: Context) -> View:
        style = context.environment[self.style_token]
        cells = [
            metric.with_defaults(
                {Metric.style_token: _GroupMetricStyle(index == self.highlight)}
            )
            for index, metric in enumerate(self.metrics)
        ]
        columns = min(self.columns or len(cells), len(cells))
        return Grid(
            *(GridRow(*cells[i : i + columns]) for i in range(0, len(cells), columns)),
            columns=(fr(1),) * columns,
            horizontal_spacing=style.spacing,
            vertical_spacing=style.spacing,
        )


@dataclass(frozen=True)
class _GroupMetricStyle(TokenAssignment[Metric.Style]):
    """Resolve group defaults in each metric's own token scope."""

    highlighted: bool

    def resolve(self, values: TokenResolver) -> Metric.Style:
        group = values[MetricGroup.style_token]
        return replace(
            values.inherited(Metric.style_token),
            value_font=group.value_font,
            label_font=group.label_font,
            value_color=values[AccentColor if self.highlighted else PrimaryColor],
        )

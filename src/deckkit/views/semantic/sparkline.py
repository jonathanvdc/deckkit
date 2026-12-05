"""A compact, themeable chart of an ordered series."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from math import isfinite
from typing import overload

from typing_extensions import Self

from ...canvas import CanvasElement, Line, Stroke
from ...charts.chart import Chart, ChartInsets
from ...charts.content import ChartContent, DomainContribution, value
from ...charts.context import ChartContext
from ...charts.marks import LineMark
from ...charts.scales import LinearScale, LinearScaleSpec
from ...context import Context
from ...geometry import Point
from ...theme import AccentColor, MutedColor, SpacingUnit
from ...tokens import DesignToken, TokenResolver
from ...units import Length, pt, require_length
from ..modifier_views import unbounded
from ..view import View
from .semantic_view import StyledSemanticView


@dataclass(frozen=True)
class _Reference(ChartContent):
    value: float
    stroke: Stroke

    def domain_contributions(self) -> tuple[DomainContribution, ...]:
        return (DomainContribution.quantitative("y", (self.value,)),)

    def lower(self, context: ChartContext) -> Iterable[CanvasElement]:
        scale = context.y_scale
        assert isinstance(scale, LinearScale)
        if not scale.domain[0] <= self.value <= scale.domain[1]:
            return
        bounds = context.plot_bounds
        if bounds.width > pt(0) and bounds.height > pt(0):
            y = context.position("y", self.value)
            if bounds.y <= y <= bounds.y + bounds.height:
                yield Line(
                    Point(bounds.x, y),
                    Point(bounds.x + bounds.width, y),
                    self.stroke,
                    key="reference",
                )


@dataclass(frozen=True, init=False)
class Sparkline(StyledSemanticView["Sparkline.Style"]):
    """Show a compact trend, with an optional shared domain and reference line."""

    @dataclass(frozen=True)
    class Style:
        ideal_width: Length
        height: Length
        padding: Length
        stroke: Stroke
        point_radius: Length
        reference_stroke: Stroke

        def __post_init__(self) -> None:
            for length in (
                self.ideal_width,
                self.height,
                self.padding,
                self.point_radius,
            ):
                require_length(length)
                if length < pt(0):
                    raise ValueError("Sparkline style lengths must be nonnegative")
            if self.ideal_width == pt(0) or self.height == pt(0):
                raise ValueError("Sparkline ideal width and height must be positive")
            if not isinstance(self.stroke, Stroke) or not isinstance(
                self.reference_stroke, Stroke
            ):
                raise TypeError("Sparkline styles must use Stroke values")

    @staticmethod
    def _default_style(values: TokenResolver) -> Style:
        unit = values[SpacingUnit]
        return Sparkline.Style(
            ideal_width=unit * 18,
            height=unit * 6,
            padding=unit / 3,
            stroke=Stroke(AccentColor, unit / 3, line_cap="round", line_join="round"),
            point_radius=unit / 2,
            reference_stroke=Stroke(MutedColor, unit / 6, opacity=0.5),
        )

    style_token = DesignToken[Style](
        "component.sparkline",
        lambda values: Sparkline._default_style(values),
        value_type=Style,
    )

    values: tuple[float | None, ...]
    domain: tuple[float, float] | None
    reference: float | None

    def __init__(
        self,
        values: Iterable[float | None],
        *,
        domain: tuple[float, float] | None = None,
        reference: float | None = None,
    ) -> None:
        observations = tuple(values)
        if any(number is not None and not isfinite(number) for number in observations):
            raise ValueError("Sparkline values must be finite or None")
        if reference is not None and not isfinite(reference):
            raise ValueError("Sparkline reference must be finite")
        if domain is not None:
            domain = LinearScaleSpec(domain=domain, nice=False).infer_domain(())
        object.__setattr__(self, "values", observations)
        object.__setattr__(self, "domain", domain)
        object.__setattr__(self, "reference", reference)

    # The base method accepts fields from any style dataclass.
    @overload  # type: ignore[override]
    def style(self, style: Sparkline.Style, /) -> Self: ...

    @overload
    def style(
        self,
        *,
        ideal_width: Length = ...,
        height: Length = ...,
        padding: Length = ...,
        stroke: Stroke = ...,
        point_radius: Length = ...,
        reference_stroke: Stroke = ...,
    ) -> Self: ...

    def style(self, *styles: Sparkline.Style, **changes: object) -> Self:
        """Replace the style or override specific sparkline fields."""
        return super().style(*styles, **changes)

    def body(self, context: Context) -> View:
        style = context.environment[self.style_token]
        trend = LineMark(
            enumerate(self.values),
            x=value("Observation", lambda item: item[0]),
            y=value("Value", lambda item: item[1]),
            stroke=style.stroke,
            point_radius=style.point_radius,
            series="sparkline",
        )
        marks: tuple[ChartContent, ...] = (trend,)
        if self.reference is not None:
            marks = (_Reference(self.reference, style.reference_stroke), trend)
        return Chart(
            *marks,
            x_scale=LinearScaleSpec(nice=False),
            y_scale=LinearScaleSpec(domain=self.domain, nice=False),
            plot_insets=ChartInsets(*((style.padding,) * 4)),
            x_axis=None,
            y_axis=None,
            legend=None,
        ).frame(ideal_width=style.ideal_width, max_width=unbounded, height=style.height)

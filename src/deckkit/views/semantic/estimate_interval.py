"""A compact point estimate and interval."""

from __future__ import annotations

from dataclasses import dataclass
from math import isfinite
from typing import overload

from typing_extensions import Self

from ...canvas import Stroke
from ...charts.chart import Chart, ChartInsets
from ...charts.content import value
from ...charts.interval import IntervalMark
from ...charts.scales import LinearScaleSpec
from ...context import Context
from ...layout.specifications import unbounded
from ...theme import AccentColor, ColorStyle, PrimaryColor, SpacingUnit
from ...tokens import DesignToken, TokenResolver
from ...units import Length, pt, require_length
from ..spacer import Spacer
from ..variants import ViewThatFits
from ..view import View
from .semantic_view import StyledSemanticView


@dataclass(frozen=True)
class EstimateInterval(StyledSemanticView["EstimateInterval.Style"]):
    """Show an estimate with a horizontal interval, optionally on a shared scale."""

    @dataclass(frozen=True)
    class Style:
        ideal_width: Length
        height: Length
        padding: Length
        stroke: Stroke
        point_fill: ColorStyle
        point_radius: Length
        cap_length: Length

        def __post_init__(self) -> None:
            for length in (
                self.ideal_width,
                self.height,
                self.padding,
                self.point_radius,
                self.cap_length,
            ):
                require_length(length)
                if length < pt(0):
                    raise ValueError(
                        "EstimateInterval style lengths must be nonnegative"
                    )
            if self.height == pt(0) or self.ideal_width == pt(0):
                raise ValueError(
                    "EstimateInterval ideal width and height must be positive"
                )
            if not isinstance(self.stroke, Stroke):
                raise TypeError("EstimateInterval.stroke must be a Stroke")

    @staticmethod
    def _default_style(values: TokenResolver) -> Style:
        unit = values[SpacingUnit]
        return EstimateInterval.Style(
            ideal_width=unit * 24,
            height=unit * 6,
            padding=unit / 2,
            stroke=Stroke(AccentColor, unit / 3),
            point_fill=PrimaryColor,
            point_radius=unit * 0.7,
            cap_length=unit * 1.5,
        )

    style_token = DesignToken[Style](
        "component.estimate-interval",
        lambda values: EstimateInterval._default_style(values),
        value_type=Style,
    )

    estimate: float
    lower: float
    upper: float
    domain: tuple[float, float] | None = None

    def __post_init__(self) -> None:
        if not all(
            isfinite(number) for number in (self.estimate, self.lower, self.upper)
        ):
            raise ValueError("EstimateInterval values must be finite")
        if self.lower > self.upper:
            raise ValueError(
                "EstimateInterval lower bound must not exceed its upper bound"
            )
        if self.domain is not None:
            LinearScaleSpec(domain=self.domain, nice=False).infer_domain(())

    # The base method accepts fields from any style dataclass.
    @overload  # type: ignore[override]
    def style(self, style: EstimateInterval.Style, /) -> Self: ...

    @overload
    def style(
        self,
        *,
        ideal_width: Length = ...,
        height: Length = ...,
        padding: Length = ...,
        stroke: Stroke = ...,
        point_fill: ColorStyle = ...,
        point_radius: Length = ...,
        cap_length: Length = ...,
    ) -> Self: ...

    def style(self, *styles: EstimateInterval.Style, **changes: object) -> Self:
        """Replace the style or override individual interval fields."""
        return super().style(*styles, **changes)

    def body(self, context: Context) -> View:
        style = context.environment[self.style_token]
        mark = IntervalMark(
            (self,),
            category=value("Row", lambda row: "interval"),
            estimate=value("Estimate", lambda row: row.estimate),
            lower=value("Lower", lambda row: row.lower),
            upper=value("Upper", lambda row: row.upper),
            stroke=style.stroke,
            point_fill=style.point_fill,
            point_radius=style.point_radius,
            cap_length=style.cap_length,
            key=lambda row: "interval",
        )
        chart = Chart(
            mark,
            x_scale=LinearScaleSpec(domain=self.domain, nice=False),
            plot_insets=ChartInsets(*((style.padding,) * 4)),
            x_axis=None,
            y_axis=None,
            legend=None,
        )
        # Compact table cells may collapse completely in a narrow column.
        return ViewThatFits(chart, Spacer()).frame(
            ideal_width=style.ideal_width, max_width=unbounded, height=style.height
        )

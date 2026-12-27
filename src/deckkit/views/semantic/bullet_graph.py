"""Compact actual-versus-target data graphics."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from math import isfinite
from typing import overload

from typing_extensions import Self

from ...canvas import (
    CanvasContext,
    CanvasElement,
    CanvasScene,
    CanvasSize,
    Line,
    Rect,
    Stroke,
)
from ...charts.scales import LinearScale
from ...context import Context
from ...drawables import Bounds
from ...geometry import Point
from ...layout.specifications import unbounded
from ...theme import (
    AccentColor,
    ColorStyle,
    MutedColor,
    PrimaryColor,
    SpacingUnit,
    SurfaceColor,
)
from ...tokens import DesignToken, TokenResolver
from ...units import Length, pt, require_length
from ..canvas import Canvas
from ..view import View
from .semantic_view import StyledSemanticView


@dataclass(frozen=True)
class BulletBand:
    """Fill from the preceding band (or the domain start) to this upper bound."""

    upper: float
    fill: ColorStyle

    def __post_init__(self) -> None:
        if not isfinite(self.upper):
            raise ValueError("BulletBand upper bound must be finite")


@dataclass(frozen=True, init=False)
class BulletGraph(StyledSemanticView["BulletGraph.Style"]):
    """Show an actual value as a zero-based bar and a target as a tick."""

    @dataclass(frozen=True)
    class Style:
        ideal_width: Length
        height: Length
        padding: Length
        track_height: Length
        bar_height: Length
        target_height: Length
        track_fill: ColorStyle | None
        bar_fill: ColorStyle
        target_stroke: Stroke

        def __post_init__(self) -> None:
            for length in (
                self.ideal_width,
                self.height,
                self.padding,
                self.track_height,
                self.bar_height,
                self.target_height,
            ):
                require_length(length)
                if length < pt(0):
                    raise ValueError("BulletGraph style lengths must be nonnegative")
            if self.height == pt(0) or self.ideal_width == pt(0):
                raise ValueError("BulletGraph ideal width and height must be positive")
            if not isinstance(self.target_stroke, Stroke):
                raise TypeError("BulletGraph.target_stroke must be a Stroke")

    @staticmethod
    def _default_style(values: TokenResolver) -> Style:
        unit = values[SpacingUnit]
        return BulletGraph.Style(
            ideal_width=unit * 27,
            height=unit * 6,
            padding=unit / 2,
            track_height=unit * 3,
            bar_height=unit * 1.5,
            target_height=unit * 4.5,
            track_fill=values[SurfaceColor].mix(values[MutedColor], 0.18),
            bar_fill=AccentColor,
            target_stroke=Stroke(PrimaryColor, unit / 3),
        )

    style_token = DesignToken[Style](
        "component.bullet-graph",
        lambda values: BulletGraph._default_style(values),
        value_type=Style,
    )

    actual: float
    target: float
    domain: tuple[float, float]
    bands: tuple[BulletBand, ...]

    def __init__(
        self,
        actual: float,
        *,
        target: float,
        domain: tuple[float, float],
        bands: Iterable[BulletBand] = (),
    ) -> None:
        lower, upper = domain
        if not all(isfinite(number) for number in (actual, target, lower, upper)):
            raise ValueError("BulletGraph values and domain must be finite")
        if lower >= upper or not lower <= 0 <= upper:
            raise ValueError("BulletGraph domain must be increasing and include zero")
        if not lower <= actual <= upper or not lower <= target <= upper:
            raise ValueError("BulletGraph actual and target must be within its domain")
        resolved_bands = tuple(bands)
        previous = lower
        for band in resolved_bands:
            if not isinstance(band, BulletBand):
                raise TypeError("BulletGraph bands must be BulletBand values")
            if not previous < band.upper <= upper:
                raise ValueError(
                    "BulletGraph band bounds must increase within its domain"
                )
            previous = band.upper
        object.__setattr__(self, "actual", actual)
        object.__setattr__(self, "target", target)
        object.__setattr__(self, "domain", (lower, upper))
        object.__setattr__(self, "bands", resolved_bands)

    # The base method accepts fields from any style dataclass.
    @overload  # type: ignore[override]
    def style(self, style: BulletGraph.Style, /) -> Self: ...

    @overload
    def style(
        self,
        *,
        ideal_width: Length = ...,
        height: Length = ...,
        padding: Length = ...,
        track_height: Length = ...,
        bar_height: Length = ...,
        target_height: Length = ...,
        track_fill: ColorStyle | None = ...,
        bar_fill: ColorStyle = ...,
        target_stroke: Stroke = ...,
    ) -> Self: ...

    def style(self, *styles: BulletGraph.Style, **changes: object) -> Self:
        """Replace the style or override individual bullet graph fields."""
        return super().style(*styles, **changes)

    def body(self, context: Context) -> View:
        style = context.environment[self.style_token]

        def render(canvas: CanvasContext, size: CanvasSize) -> CanvasScene:
            inset = max(style.padding, style.target_stroke.width / 2)
            if size.width <= inset * 2 or size.height == pt(0):
                return CanvasScene()
            position = LinearScale(self.domain, (inset, size.width - inset))
            center = size.height / 2
            track = min(style.track_height, size.height)
            bar = min(style.bar_height, size.height)
            target = min(style.target_height, size.height - style.target_stroke.width)

            def rectangle(
                start: float, end: float, height: Length, fill: ColorStyle, key: str
            ) -> Rect:
                left, right = sorted((position(start), position(end)))
                return Rect(
                    Bounds(left, center - height / 2, right - left, height),
                    fill=fill,
                    key=key,
                )

            lower, upper = self.domain
            items: list[CanvasElement] = []
            if track > pt(0):
                if style.track_fill is not None:
                    items.append(
                        rectangle(lower, upper, track, style.track_fill, "track")
                    )
                for i, band in enumerate(self.bands):
                    items.append(
                        rectangle(lower, band.upper, track, band.fill, f"band-{i}")
                    )
                    lower = band.upper
            if self.actual != 0 and bar > pt(0):
                items.append(rectangle(0, self.actual, bar, style.bar_fill, "actual"))
            if target > pt(0):
                x = position(self.target)
                items.append(
                    Line(
                        Point(x, center - target / 2),
                        Point(x, center + target / 2),
                        style.target_stroke,
                        key="target",
                    )
                )
            return CanvasScene(*items)

        return Canvas(render).frame(
            ideal_width=style.ideal_width, max_width=unbounded, height=style.height
        )

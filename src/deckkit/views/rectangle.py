from __future__ import annotations

from dataclasses import dataclass

from ..canvas import Stroke
from ..canvas._geometry import validate_opacity
from ..context import Context
from ..expanded_views import ExpandedMetadata, ExpandedRectangle
from ..layout.policies import ShapeLayout
from ..paint import LinearGradient
from ..theme import Color, ColorStyle, ForegroundColor
from ..units import Length, pt, require_length
from .primitive_view import PrimitiveView


@dataclass(frozen=True)
class Rectangle(PrimitiveView):
    """A filled rectangle with an optional stroke. Use zero fill opacity for an outline."""

    corner_radius: Length = pt(0)
    stroke: Stroke | None = None
    fill_opacity: float = 1.0
    fill: ColorStyle | LinearGradient | None = None

    def __post_init__(self) -> None:
        require_length(self.corner_radius)
        if self.corner_radius.points < 0:
            raise ValueError("Rectangle corner radius must be non-negative")
        validate_opacity(self.fill_opacity)

    def expand(self, context: Context, metadata: ExpandedMetadata) -> ExpandedRectangle:
        stroke = self.stroke
        stroke_color = None
        if stroke is not None:
            style = stroke.style
            stroke_color = (
                style if isinstance(style, Color) else context.environment[style]
            ).hex
        return ExpandedRectangle(
            metadata,
            ShapeLayout(),
            self._fill_color(context).hex,
            self.corner_radius,
            stroke_color,
            stroke.width if stroke is not None else pt(0),
            stroke.dash if stroke is not None else (),
            self.fill_opacity,
            stroke.opacity if stroke is not None else 1.0,
            stroke.line_cap if stroke is not None else "butt",
            stroke.line_join if stroke is not None else "miter",
            self.fill.resolve(context.environment)
            if isinstance(self.fill, LinearGradient)
            else None,
        )

    def _fill_color(self, context: Context) -> Color:
        if isinstance(self.fill, Color):
            return self.fill
        if self.fill is None or isinstance(self.fill, LinearGradient):
            return context.environment[ForegroundColor]
        return context.environment[self.fill]

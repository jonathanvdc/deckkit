from __future__ import annotations

from dataclasses import dataclass

from ..canvas import Stroke
from ..canvas._geometry import validate_opacity
from ..canvas.elements import Ellipse as CanvasEllipse
from ..context import Context
from ..drawables import Bounds
from ..expanded_views import ExpandedDrawing, ExpandedMetadata
from ..theme import ColorStyle, ForegroundColor
from ..units import pt
from ._drawing import expand_drawing
from .primitive_view import PrimitiveView


@dataclass(frozen=True)
class Ellipse(PrimitiveView):
    """An ellipse that fills the space proposed by layout."""

    fill: ColorStyle | None = ForegroundColor
    stroke: Stroke | None = None
    fill_opacity: float = 1.0

    def __post_init__(self) -> None:
        validate_opacity(self.fill_opacity)

    def expand(self, context: Context, metadata: ExpandedMetadata) -> ExpandedDrawing:
        return expand_drawing(
            CanvasEllipse(
                Bounds(pt(0), pt(0), pt(0), pt(0)),
                fill=self.fill,
                stroke=self.stroke,
                fill_opacity=self.fill_opacity,
            ),
            context,
            metadata,
        )

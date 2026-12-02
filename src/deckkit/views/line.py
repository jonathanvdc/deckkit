from __future__ import annotations

from dataclasses import dataclass, field

from ..canvas import Stroke
from ..canvas.elements import Line as CanvasLine
from ..context import Context
from ..expanded_views import ExpandedDrawing, ExpandedMetadata
from ..geometry import Point
from ._drawing import expand_drawing
from .primitive_view import PrimitiveView


@dataclass(frozen=True)
class Line(PrimitiveView):
    """A stroked segment sized intrinsically from its endpoints and stroke width."""

    start: Point
    end: Point
    stroke: Stroke = field(default_factory=Stroke)

    def __post_init__(self) -> None:
        if not isinstance(self.start, Point) or not isinstance(self.end, Point):
            raise TypeError("Line endpoints must be Point values")
        if not isinstance(self.stroke, Stroke):
            raise TypeError("Line stroke must be a Stroke")

    def expand(self, context: Context, metadata: ExpandedMetadata) -> ExpandedDrawing:
        return expand_drawing(
            CanvasLine(self.start, self.end, self.stroke), context, metadata
        )

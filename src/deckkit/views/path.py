from __future__ import annotations

from dataclasses import dataclass, field

from ..canvas import CanvasPathCommand, Stroke
from ..canvas.path import Path as CanvasPath
from ..context import Context
from ..expanded_views import ExpandedDrawing, ExpandedMetadata
from ..theme import ColorStyle
from ._drawing import expand_drawing
from .primitive_view import PrimitiveView


@dataclass(frozen=True)
class Path(PrimitiveView):
    """A path whose supplied commands give it an intrinsic size in points."""

    commands: tuple[CanvasPathCommand, ...]
    fill: ColorStyle | None = None
    stroke: Stroke | None = field(default_factory=Stroke)
    fill_opacity: float = 1.0
    _element: CanvasPath = field(init=False, repr=False, compare=False)

    def __post_init__(self) -> None:
        commands = tuple(self.commands)
        if not all(isinstance(command, CanvasPathCommand) for command in commands):
            raise TypeError("Path commands must be CanvasPathCommand values")
        object.__setattr__(self, "commands", commands)
        object.__setattr__(
            self,
            "_element",
            CanvasPath(commands, self.fill, self.stroke, self.fill_opacity),
        )

    def expand(self, context: Context, metadata: ExpandedMetadata) -> ExpandedDrawing:
        return expand_drawing(self._element, context, metadata)

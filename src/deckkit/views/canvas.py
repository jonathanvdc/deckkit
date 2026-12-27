from __future__ import annotations

from dataclasses import dataclass

from ..canvas import CanvasRenderer, CanvasSize
from ..context import Context
from ..expanded_views import ExpandedCanvas, ExpandedMetadata
from ..layout.policies import CanvasLayout
from .primitive_view import PrimitiveView


@dataclass(frozen=True)
class Canvas(PrimitiveView):
    """A size-dependent retained drawing scene in local physical coordinates."""

    renderer: CanvasRenderer
    ideal_size: CanvasSize | None = None

    def __post_init__(self) -> None:
        if self.ideal_size is not None and not isinstance(self.ideal_size, CanvasSize):
            raise TypeError("Canvas ideal_size must be a CanvasSize")
        if not callable(self.renderer):
            raise TypeError("Canvas renderer must be callable")

    def expand(self, context: Context, metadata: ExpandedMetadata) -> ExpandedCanvas:
        return ExpandedCanvas(
            metadata,
            CanvasLayout(self.renderer, context.environment, self.ideal_size),
            self.renderer,
        )

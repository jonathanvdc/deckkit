from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from ..context import Environment
from ..theme import Color, ColorStyle, ForegroundColor
from ..units import Length, exceeds, pt, require_length

if TYPE_CHECKING:
    from ..fonts import FontResolver
    from ..measurement import TextMeasurer


@dataclass(frozen=True)
class CanvasSize:
    width: Length
    height: Length

    def __post_init__(self) -> None:
        require_length(self.width)
        require_length(self.height)
        if self.width < pt(0) or self.height < pt(0):
            raise ValueError("Canvas dimensions must be non-negative")

    def require(
        self,
        *,
        width: Length = pt(0),
        height: Length = pt(0),
        reason: str = "Canvas content does not fit",
    ) -> None:
        """Reject an insufficient offer without treating a sizing probe as a render error."""
        minimum = CanvasSize(width, height)
        if exceeds(width, self.width) or exceeds(height, self.height):
            raise CanvasOverflow(self, minimum, reason)


class CanvasOverflow(ValueError):
    """A renderer rejected its size. CanvasLayout supplies proposal evidence."""

    def __init__(self, available: CanvasSize, minimum: CanvasSize, reason: str):
        self.available = available
        self.minimum = minimum
        self.reason = reason
        super().__init__(reason)


@dataclass(frozen=True)
class CanvasContext:
    environment: Environment
    measurer: TextMeasurer
    font_resolver: FontResolver

    def color(self, style: ColorStyle = ForegroundColor) -> Color:
        return style if isinstance(style, Color) else self.environment[style]

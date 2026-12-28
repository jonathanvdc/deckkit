from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from ..fonts import Font, ResolvedFont
from ..measurement import MeasuredText
from ..paint import ResolvedLinearGradient
from ..units import Length
from .bounds import Bounds
from .drawable import Drawable, FontUsage

TextPlacement = Literal["block", "rows"]


@dataclass(frozen=True)
class DrawableText(Drawable):
    content_bounds: Bounds
    text: str
    color: str
    font: ResolvedFont
    requested_font: Font
    font_size: Length
    metrics: MeasuredText
    rotation: float = 0.0
    gradient: ResolvedLinearGradient | None = None
    is_slide_number: bool = False
    explicit_typeface: bool = False
    text_placement: TextPlacement = "block"

    @property
    def accessible_text(self) -> str:
        return self.text

    def font_usage(self) -> tuple[FontUsage, ...]:
        return (FontUsage(self.requested_font, self.font, self.font_size, self.text),)

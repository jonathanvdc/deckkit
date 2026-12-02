from __future__ import annotations

from dataclasses import dataclass

from ..measurement import MeasuredRichText
from ..paint import ResolvedLinearGradient
from .bounds import Bounds
from .drawable import Drawable


@dataclass(frozen=True)
class DrawableRichText(Drawable):
    """Measured rich text with fallback children for simple drawing backends."""

    content_bounds: Bounds
    metrics: MeasuredRichText
    _children: tuple[Drawable, ...]
    gradient: ResolvedLinearGradient | None = None

    @property
    def children(self) -> tuple[Drawable, ...]:
        return self._children

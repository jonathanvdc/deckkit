"""A measured equation is one editable graphic, including across builds."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass

from ..fonts import Font
from ..math._boxes import MathGeometry, Rule
from ..math._font import Glyph
from ..math.expressions import MathExpr, linear_text
from .drawable import Drawable


@dataclass(frozen=True)
class DrawableMath(Drawable):
    expression: MathExpr
    requested_font: Font
    geometry: MathGeometry
    display: bool
    color: str

    def ink(self) -> Iterator[tuple[str, Glyph | Rule]]:
        for _, mark in self.geometry.ink():
            yield self.color, mark

    @property
    def text(self) -> str:
        return linear_text(self.expression)

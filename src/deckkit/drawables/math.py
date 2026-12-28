"""A measured equation is one editable graphic, including across builds."""

from __future__ import annotations

from dataclasses import dataclass

from ..fonts import Font
from ..math._boxes import MathGeometry
from ..math.expressions import MathExpr, linear_text
from .drawable import Drawable


@dataclass(frozen=True)
class DrawableMath(Drawable):
    expression: MathExpr
    requested_font: Font
    geometry: MathGeometry
    display: bool
    color: str

    @property
    def text(self) -> str:
        return linear_text(self.expression)

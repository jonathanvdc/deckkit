from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from ..paint import ResolvedLinearGradient
from ..units import Length, pt
from .bounds import Bounds
from .drawable import Drawable


@dataclass(frozen=True)
class DrawableRectangle(Drawable):
    content_bounds: Bounds
    color: str
    corner_radius: Length = pt(0)
    stroke: str | None = None
    stroke_width: Length = pt(0)
    dash: tuple[Length, ...] = ()
    fill_opacity: float = 1.0
    stroke_opacity: float = 1.0
    line_cap: Literal["butt", "round", "square"] = "butt"
    line_join: Literal["miter", "round", "bevel"] = "miter"
    gradient: ResolvedLinearGradient | None = None

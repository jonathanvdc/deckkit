from dataclasses import dataclass
from typing import Literal

from ..geometry import Point
from ..units import Length, pt
from .drawable import Drawable

DEFAULT_CONNECTOR_WIDTH = pt(2)


@dataclass(frozen=True)
class DrawableConnector(Drawable):
    points: tuple[Point, ...]
    color: str
    start_cap: Literal["none", "arrow"]
    end_cap: Literal["none", "arrow"]
    width: Length = DEFAULT_CONNECTOR_WIDTH
    dash: tuple[Length, ...] = ()
    opacity: float = 1.0
    line_cap: Literal["butt", "round", "square"] = "butt"
    line_join: Literal["miter", "round", "bevel"] = "miter"

    @property
    def start(self) -> Point:
        return self.points[0]

    @property
    def end(self) -> Point:
        return self.points[-1]

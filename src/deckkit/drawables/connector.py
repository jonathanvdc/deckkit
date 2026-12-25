from __future__ import annotations

from dataclasses import dataclass, replace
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

    # Visible runs in local coordinates. The full route remains available for anchors.
    pieces: tuple[tuple[Point, ...], ...] | None = None

    def fragments(self) -> tuple[DrawableConnector, ...]:
        if self.pieces is None:
            return (self,)

        def absolute(p: Point) -> Point:
            return Point(p.x + self.bounds.x, p.y + self.bounds.y)

        return tuple(
            replace(
                self,
                points=tuple(map(absolute, run)),
                pieces=None,
                start_cap=self.start_cap
                if i == 0 and absolute(run[0]) == self.start
                else "none",
                end_cap=self.end_cap
                if i == len(self.pieces) - 1 and absolute(run[-1]) == self.end
                else "none",
            )
            for i, run in enumerate(self.pieces)
        )

    @property
    def start(self) -> Point:
        return self.points[0]

    @property
    def end(self) -> Point:
        return self.points[-1]

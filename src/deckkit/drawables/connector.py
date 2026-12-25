from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Literal

from ..geometry import ConnectorGeometry, Point
from ..units import Length, pt
from .drawable import Drawable

DEFAULT_CONNECTOR_WIDTH = pt(2)


@dataclass(frozen=True)
class DrawableConnector(Drawable):
    geometry: ConnectorGeometry
    color: str
    start_cap: Literal["none", "arrow"]
    end_cap: Literal["none", "arrow"]
    width: Length = DEFAULT_CONNECTOR_WIDTH
    dash: tuple[Length, ...] = ()
    opacity: float = 1.0
    line_cap: Literal["butt", "round", "square"] = "butt"
    line_join: Literal["miter", "round", "bevel"] = "miter"

    @property
    def points(self) -> tuple[Point, ...]:
        return tuple(
            Point(p.x + self.bounds.x, p.y + self.bounds.y)
            for p in self.geometry.route.points
        )

    def fragments(self) -> tuple[DrawableConnector, ...]:
        if not self.geometry.interrupted:
            return (self,)
        paths = self.geometry.visible_paths
        route = self.geometry.route
        return tuple(
            replace(
                self,
                geometry=ConnectorGeometry.from_route(run),
                start_cap=self.start_cap
                if i == 0 and run.points[0] == route.points[0]
                else "none",
                end_cap=self.end_cap
                if i == len(paths) - 1 and run.points[-1] == route.points[-1]
                else "none",
            )
            for i, run in enumerate(paths)
        )

    @property
    def start(self) -> Point:
        return self.points[0]

    @property
    def end(self) -> Point:
        return self.points[-1]

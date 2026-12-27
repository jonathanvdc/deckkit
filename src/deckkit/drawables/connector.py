from __future__ import annotations

from dataclasses import dataclass, field, replace
from typing import TYPE_CHECKING, Literal

from ..geometry import ConnectorGeometry, Point
from ..units import Length, pt
from .drawable import Drawable

if TYPE_CHECKING:
    from ..layout import ConnectorTargets

DEFAULT_CONNECTOR_WIDTH = pt(2)


@dataclass(frozen=True)
class DrawableConnector(Drawable):
    geometry: ConnectorGeometry
    color: str
    start_marker: Literal["none", "arrow"]
    end_marker: Literal["none", "arrow"]
    width: Length = DEFAULT_CONNECTOR_WIDTH
    dash: tuple[Length, ...] = ()
    opacity: float = 1.0
    line_cap: Literal["butt", "round", "square"] = "butt"
    line_join: Literal["miter", "round", "bevel"] = "miter"
    targets: ConnectorTargets | None = field(default=None, compare=False, repr=False)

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
                start_marker=self.start_marker
                if i == 0 and run.points[0] == route.points[0]
                else "none",
                end_marker=self.end_marker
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

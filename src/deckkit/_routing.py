"""Connector geometry in the coordinate system of the annotated content."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal, Union

from .geometry import Point


@dataclass(frozen=True, init=False)
class Polyline:
    """Travel through fixed waypoints measured from the content's top left."""

    waypoints: tuple[Point, ...]

    def __init__(self, *waypoints: Point) -> None:
        if not waypoints:
            raise ValueError("Polyline requires at least one waypoint")
        if not all(isinstance(point, Point) for point in waypoints):
            raise TypeError("Polyline waypoints must be Points")
        object.__setattr__(self, "waypoints", waypoints)


Route = Union[Literal["straight"], Polyline]

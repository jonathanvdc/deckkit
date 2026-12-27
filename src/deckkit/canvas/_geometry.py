from __future__ import annotations

from math import isfinite

from .._xml import require_xml_text
from ..drawables import Bounds
from ..geometry import Point
from ..units import pt


def validate_key(key: str | None) -> None:
    if key is not None and not isinstance(key, str):
        raise TypeError("Canvas element keys must be strings")
    if key is not None and not key:
        raise ValueError("Canvas element keys must not be empty")
    if key is not None:
        require_xml_text(key, "Canvas element key")


def validate_bounds(bounds: Bounds) -> None:
    if bounds.width < pt(0) or bounds.height < pt(0):
        raise ValueError("Canvas element dimensions must be non-negative")


def validate_opacity(value: float) -> None:
    if not isfinite(value) or not 0 <= value <= 1:
        raise ValueError("Opacity must be between zero and one")


def translate_point(point: Point, origin: Point) -> Point:
    return Point(origin.x + point.x, origin.y + point.y)


def translate_bounds(bounds: Bounds, origin: Point) -> Bounds:
    return bounds.translated(origin.x, origin.y)


def point_bounds(start: Point, end: Point) -> Bounds:
    return Bounds.enclosing((start, end))

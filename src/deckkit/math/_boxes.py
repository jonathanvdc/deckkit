"""Local geometry shared by measurement, subexpression queries and drawing."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass

from ..fonts import ResolvedFont
from ..geometry import Bounds
from ..units import Length, pt
from ._font import Glyph
from .expressions import Path


@dataclass(frozen=True)
class Rule:
    x: float
    y: float
    width: float
    height: float


@dataclass(frozen=True)
class Positioned:
    box: Box
    x: float = 0
    y: float = 0

    @property
    def bounds(self) -> Bounds:
        return Bounds(
            pt(self.x),
            pt(self.y - self.box.ascent),
            pt(self.box.width),
            pt(self.box.height),
        )

    def walk(self, path: Path = ()) -> Iterator[tuple[Path, Positioned]]:
        yield path, self
        for i, child in enumerate(self.box.children):
            positioned = Positioned(child.box, self.x + child.x, self.y + child.y)
            yield from positioned.walk((*path, i))


@dataclass(frozen=True)
class Box:
    """Coordinates are points from the left end of the expression's baseline.

    Only expression children are indexed. Delimiters, radicals and fraction
    bars belong to their parent so that paths also address the input tree.
    """

    width: float
    ascent: float
    descent: float
    children: tuple[Positioned, ...] = ()
    glyphs: tuple[Glyph, ...] = ()
    rules: tuple[Rule, ...] = ()
    italic: float = 0

    @property
    def height(self) -> float:
        return self.ascent + self.descent

    def at(self, x: float = 0, y: float = 0) -> Positioned:
        return Positioned(self, x, y)

    @classmethod
    def enclose(cls, width: float, *children: Positioned) -> Box:
        return cls(
            width,
            max(0.0, *(c.box.ascent - c.y for c in children)),
            max(0.0, *(c.y + c.box.descent for c in children)),
            children,
        )


@dataclass(frozen=True)
class MathGeometry:
    font: ResolvedFont
    size: Length
    root: Positioned

"""Local geometry shared by measurement, subexpression queries and drawing."""

from __future__ import annotations

from collections.abc import Iterable, Iterator, Mapping
from dataclasses import dataclass, replace
from functools import cached_property
from types import MappingProxyType

from ..fonts import ResolvedFont
from ..geometry import Bounds
from ..units import Length, pt
from ._font import Glyph, math_font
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

    @cached_property
    def positions(self) -> Mapping[Path, Positioned]:
        return MappingProxyType(dict(self.root.walk()))

    @cached_property
    def glyph_sizes(self) -> tuple[Length, ...]:
        """Actual em sizes, including the font's script and scriptscript scales."""
        upem = int(math_font(self.font).face.upem)
        scales = {g.scale for part in self.positions.values() for g in part.box.glyphs}
        return tuple(pt(round(scale * upem, 10)) for scale in sorted(scales))

    def bounds_for(self, paths: Iterable[Path]) -> Bounds:
        return Bounds.union(self.positions[path].bounds for path in paths)

    def term(self, paths: tuple[Path, ...]) -> Positioned:
        """Reassemble adjacent atoms using their original, context-dependent spacing."""
        first = self.positions[paths[0]]
        if len(paths) == 1:
            return first
        end = self.positions[paths[-1]]
        width = end.x + end.box.width - first.x
        atoms = tuple(self.positions[p] for p in paths)
        box = Box.enclose(
            width, *(a.box.at(a.x - first.x, a.y - first.y) for a in atoms)
        )
        return box.at(first.x, first.y)

    def ink(self) -> Iterator[tuple[Path, Glyph | Rule]]:
        """Yield marks in paint order, relative to the equation's top left."""
        for path, placement in self.positions.items():
            for rule in placement.box.rules:
                yield (
                    path,
                    replace(rule, x=placement.x + rule.x, y=placement.y + rule.y),
                )
            for glyph in placement.box.glyphs:
                yield path, glyph.shifted(placement.x, placement.y)

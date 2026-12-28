"""Measured mathematics in local points, independent of the rendering backend."""

from __future__ import annotations

from collections.abc import Iterable, Iterator, Mapping
from dataclasses import dataclass, replace
from functools import cached_property
from types import MappingProxyType

from ..fonts import ResolvedFont
from ..geometry import Bounds
from ..units import Length, pt
from ._boxes import Box, Positioned, Rule
from ._font import Glyph, math_font
from .comparison import TermReference
from .expressions import MathExpr, Path

__all__ = ["Glyph", "MathGeometry", "Rule", "draw_glyph"]


def draw_glyph(font: ResolvedFont, index: int, pen: object) -> None:
    """Send one outline in font units to a fontTools-compatible pen."""
    math_font(font).draw_glyph_with_pen(index, pen)


@dataclass(frozen=True)
class MathGeometry:
    font: ResolvedFont
    size: Length
    root: Positioned
    expression: MathExpr
    height: Length
    axis_offset: Length

    @property
    def width(self) -> Length:
        return pt(self.root.box.width)

    @property
    def baseline(self) -> Length:
        return pt(self.root.y)

    @property
    def axis(self) -> Length:
        return self.baseline - self.axis_offset

    def project(self, term: TermReference) -> tuple[Bounds, MathGeometry]:
        """Crop to a motion unit without reshaping it out of context."""
        origin = self.term(term.paths)
        box = origin.box
        return origin.bounds, replace(
            self,
            expression=term.expression,
            root=box.at(y=box.ascent),
            height=pt(box.height),
        )

    @cached_property
    def positions(self) -> Mapping[Path, Positioned]:
        return MappingProxyType(dict(self.root.walk()))

    @cached_property
    def glyph_sizes(self) -> tuple[Length, ...]:
        """Actual em sizes, including the font's script and scriptscript scales."""
        return self.sizes_for(((),))

    def sizes_for(self, paths: Iterable[Path]) -> tuple[Length, ...]:
        """Actual glyph sizes in one or more selected subtrees."""
        upem = int(math_font(self.font).face.upem)
        scales = {
            g.scale
            for path in paths
            for _, part in self.positions[path].walk()
            for g in part.box.glyphs
        }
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

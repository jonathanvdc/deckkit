"""A measured equation is one editable graphic, including across builds."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass, replace

from ..fonts import Font
from ..math._boxes import MathGeometry, Rule
from ..math._font import Glyph
from ..math.comparison import TermReference
from ..math.expressions import MathExpr, Path, linear_text
from ..units import pt
from .drawable import Drawable


@dataclass(frozen=True)
class DrawableMath(Drawable):
    expression: MathExpr
    requested_font: Font
    geometry: MathGeometry
    display: bool
    color: str
    colors: tuple[tuple[Path, str], ...] = ()

    def color_at(self, path: Path) -> str:
        # Later edits take precedence, even when a parent was styled last.
        for prefix, color in reversed(self.colors):
            if path[: len(prefix)] == prefix:
                return color
        return self.color

    def ink(self) -> Iterator[tuple[str, Glyph | Rule]]:
        for path, mark in self.geometry.ink():
            yield self.color_at(path), mark

    def appearance(self) -> tuple[tuple[str, tuple[object, ...]], ...]:
        """Expose painted marks in length units for tolerance-aware motion."""
        return tuple((color, _math_mark(mark)) for color, mark in self.ink())

    def parts(
        self, identities: tuple[tuple[TermReference, str], ...]
    ) -> Iterator[DrawableMath]:
        """Project measured subtrees to independent shapes with local coordinates."""
        for term, identity in identities:
            origin = self.geometry.term(term.paths)
            box = origin.box
            if not box.height or not box.width:
                continue
            colors = tuple(
                (relative, color)
                for prefix, color in self.colors
                if (relative := term.relative(prefix)) is not None
            )
            yield replace(
                self,
                identity=f"{self.identity}/{identity}",
                bounds=origin.bounds.translated(self.bounds.x, self.bounds.y),
                expression=term.expression,
                geometry=replace(self.geometry, root=box.at(y=box.ascent)),
                colors=colors,
            )

    @property
    def text(self) -> str:
        return linear_text(self.expression)


def _math_mark(mark: Glyph | Rule) -> tuple[object, ...]:
    """Use the same point tolerance for rebased ink as for whole shapes."""
    if isinstance(mark, Glyph):
        return (mark.index, mark.scale, pt(mark.x), pt(mark.y))
    return (pt(mark.width), pt(mark.height), pt(mark.x), pt(mark.y))

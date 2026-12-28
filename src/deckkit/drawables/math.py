"""A measured equation is one editable graphic, including across builds."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass, replace

from ..fonts import Font
from ..math.comparison import TermReference
from ..math.expressions import MathExpr, Path, linear_text
from ..math.geometry import Glyph, MathGeometry, Rule
from ..units import pt
from .drawable import Drawable, FontUsage


@dataclass(frozen=True)
class DrawableMath(Drawable):
    requested_font: Font
    geometry: MathGeometry
    display: bool
    color: str
    colors: tuple[tuple[Path, str], ...] = ()

    @property
    def expression(self) -> MathExpr:
        return self.geometry.expression

    def color_at(self, path: Path) -> str:
        # Later edits take precedence, even when a parent was styled last.
        for prefix, color in reversed(self.colors):
            if path[: len(prefix)] == prefix:
                return color
        return self.color

    def ink(self) -> Iterator[tuple[str, Glyph | Rule]]:
        for path, mark in self.geometry.ink():
            yield self.color_at(path), mark

    def local_appearance(self) -> dict[str, object]:
        """Semantic names and grouping do not change the painted equation."""
        return {
            "font": self.geometry.font,
            "size": self.geometry.size,
            "display": self.display,
            "ink": tuple((color, _math_mark(mark)) for color, mark in self.ink()),
        }

    def parts(
        self, identities: tuple[tuple[TermReference, str], ...]
    ) -> Iterator[DrawableMath]:
        """Project measured subtrees to independent shapes with local coordinates."""
        for term, identity in identities:
            bounds, geometry = self.geometry.project(term)
            if not bounds.height.points or not bounds.width.points:
                continue
            colors = tuple(
                (relative, color)
                for prefix, color in self.colors
                if (relative := term.relative(prefix)) is not None
            )
            yield replace(
                self,
                identity=f"{self.identity}/{identity}",
                bounds=bounds.translated(self.bounds.x, self.bounds.y),
                geometry=geometry,
                colors=colors,
            )

    @property
    def text(self) -> str:
        return linear_text(self.expression)

    @property
    def accessible_text(self) -> str:
        return self.text

    def font_usage(self) -> tuple[FontUsage, ...]:
        return (
            FontUsage(
                self.requested_font,
                self.geometry.font,
                self.geometry.size,
                self.text,
                "math",
                self.geometry.glyph_sizes,
            ),
        )


def _math_mark(mark: Glyph | Rule) -> tuple[object, ...]:
    """Use the same point tolerance for rebased ink as for whole shapes."""
    if isinstance(mark, Glyph):
        return (mark.index, mark.scale, pt(mark.x), pt(mark.y))
    return (pt(mark.width), pt(mark.height), pt(mark.x), pt(mark.y))

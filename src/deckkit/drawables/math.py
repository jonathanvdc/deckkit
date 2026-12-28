"""A measured equation is one editable graphic, including across builds."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass, replace

from ..fonts import Font
from ..math._boxes import MathGeometry, Rule
from ..math._font import Glyph
from ..math.expressions import MathExpr, Path, linear_text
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

    def parts(self, identities: tuple[tuple[Path, str], ...]) -> Iterator[DrawableMath]:
        """Project measured subtrees to independent shapes with local coordinates."""
        positions = dict(self.geometry.root.walk())
        terms = dict(self.expression.walk())
        for path, identity in identities:
            origin = positions[path]
            box = origin.box
            if not box.height or not box.width:
                continue
            colors = tuple(
                (prefix[len(path) :], color)
                for prefix, color in self.colors
                if prefix[: len(path)] == path or path[: len(prefix)] == prefix
            )
            yield replace(
                self,
                identity=f"{self.identity}/{identity}",
                bounds=origin.bounds.translated(self.bounds.x, self.bounds.y),
                expression=terms[path],
                geometry=replace(self.geometry, root=box.at(y=box.ascent)),
                colors=colors,
            )

    @property
    def text(self) -> str:
        return linear_text(self.expression)

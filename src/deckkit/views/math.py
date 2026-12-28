"""Display and inline mathematical expressions."""

from __future__ import annotations

from dataclasses import dataclass

from typing_extensions import Self

from ..context import Context
from ..drawables import Drawable, DrawableMetadata
from ..drawables.math import DrawableMath
from ..expanded_views import ExpandedMetadata, ExpandedPrimitive, tracked_field
from ..geometry import Bounds
from ..layout import Placement
from ..layout.policies.math import MathLayout
from ..math._boxes import MathGeometry
from ..math.expressions import MathExpr, Named
from ..math.parser import parse_math
from ..math.selection import Match, Selection, resolve
from ..theme import ForegroundColor, MathFont, TextStyle
from .inline import Inline
from .primitive_view import PrimitiveView


@dataclass(frozen=True, init=False)
class Math(PrimitiveView):
    """A single formula, written in mathematical notation or built as a tree."""

    expression: MathExpr
    display: bool
    _anchors: tuple[tuple[str, Match], ...]

    def __init__(self, source: str | MathExpr, *, display: bool = True) -> None:
        expression = parse_math(source) if isinstance(source, str) else source
        if not isinstance(expression, MathExpr):
            raise TypeError("Math requires a string or mathematical expression")
        if not isinstance(display, bool):
            raise TypeError("display must be a boolean")
        names: dict[str, Match] = {}
        for path, item in expression.walk():
            if len(path) > 100:
                raise ValueError("Mathematical expressions may nest at most 100 levels")
            if isinstance(item, Named):
                if item.name in names:
                    raise ValueError(f"Duplicate math term {item.name!r}")
                names[item.name] = (path,)
        object.__setattr__(self, "_anchors", tuple(names.items()))
        object.__setattr__(self, "expression", expression)
        object.__setattr__(self, "display", display)

    def anchor(self, name: str, selection: Selection) -> Self:
        """Export the bounding rectangle of all matches under a local name."""
        return self._anchored(name, resolve(self.expression, selection))

    def _anchored(self, name: str, matches: tuple[Match, ...]) -> Self:
        if not isinstance(name, str) or not name or name in dict(self._anchors):
            raise ValueError(f"Expected a unique nonempty math anchor, got {name!r}")
        paths = tuple(p for match in matches for p in match)
        copy = self._copy()
        object.__setattr__(copy, "_anchors", (*self._anchors, (name, paths)))
        return copy

    def as_inline(self) -> Inline:
        copy = self._copy()
        object.__setattr__(copy, "display", False)
        return Inline(copy)

    def expand(self, context: Context, metadata: ExpandedMetadata) -> ExpandedPrimitive:
        env = context.environment
        layout = MathLayout(
            self.expression,
            env[MathFont],
            env[TextStyle].size,
            self.display,
            self._anchors,
        )
        return _ExpandedMath(metadata, layout, env[ForegroundColor].hex)


@dataclass(frozen=True)
class _ExpandedMath(ExpandedPrimitive):
    layout: MathLayout = tracked_field()
    color: str = tracked_field()

    def make_drawable(
        self,
        placement: Placement,
        bounds: Bounds,
        metadata: DrawableMetadata,
        children: tuple[Drawable, ...],
    ) -> Drawable:
        return DrawableMath(
            self.identity,
            bounds,
            metadata,
            self.layout.expression,
            self.layout.font,
            placement.presentation_data(MathGeometry),
            self.layout.display,
            self.color,
        )

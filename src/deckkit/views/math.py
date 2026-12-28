"""Display and inline mathematical expressions."""

from __future__ import annotations

from dataclasses import dataclass, replace
from urllib.parse import quote

from typing_extensions import Self

from ..context import Context
from ..drawables import Drawable, DrawableGroup, DrawableMetadata, DrawableRectangle
from ..drawables.math import DrawableMath
from ..expanded_views import ExpandedMetadata, ExpandedPrimitive, tracked_field
from ..geometry import Bounds
from ..layout import AxisSet, Placement
from ..layout.policies.math import MathLayout
from ..math._boxes import MathGeometry
from ..math.expressions import MathExpr, Named, Path
from ..math.parser import parse_math
from ..math.selection import Match, Selection, resolve
from ..theme import (
    Color,
    ColorStyle,
    ForegroundColor,
    HighlightColor,
    MathFont,
    TextStyle,
)
from .inline import Inline
from .modifier_views import ReservedSize, SizeReservationSpec
from .primitive_view import PrimitiveView
from .view import Modifier, View


@dataclass(frozen=True)
class _Emphasis:
    matches: tuple[Match, ...]
    foreground: ColorStyle | None
    background: ColorStyle | None
    identity: str


@dataclass(frozen=True, init=False)
class Math(PrimitiveView):
    """A single formula, written in mathematical notation or built as a tree."""

    expression: MathExpr
    display: bool
    _anchors: tuple[tuple[str, Match], ...]
    _styles: tuple[_Emphasis, ...] = ()
    _terms: tuple[tuple[Path, str], ...] | None = None
    _reservation: tuple[SizeReservationSpec, tuple[Modifier, ...]] | None = None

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

    def style(
        self,
        selection: Selection,
        *,
        foreground: ColorStyle | None = None,
        background: ColorStyle | None = None,
        key: str | None = None,
    ) -> Self:
        """Color matching terms without changing measurement or spacing."""
        if foreground is None and background is None:
            raise ValueError("Expected a foreground or background for a math style")
        matches = resolve(self.expression, selection)
        result = self._anchored(key, matches) if key is not None else self._copy()
        identity = (
            "key:" + quote(key, safe="")
            if key is not None
            else f"auto:{len(self._styles)}"
        )
        style = _Emphasis(matches, foreground, background, identity)
        object.__setattr__(result, "_styles", (*self._styles, style))
        return result

    def _focus(self, selection: Selection) -> Self:
        result = self._copy()
        style = _Emphasis(
            resolve(self.expression, selection), None, HighlightColor, "focus"
        )
        object.__setattr__(result, "_styles", (*self._styles, style))
        return result

    def highlight(
        self,
        selection: Selection,
        *,
        background: ColorStyle = HighlightColor,
        foreground: ColorStyle | None = None,
        key: str | None = None,
    ) -> Self:
        """Paint a separate highlight behind each matching expression."""
        return self.style(
            selection, foreground=foreground, background=background, key=key
        )

    def _with_terms(self, terms: tuple[tuple[Path, str], ...]) -> Self:
        result = self._copy()
        object.__setattr__(result, "_terms", terms)
        return result

    def _reserving(self, spec: SizeReservationSpec) -> Self:
        # Only modifiers applied after selection belong to the shared scope.
        result = self._copy(modifiers=())
        object.__setattr__(result, "_reservation", (spec, self._modifiers))
        return result

    def _presentation(self) -> View:
        if self._reservation is None:
            return self
        spec, modifiers = self._reservation
        content = self._copy(modifiers=modifiers)
        object.__setattr__(content, "_reservation", None)
        return ReservedSize(content, spec)._copy(modifiers=self._modifiers)

    def as_inline(self) -> Inline:
        copy = self._copy()
        object.__setattr__(copy, "display", False)
        if self._reservation is not None:
            spec, modifiers = self._reservation
            peers = tuple(
                peer.as_inline().view if isinstance(peer, Math) else peer
                for peer in spec.references
            )
            object.__setattr__(
                copy,
                "_reservation",
                (
                    replace(
                        spec,
                        references=peers,
                        vertical_alignment="first_baseline"
                        if AxisSet.of(spec.axes).height
                        else None,
                    ),
                    modifiers,
                ),
            )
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

        def color(style: ColorStyle) -> str:
            return (style if isinstance(style, Color) else env[style]).hex

        colors = tuple(
            (path, color(style.foreground))
            for style in self._styles
            if style.foreground is not None
            for match in style.matches
            for path in match
        )
        backgrounds = tuple(
            (f"{style.identity}:{i}", match, color(style.background))
            for style in self._styles
            if style.background is not None
            for i, match in enumerate(style.matches)
        )
        return _ExpandedMath(
            metadata, layout, env[ForegroundColor].hex, colors, backgrounds, self._terms
        )


@dataclass(frozen=True)
class _ExpandedMath(ExpandedPrimitive):
    layout: MathLayout = tracked_field()
    color: str = tracked_field()
    colors: tuple[tuple[Path, str], ...] = tracked_field()
    backgrounds: tuple[tuple[str, Match, str], ...] = tracked_field()

    terms: tuple[tuple[Path, str], ...] | None = tracked_field()

    def make_drawable(
        self,
        placement: Placement,
        bounds: Bounds,
        metadata: DrawableMetadata,
        children: tuple[Drawable, ...],
    ) -> Drawable:
        geometry = placement.presentation_data(MathGeometry)
        layers: list[Drawable] = []
        paint = metadata.for_part()
        if self.backgrounds:
            placements = dict(geometry.root.walk())
            for identity, match, color in self.backgrounds:
                local = Bounds.union(placements[path].bounds for path in match)
                rect = local.translated(bounds.x, bounds.y)
                layers.append(
                    DrawableRectangle(
                        f"{self.identity}/highlight:{identity}",
                        rect,
                        paint,
                        rect,
                        color,
                    )
                )

        equation = DrawableMath(
            f"{self.identity}/equation",
            bounds,
            paint,
            self.layout.expression,
            self.layout.font,
            geometry,
            self.layout.display,
            self.color,
            self.colors,
        )
        if self.terms is None:
            layers.append(equation)
        else:
            layers.extend(equation.parts(self.terms))
        return DrawableGroup(self.identity, bounds, metadata, tuple(layers))

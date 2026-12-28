"""Display and inline mathematical expressions."""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from urllib.parse import quote

from typing_extensions import Self

from ..context import Context
from ..drawables import Drawable, DrawableGroup, DrawableMetadata
from ..drawables.math import DrawableMath
from ..expanded_views import ExpandedMetadata, ExpandedPrimitive, tracked_field
from ..geometry import Bounds
from ..layout import LayoutResult, LocalAnchor, Placement
from ..layout.policies.math import MathDecisions, MathLayout
from ..math.comparison import TermReference
from ..math.expressions import MathExpr, Path, term_paths
from ..math.parser import parse_math
from ..math.selection import Match, Selection, resolve
from ..theme import (
    Color,
    ColorStyle,
    ForegroundColor,
    HighlightColor,
    MathFont,
    TextStyle,
    _validate_colors,
)
from ..units import Length, pt, require_length
from ._versioned import VersionedView
from .decorations import DecoratedContent, Highlight, Outline, _Decoration
from .inline import Inline
from .primitive_view import PrimitiveView
from .view import View


@dataclass(frozen=True)
class _Emphasis:
    matches: tuple[Match, ...]
    foreground: ColorStyle | None
    decoration: Highlight | Outline | View | None
    identity: str | None


@dataclass(frozen=True)
class _TermRegion:
    match: Match

    def __call__(self, result: LayoutResult) -> LocalAnchor:
        decisions = result.decisions
        assert isinstance(decisions, MathDecisions) and decisions.equation is not None
        return LocalAnchor(decisions.equation.bounds_for(self.match))


class _DecoratedFormula(DecoratedContent):
    _preserves_content_slot = True


@dataclass(frozen=True, init=False)
class Math(VersionedView):
    """A single formula, written in mathematical notation or built as a tree."""

    expression: MathExpr
    display: bool
    _anchors: tuple[tuple[str, Match], ...]
    _styles: tuple[_Emphasis, ...] = ()
    _terms: tuple[tuple[TermReference, str], ...] | None = None

    def __init__(self, source: str | MathExpr, *, display: bool = True) -> None:
        expression = parse_math(source) if isinstance(source, str) else source
        if not isinstance(expression, MathExpr):
            raise TypeError("Math requires a string or mathematical expression")
        if not isinstance(display, bool):
            raise TypeError("display must be a boolean")
        anchors = tuple(
            (name, (path,)) for name, path in term_paths(expression).items()
        )
        object.__setattr__(self, "_anchors", anchors)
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
        padding: Length = pt(0),
        key: str | None = None,
    ) -> Self:
        """Color matching terms without changing measurement or spacing."""
        if foreground is None and background is None:
            raise ValueError("Expected a foreground or background for a math style")
        _validate_colors(foreground, background)
        require_length(padding)
        if padding < pt(0) or (padding.points and background is None):
            raise ValueError(
                "Math padding must be nonnegative and requires a background"
            )
        decoration = Highlight(background, padding) if background is not None else None
        return self._emphasize(selection, foreground, decoration, key)

    def decorate(
        self,
        selection: Selection,
        decoration: Highlight | Outline | View,
        *,
        key: str | None = None,
    ) -> Self:
        """Place a decoration at each match without affecting the equation's metrics."""
        if not isinstance(decoration, (Highlight, Outline, View)):
            raise TypeError("Expected a Highlight, Outline or View")
        return self._emphasize(selection, None, decoration, key)

    def _emphasize(
        self,
        selection: Selection,
        foreground: ColorStyle | None,
        decoration: Highlight | Outline | View | None,
        key: str | None,
        *,
        identity: str | None = None,
    ) -> Self:
        matches = resolve(self.expression, selection)
        result = self._anchored(key, matches) if key is not None else self._copy()
        if key is not None:
            identity = "key:" + quote(key, safe="")
        style = _Emphasis(matches, foreground, decoration, identity)
        object.__setattr__(result, "_styles", (*self._styles, style))
        return result

    def _focus(self, selection: Selection) -> Self:
        return self._emphasize(selection, None, Highlight(), None, identity="focus")

    def highlight(
        self,
        selection: Selection,
        *,
        background: ColorStyle = HighlightColor,
        foreground: ColorStyle | None = None,
        padding: Length = pt(0),
        key: str | None = None,
    ) -> Self:
        """Paint a separate highlight behind each matching expression."""
        return self.style(
            selection,
            foreground=foreground,
            background=background,
            padding=padding,
            key=key,
        )

    def _with_terms(self, terms: tuple[tuple[TermReference, str], ...]) -> Self:
        result = self._copy()
        object.__setattr__(result, "_terms", terms)
        return result

    def body(self, context: Context) -> View:
        content = _Formula(
            self.expression, self.display, self._anchors, self._styles, self._terms
        )
        decorations = self._decorations()
        primary: View = (
            _DecoratedFormula(content, decorations) if decorations else content
        )
        return self._version_body(primary)

    def _decorations(self) -> tuple[_Decoration, ...]:
        # Count each named target independently so edits to other terms
        # cannot change the identity of a surviving decoration.
        names = {
            paths: "anchor:" + quote(name, safe="")
            for name, paths in reversed(self._anchors)
        }
        counts: Counter[str] = Counter()
        layers = []
        for style in self._styles:
            if style.decoration is None:
                continue
            for match in style.matches:
                name = style.identity or names.get(match, "auto")
                identity = f"{name}:{counts[name]}"
                counts[name] += 1
                layers.append(
                    _Decoration.make(
                        identity, style.decoration, region=_TermRegion(match)
                    )
                )
        return tuple(layers)

    def as_inline(self, *, key: str | None = None) -> Inline:
        """Use compact typesetting and optionally name the slot in its paragraph."""
        copy = self._inline_peers(
            lambda peer: peer.as_inline().view if isinstance(peer, Math) else peer
        )
        object.__setattr__(copy, "display", False)
        return Inline(copy, key=key)


@dataclass(frozen=True)
class _Formula(PrimitiveView):
    expression: MathExpr
    display: bool
    anchors: tuple[tuple[str, Match], ...]
    styles: tuple[_Emphasis, ...]
    terms: tuple[tuple[TermReference, str], ...] | None

    def expand(self, context: Context, metadata: ExpandedMetadata) -> ExpandedPrimitive:
        env = context.environment
        layout = MathLayout(
            self.expression,
            env[MathFont],
            env[TextStyle].size,
            self.display,
            self.anchors,
        )

        def color(style: ColorStyle) -> str:
            return (style if isinstance(style, Color) else env[style]).hex

        colors = tuple(
            (path, color(style.foreground))
            for style in self.styles
            if style.foreground is not None
            for match in style.matches
            for path in match
        )
        return _ExpandedMath(
            metadata,
            layout,
            env[ForegroundColor].hex,
            colors,
            self.terms,
        )


@dataclass(frozen=True)
class _ExpandedMath(ExpandedPrimitive):
    layout: MathLayout = tracked_field()
    color: str = tracked_field()
    colors: tuple[tuple[Path, str], ...] = tracked_field()

    terms: tuple[tuple[TermReference, str], ...] | None = tracked_field()

    def make_drawable(
        self,
        placement: Placement,
        bounds: Bounds,
        metadata: DrawableMetadata,
        children: tuple[Drawable, ...],
    ) -> Drawable:
        decisions = placement.result.decisions
        assert isinstance(decisions, MathDecisions) and decisions.equation is not None
        geometry = decisions.equation
        layers: list[Drawable] = []
        paint = metadata.for_part()
        equation = DrawableMath(
            f"{self.identity}/equation",
            bounds,
            paint,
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

"""Display and inline mathematical expressions."""

from __future__ import annotations

from collections import Counter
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
from .composite_view import CompositeView
from .inline import Inline
from .modifier_views import ReservedSize, SizeReservationSpec
from .primitive_view import PrimitiveView
from .view import Modifier, View


@dataclass(frozen=True)
class _Emphasis:
    matches: tuple[Match, ...]
    foreground: ColorStyle | None
    background: ColorStyle | None
    identity: str | None
    padding: Length = pt(0)


@dataclass(frozen=True)
class _Highlight:
    identity: str
    match: Match
    color: str
    padding: Length


@dataclass(frozen=True, init=False)
class Math(CompositeView):
    """A single formula, written in mathematical notation or built as a tree."""

    expression: MathExpr
    display: bool
    _anchors: tuple[tuple[str, Match], ...]
    _styles: tuple[_Emphasis, ...] = ()
    _terms: tuple[tuple[TermReference, str], ...] | None = None
    _version_overrides: tuple[Modifier, ...] = ()
    _reservation: SizeReservationSpec | None = None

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
        matches = resolve(self.expression, selection)
        result = self._anchored(key, matches) if key is not None else self._copy()
        identity = "key:" + quote(key, safe="") if key is not None else None
        style = _Emphasis(matches, foreground, background, identity, padding)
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
        # Per-version measurements keep their own font and guide overrides.
        # Keys, tags and actions belong to the one authored expression.
        local = ("tokens", "alignment_guide")
        result = self._copy(
            modifiers=tuple(m for m in self._modifiers if m[0] not in local)
        )
        overrides = tuple(m for m in self._modifiers if m[0] in local)
        object.__setattr__(
            result, "_version_overrides", (*overrides, *self._version_overrides)
        )
        object.__setattr__(result, "_terms", terms)
        return result

    def _reserving(self, spec: SizeReservationSpec) -> Self:
        result = self._copy()
        object.__setattr__(result, "_reservation", spec)
        return result

    def body(self, context: Context) -> View:
        content = _Formula(
            self.expression, self.display, self._anchors, self._styles, self._terms
        )
        if self._version_overrides:
            content = content._copy(modifiers=self._version_overrides)
        if self._reservation is None:
            return content
        return ReservedSize(content, self._reservation)

    def as_inline(self, *, key: str | None = None) -> Inline:
        """Use compact typesetting and optionally name the slot in its paragraph."""
        copy = self._copy()
        object.__setattr__(copy, "display", False)
        spec = self._reservation
        if spec is not None:
            peers = tuple(
                peer.as_inline().view if isinstance(peer, Math) else peer
                for peer in spec.references
            )
            object.__setattr__(
                copy,
                "_reservation",
                replace(
                    spec,
                    references=peers,
                    vertical_alignment=spec.vertical_alignment or "first_baseline"
                    if AxisSet.of(spec.axes).height
                    else None,
                ),
            )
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
        # Prefer a term's intrinsic name over a later alias. Number repeated
        # paints locally, so edits to other terms cannot steal their identity.
        names = {
            paths: "anchor:" + quote(name, safe="")
            for name, paths in reversed(self.anchors)
        }
        counts: Counter[str] = Counter()
        backgrounds = []
        for style in self.styles:
            if style.background is None:
                continue
            for match in style.matches:
                name = style.identity or names.get(match, "auto")
                identity = f"{name}:{counts[name]}"
                counts[name] += 1
                backgrounds.append(
                    _Highlight(identity, match, color(style.background), style.padding)
                )
        return _ExpandedMath(
            metadata,
            layout,
            env[ForegroundColor].hex,
            colors,
            tuple(backgrounds),
            self.terms,
        )


@dataclass(frozen=True)
class _ExpandedMath(ExpandedPrimitive):
    layout: MathLayout = tracked_field()
    color: str = tracked_field()
    colors: tuple[tuple[Path, str], ...] = tracked_field()
    backgrounds: tuple[_Highlight, ...] = tracked_field()

    terms: tuple[tuple[TermReference, str], ...] | None = tracked_field()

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
        for band in self.backgrounds:
            local = geometry.bounds_for(band.match).expanded(band.padding)
            rect = local.translated(bounds.x, bounds.y)
            layers.append(
                DrawableRectangle(
                    f"{self.identity}/highlight:{band.identity}",
                    rect,
                    paint,
                    rect,
                    band.color,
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

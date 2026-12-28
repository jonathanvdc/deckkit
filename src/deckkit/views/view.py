"""Backend-independent author values. Modifier order is significant."""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from copy import copy
from dataclasses import dataclass, replace
from types import MappingProxyType
from typing import TYPE_CHECKING, Any, ClassVar, Literal, TypeVar, Union, overload

from typing_extensions import Self

from .._tags import tag_set
from .._xml import require_xml_text
from ..animation import Animation, Transition
from ..effects import Shadow, ShadowStyle
from ..theme import (
    ColorStyle,
    ForegroundColor,
    TextStyle,
    Typography,
    _resolve_face,
)
from ..tokens import (
    DesignToken,
    TokenAssignment,
    TokenOverrides,
    TokenResolver,
    _assignments,
)
from ..units import Length, pt

if TYPE_CHECKING:
    from ..fonts import Font
    from ..geometry import RelativePoint
    from ..layout import (
        Axes,
        LayoutResult,
        LayoutValueKey,
        LayoutValues,
        SharedWidthGroup,
        VerticalAlignment,
        VerticalAlignmentName,
    )
    from ..layout.specifications import EdgeInsets, EdgeSet, FrameMaximum
    from ..structure import SlideLink
    from ..variables import Occurrence

T = TypeVar("T")


# Tagged tuples preserve the relationship between modifier names and payloads.
Modifier = Union[
    tuple[Literal["key"], str],
    tuple[Literal["tags"], frozenset[str]],
    tuple[Literal["link"], "SlideLink"],
    tuple[Literal["animation"], Animation],
    tuple[Literal["transition"], Transition],
    tuple[Literal["tokens"], Mapping[DesignToken[Any], TokenAssignment[Any]]],
    tuple[Literal["layout_preference"], "LayoutValues"],
    tuple[Literal["boundary"], bool],
    tuple[Literal["hidden"], bool],
    tuple[Literal["opacity"], float],
    tuple[Literal["shadow"], ShadowStyle],
    tuple[Literal["grouped"], bool],
    tuple[Literal["name"], str],
    tuple[Literal["variable_occurrence"], "Occurrence[Any]"],
    tuple[
        Literal["alignment_guide"],
        tuple["VerticalAlignment", Callable[["LayoutResult"], Length]],
    ],
]


def _as_view(value: str | View, slot: str) -> View:
    """Normalize display strings at the authoring boundary, before expansion."""
    if isinstance(value, View):
        return value
    if isinstance(value, str):
        from .text import Text

        return Text(value)
    raise TypeError(f"{slot} must be a string or a View, got {type(value).__name__}")


def _or_default(value: T | None, default: T) -> T:
    return default if value is None else value


@dataclass(frozen=True)
class _FontChanges(TokenAssignment[Typography]):
    """Comparable across builds, even when a component recreates its body."""

    role: DesignToken[Typography]
    style: DesignToken[Typography] | Typography | None = None
    family: str | None = None
    face: Font | DesignToken[Font] | None = None
    weight: Literal["regular", "bold"] | int | None = None
    italic: bool | None = None
    size: Length | None = None
    line_spacing: float | None = None
    line_height: Length | None = None
    fallback_fonts: tuple[Font, ...] | None = None

    def resolve(self, values: TokenResolver) -> Typography:
        if self.style is None:
            base = values.inherited(self.role)
        elif isinstance(self.style, DesignToken):
            base = values[self.style]
        else:
            base = self.style
        if not isinstance(base, Typography):
            raise TypeError(
                f"Role {self.role.name!r} requires Typography. Use face= for a Font"
            )
        font = _resolve_face(
            base.font,
            values,
            face=self.face,
            family=self.family,
            weight=self.weight,
            italic=self.italic,
        )
        if font is base.font and all(
            value is None
            for value in (
                self.size,
                self.line_spacing,
                self.line_height,
                self.fallback_fonts,
            )
        ):
            return base
        return replace(
            base,
            font=font,
            size=_or_default(self.size, base.size),
            line_spacing=_or_default(self.line_spacing, base.line_spacing),
            line_height=_or_default(self.line_height, base.line_height),
            fallback_fonts=_or_default(self.fallback_fonts, base.fallback_fonts),
        )


class View:
    default_font_role: ClassVar[DesignToken[Typography]] = TextStyle
    _modifiers: tuple[Modifier, ...] = ()

    def _copy(self, *, modifiers: tuple[Modifier, ...] | None = None) -> Self:
        # Slotted dataclass subclasses may copy only their declared fields.
        result = copy(self)
        object.__setattr__(
            result, "_modifiers", self._modifiers if modifiers is None else modifiers
        )
        return result

    def _with(self, modifier: Modifier, *, prepend: bool = False) -> Self:
        modifiers = (
            (modifier, *self._modifiers) if prepend else (*self._modifiers, modifier)
        )
        return self._copy(modifiers=modifiers)

    def tag(self, name: str, *others: str) -> Self:
        """Add semantic tags to this placement for inspection and checks."""
        return self._with(("tags", tag_set((name, *others))))

    def key(self, value: str | int) -> Self:
        return self._with(("key", str(value)))

    @overload
    def link_to(
        self, slide: str, *, tooltip: str | None = None, optional: bool = False
    ) -> Self: ...
    @overload
    def link_to(
        self, *, section: str, tooltip: str | None = None, optional: bool = False
    ) -> Self: ...

    def link_to(
        self,
        slide: str | None = None,
        *,
        section: str | None = None,
        tooltip: str | None = None,
        optional: bool = False,
    ) -> Self:
        """Make the visible contents jump to a slide or section by key."""
        from ..structure import SlideLink

        return self._with(("link", SlideLink(slide, section, tooltip, optional)))

    def with_token(
        self, token: DesignToken[T], assignment: T | TokenAssignment[T]
    ) -> Self:
        """Override one token with a value or a computed assignment."""
        return self.with_tokens({token: assignment})

    def with_tokens(self, overrides: TokenOverrides) -> Self:
        """Override a group of design tokens for this subtree."""
        return self._with(("tokens", MappingProxyType(_assignments(overrides))))

    def with_defaults(self, defaults: TokenOverrides) -> Self:
        """Supply an outer token scope, preserving the view's own overrides."""
        return self._with(
            ("tokens", MappingProxyType(_assignments(defaults))), prepend=True
        )

    def defaults(
        self,
        *,
        font: DesignToken[Typography] | Typography | None = None,
        foreground: ColorStyle | None = None,
    ) -> Self:
        """Provide inherited text styles for content supplied to a component."""
        values: dict[DesignToken[Any], object] = {}
        if font is not None:
            values[TextStyle] = (
                TextStyle.alias(font) if isinstance(font, DesignToken) else font
            )
        if foreground is not None:
            values[ForegroundColor] = (
                ForegroundColor.alias(foreground)
                if isinstance(foreground, DesignToken)
                else foreground
            )
        return self.with_defaults(values) if values else self

    def font(
        self,
        style: DesignToken[Typography] | Typography | None = None,
        *,
        for_role: DesignToken[Typography] | None = None,
        family: str | None = None,
        face: Font | DesignToken[Font] | None = None,
        weight: Literal["regular", "bold"] | int | None = None,
        italic: bool | None = None,
        size: Length | None = None,
        line_spacing: float | None = None,
        line_height: Length | None = None,
        fallback_fonts: tuple[Font, ...] | None = None,
    ) -> Self:
        """Choose a typography role or value, then adjust only the named fields.

        Without a base style, derive from the typography in the active scope.
        Target this view’s default_font_role unless for_role is specified.
        Use face to select a complete Font, or family to retain weight and italic.
        """
        if family is not None and face is not None:
            raise TypeError("Specify either family or face")
        if for_role is None:
            for_role = self.default_font_role
        if not isinstance(for_role, DesignToken):
            raise TypeError("for_role requires a typography design token")
        changes = _FontChanges(
            role=for_role,
            style=None if style is for_role else style,
            family=family,
            face=face,
            weight=weight,
            italic=italic,
            size=size,
            line_spacing=line_spacing,
            line_height=line_height,
            fallback_fonts=fallback_fonts,
        )
        if changes != _FontChanges(for_role):
            return self.with_token(for_role, changes)
        if style is None:
            raise TypeError("font() requires a style or at least one typography field")
        return self

    def foreground_style(self, style: ColorStyle) -> Self:
        return self.with_token(
            ForegroundColor,
            ForegroundColor.alias(style) if isinstance(style, DesignToken) else style,
        )

    def alignment_guide(
        self,
        alignment: VerticalAlignmentName | VerticalAlignment,
        compute: Callable[[LayoutResult], Length],
    ) -> Self:
        """Set a vertical guide relative to the top of this view's measured box."""
        from ..layout import resolve_vertical_alignment

        return self._with(
            ("alignment_guide", (resolve_vertical_alignment(alignment), compute))
        )

    @property
    def _layout_hidden(self) -> bool:
        return any(m[0] == "hidden" and m[1] for m in self._modifiers)

    def padding(
        self, amount: Length | EdgeInsets = pt(16), *, edges: EdgeSet | None = None
    ) -> View:
        from .modifier_views import Padding

        return Padding(self, amount, edges)

    def rotation(self, degrees: float) -> View:
        """Rotate clockwise about the measured center, reserving the rotated bounds."""
        from .modifier_views import Rotation

        return Rotation(self, degrees)

    def frame(
        self,
        *,
        width: Length | None = None,
        height: Length | None = None,
        min_width: Length | None = None,
        ideal_width: Length | None = None,
        max_width: FrameMaximum | None = None,
        min_height: Length | None = None,
        ideal_height: Length | None = None,
        max_height: FrameMaximum | None = None,
        alignment: RelativePoint | None = None,
    ) -> View:
        from ..geometry import RelativePoint
        from ..layout.specifications import FrameSpec
        from .modifier_views import Frame

        return Frame(
            self,
            FrameSpec(
                width,
                height,
                min_width,
                ideal_width,
                max_width,
                min_height,
                ideal_height,
                max_height,
                RelativePoint.center if alignment is None else alignment,
            ),
        )

    def shared_width(
        self,
        group: SharedWidthGroup,
        *,
        alignment: Literal["leading", "center", "trailing"] = "center",
    ) -> View:
        """Share the widest intrinsic allocation across a group in one layout pass."""
        from ..layout.policies import SharedWidthLayout
        from .modifier_views import SharedWidthFrame

        return SharedWidthFrame(self, SharedWidthLayout(group, alignment))

    def fit_font(
        self,
        sizes: Sequence[Length] | None = None,
        *,
        minimum: Length | None = None,
        maximum: Length | None = None,
        step: Length | None = None,
        axes: Axes = "both",
    ) -> View:
        """Join the nearest FontSizeGroup, or supply sizes to fit independently."""
        from .modifier_views import FontParticipant, FontSizeGroup

        participant = FontParticipant(self)
        if all(v is None for v in (minimum, maximum, step, sizes)):
            from ..layout import AxisSet

            if AxisSet.of(axes) != AxisSet(True, True):
                raise ValueError("Set axes on the enclosing FontSizeGroup")
            return participant
        return FontSizeGroup(
            participant,
            minimum=minimum,
            maximum=maximum,
            step=step,
            sizes=sizes,
            axes=axes,
        )

    def reserve_size(
        self,
        *references: str | View,
        axes: Axes = "both",
        alignment: RelativePoint | None = None,
    ) -> View:
        """Reserve at least the measured width, height or both of other views."""
        from ..geometry import RelativePoint
        from .modifier_views import ReservedSize, SizeReservationSpec

        if not references:
            raise ValueError("reserve_size requires at least one reference")
        spec = SizeReservationSpec(
            tuple(_as_view(v, "Size reference") for v in references),
            axes,
            RelativePoint.center if alignment is None else alignment,
        )
        return ReservedSize(self, spec)

    def layout_preference(self, key: LayoutValueKey[T], value: T) -> Self:
        """Provide an immutable value to the parent before measurement."""
        from ..layout import LayoutValues

        return self._with(("layout_preference", LayoutValues().with_value(key, value)))

    def flex(self, weight: float = 1) -> Self:
        from ..layout.policies import FlexWeight

        return self.layout_preference(FlexWeight, weight)

    def hidden(self, *, when: bool = True) -> Self:
        """Keep this view in layout while hiding its rendered content."""
        if not isinstance(when, bool):
            raise TypeError("hidden() requires a boolean condition")
        return self._with(("hidden", True)) if when else self

    def opacity(self, amount: float) -> Self:
        """Multiply the opacity of the fills, strokes, text, and images in this view."""
        from ..paint import validate_opacity

        validate_opacity(amount)
        return self._with(("opacity", float(amount)))

    def shadow(self, style: ShadowStyle) -> Self:
        """Cast a shadow from this view's painted content."""
        if not isinstance(style, (Shadow, DesignToken)):
            raise TypeError("shadow() requires a Shadow or a shadow token")
        return self._with(("shadow", style))

    def named(self, name: str) -> Self:
        """Label this object for editing without changing its identity."""
        if not isinstance(name, str) or not name.strip():
            raise ValueError("An object name must be a nonempty string")
        require_xml_text(name, "An object name")
        return self._with(("name", name))

    def grouped(self, name: str | None = None) -> Self:
        """Preserve this view's painted children as a named, editable group."""
        view = self.named(name) if name is not None else self
        return view._with(("grouped", True))

    def background(
        self, decoration: str | View, *, alignment: RelativePoint | None = None
    ) -> View:
        """Draw a view behind this view, using this view's measured size."""
        from .modifier_views import Layered

        return Layered(self, decoration, alignment=alignment, in_front=False)

    def overlay(
        self, decoration: str | View, *, alignment: RelativePoint | None = None
    ) -> View:
        """Draw a view in front of this view, using this view's measured size."""
        from .modifier_views import Layered

        return Layered(self, decoration, alignment=alignment, in_front=True)

    def offset(self, *, x: Length = pt(0), y: Length = pt(0)) -> View:
        """Shift the rendered content while keeping its original layout size."""
        from .modifier_views import Placed

        return Placed(self, x, y, anchor=None)

    def position(
        self,
        *,
        x: Length = pt(0),
        y: Length = pt(0),
        anchor: RelativePoint | None = None,
    ) -> View:
        """Place this view's anchor at a point in the allocated region."""
        from ..geometry import RelativePoint
        from .modifier_views import Placed

        return Placed(
            self, x, y, anchor=RelativePoint.center if anchor is None else anchor
        )

    def animation(self, animation: Animation) -> Self:
        if not isinstance(animation, Animation):
            raise TypeError("animation() requires an Animation value")
        return self._with(("animation", animation))

    def transition(self, transition: Transition) -> Self:
        if not isinstance(transition, Transition):
            raise TypeError("transition() requires a Transition value")
        return self._with(("transition", transition))

    def animation_boundary(self) -> Self:
        return self._with(("boundary", True))

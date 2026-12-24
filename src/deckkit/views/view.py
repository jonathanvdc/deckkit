"""Backend-independent author values. Modifier order is significant."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from copy import copy
from types import MappingProxyType
from typing import TYPE_CHECKING, Any, Literal, TypeVar, Union

from typing_extensions import Self

from ..animation import Animation, Transition
from ..effects import Shadow, ShadowStyle
from ..theme import (
    ColorStyle,
    ForegroundColor,
    TextStyle,
    Typography,
)
from ..tokens import DesignToken, TokenAssignment
from ..units import Length, pt

if TYPE_CHECKING:
    from ..geometry import RelativePoint
    from ..layout import LayoutPlan, VerticalAlignment, VerticalAlignmentName
    from ..variables import Occurrence
    from .modifier_views import EdgeInsets, EdgeSet, FrameMaximum

T = TypeVar("T")

# Tagged tuples preserve the relationship between modifier names and payloads.
Modifier = Union[
    tuple[Literal["key"], str],
    tuple[Literal["animation"], Animation],
    tuple[Literal["transition"], Transition],
    tuple[Literal["tokens"], Mapping[DesignToken[Any], TokenAssignment[Any]]],
    tuple[Literal["flex"], float],
    tuple[Literal["boundary"], bool],
    tuple[Literal["hidden"], bool],
    tuple[Literal["opacity"], float],
    tuple[Literal["shadow"], ShadowStyle],
    tuple[Literal["grouped"], bool],
    tuple[Literal["variable_occurrence"], "Occurrence[Any]"],
    tuple[
        Literal["alignment_guide"],
        tuple["VerticalAlignment", Callable[["LayoutPlan"], Length]],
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


class View:
    _modifiers: tuple[Modifier, ...] = ()

    def _with(self, modifier: Modifier) -> Self:
        result = copy(self)
        object.__setattr__(result, "_modifiers", self._modifiers + (modifier,))
        return result

    def key(self, value: str | int) -> Self:
        return self._with(("key", str(value)))

    def with_token(self, token: DesignToken[T], assignment: TokenAssignment[T]) -> Self:
        """Override one design token for this view subtree."""
        return self.with_tokens({token: assignment})

    def with_tokens(
        self, overrides: Mapping[DesignToken[Any], TokenAssignment[Any]]
    ) -> Self:
        """Create a scoped group of design-token overrides."""
        if not all(isinstance(token, DesignToken) for token in overrides):
            raise TypeError("Token override keys must be DesignToken instances")
        return self._with(("tokens", MappingProxyType(dict(overrides))))

    def font(self, style: DesignToken[Typography] | Typography) -> Self:
        override = (
            TextStyle.alias(style)
            if isinstance(style, DesignToken)
            else TextStyle.set(style)
        )
        return self.with_token(TextStyle, override)

    def foreground_style(self, style: ColorStyle) -> Self:
        override = (
            ForegroundColor.alias(style)
            if isinstance(style, DesignToken)
            else ForegroundColor.set(style)
        )
        return self.with_token(ForegroundColor, override)

    def alignment_guide(
        self,
        alignment: VerticalAlignmentName | VerticalAlignment,
        compute: Callable[[LayoutPlan], Length],
    ) -> Self:
        """Set a vertical guide relative to the top of this view's measured box."""
        from ..layout import resolve_vertical_alignment

        return self._with(
            ("alignment_guide", (resolve_vertical_alignment(alignment), compute))
        )

    @property
    def _layout_flex(self) -> float:
        return next((m[1] for m in reversed(self._modifiers) if m[0] == "flex"), 0.0)

    @property
    def _layout_flex_minimum(self) -> tuple[Length, Length] | None:
        return None

    @property
    def _layout_stretches_cross_axis(self) -> bool:
        """Request a stack's resolved cross size independently of the main size."""
        return False

    def padding(
        self, amount: Length | EdgeInsets = pt(16), *, edges: EdgeSet | None = None
    ) -> View:
        from .modifier_views import Padding

        return Padding(self, amount, edges)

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
        from .modifier_views import Frame, FrameSpec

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

    def flex(self, weight: float = 1) -> Self:
        if weight <= 0:
            raise ValueError("Flex weight must be positive")
        return self._with(("flex", float(weight)))

    def hidden(self, *, when: bool = True) -> Self:
        """Keep this view in layout while hiding its rendered content."""
        if not isinstance(when, bool):
            raise TypeError("hidden() requires a boolean condition")
        return self._with(("hidden", True)) if when else self

    def opacity(self, amount: float) -> Self:
        """Multiply the opacity of the fills, strokes, text, and images in this view."""
        from ..canvas._geometry import validate_opacity

        validate_opacity(amount)
        return self._with(("opacity", float(amount)))

    def shadow(self, style: ShadowStyle) -> Self:
        """Cast a shadow from this view's painted content."""
        if not isinstance(style, (Shadow, DesignToken)):
            raise TypeError("shadow() requires a Shadow or a shadow token")
        return self._with(("shadow", style))

    def grouped(self) -> Self:
        """Preserve this view's painted children as an editable export group."""
        return self._with(("grouped", True))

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

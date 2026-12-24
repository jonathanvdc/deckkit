"""A semantic container for grouped content on a surface."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import overload

from typing_extensions import Self

from ...canvas import Stroke
from ...context import Context
from ...effects import ShadowStyle
from ...geometry import RelativePoint
from ...theme import (
    Color,
    PrimaryColor,
    RadiusScale,
    SpacingUnit,
    SurfaceColor,
)
from ...tokens import DesignToken, TokenResolver
from ...units import Length
from ..modifier_views import EdgeInsets, unbounded
from ..rectangle import Rectangle
from ..view import View, _as_view
from ..zstack import ZStack
from .semantic_view import StyledSemanticView


@dataclass(frozen=True, init=False)
class Card(StyledSemanticView["Card.Style"]):
    """Place arbitrary content at the top-left edge of a padded surface."""

    @dataclass(frozen=True)
    class SurfaceStyle:
        """Appearance passed to a custom surface factory."""

        background: Color
        corner_radius: Length
        stroke: Stroke | None
        shadow: ShadowStyle | None

    @dataclass(frozen=True)
    class Style:
        """Card layout and appearance, with an optional custom surface."""

        background: Color
        foreground: Color
        padding: Length | EdgeInsets
        corner_radius: Length
        alignment: RelativePoint = RelativePoint.top_left
        stroke: Stroke | None = None
        shadow: ShadowStyle | None = None
        surface: Callable[[Card.SurfaceStyle], View] | None = None

        def __post_init__(self) -> None:
            if self.surface is not None and not callable(self.surface):
                raise TypeError("Card.Style.surface must be callable or None")

    @staticmethod
    def _default_style(values: TokenResolver) -> Style:
        return Card.Style(
            values[SurfaceColor],
            values[PrimaryColor],
            values[SpacingUnit] * 5,
            values[SpacingUnit] * (3 * values[RadiusScale]),
        )

    style_token = DesignToken[Style](
        "component.card", lambda values: Card._default_style(values), value_type=Style
    )

    content: View

    # The base method accepts fields from any style dataclass.
    @overload  # type: ignore[override]
    def style(self, style: Card.Style, /) -> Self: ...

    @overload
    def style(
        self,
        *,
        background: Color = ...,
        foreground: Color = ...,
        padding: Length | EdgeInsets = ...,
        corner_radius: Length = ...,
        alignment: RelativePoint = ...,
        stroke: Stroke | None = ...,
        shadow: ShadowStyle | None = ...,
        surface: Callable[[Card.SurfaceStyle], View] | None = ...,
    ) -> Self: ...

    def style(self, *styles: Card.Style, **changes: object) -> Self:
        """Replace the whole style or override specific card fields."""
        return super().style(*styles, **changes)

    def __init__(self, content: str | View) -> None:
        object.__setattr__(self, "content", _as_view(content, "Card.content"))

    def body(self, context: Context) -> View:
        style = context.environment[self.style_token]
        content = (
            self.content.defaults(foreground=style.foreground)
            .frame(max_width=unbounded, alignment=style.alignment)
            .padding(style.padding)
        )
        if style.surface is not None:
            # Propose the padded content's size to the decoration.
            custom_surface = style.surface(
                Card.SurfaceStyle(
                    style.background, style.corner_radius, style.stroke, style.shadow
                )
            )
            if not isinstance(custom_surface, View):
                raise TypeError("Card.Style.surface must return a View")
            return content.background(custom_surface)

        surface = Rectangle(
            corner_radius=style.corner_radius,
            fill=style.background,
            stroke=style.stroke,
        )
        return ZStack(
            surface.shadow(style.shadow) if style.shadow is not None else surface,
            content,
            alignment=style.alignment,
        )

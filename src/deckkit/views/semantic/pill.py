"""A semantic view for compact labeled content."""

from __future__ import annotations

from dataclasses import dataclass

from ...canvas import Stroke
from ...context import Context
from ...theme import (
    Color,
    PrimaryColor,
    RadiusScale,
    SpacingUnit,
    SurfaceColor,
)
from ...tokens import DesignToken, TokenResolver
from ...units import Length
from ..rectangle import Rectangle
from ..view import View, _as_view
from ..zstack import ZStack
from .semantic_view import StyledSemanticView


@dataclass(frozen=True, init=False)
class Pill(StyledSemanticView["Pill.Style"]):
    """Display arbitrary content over a capsule-shaped background.

    Args:
        content: String or view displayed inside the pill.
    """

    @dataclass(frozen=True)
    class Style:
        background: Color
        foreground: Color
        padding: Length
        corner_radius: Length
        stroke: Stroke | None = None

    @staticmethod
    def _default_style(values: TokenResolver) -> Style:
        return Pill.Style(
            values[SurfaceColor],
            values[PrimaryColor],
            values[SpacingUnit] * 2,
            values[SpacingUnit] * (4.5 * values[RadiusScale]),
        )

    style_token = DesignToken[Style](
        "component.pill", lambda values: Pill._default_style(values), value_type=Style
    )

    content: View

    def __init__(self, content: str | View) -> None:
        object.__setattr__(self, "content", _as_view(content, "Pill.content"))

    def body(self, context: Context) -> View:
        """Place padded content over a themed capsule."""
        style = context.environment[self.style_token]
        return ZStack(
            Rectangle(
                corner_radius=style.corner_radius,
                fill=style.background,
                stroke=style.stroke,
            ),
            self.content.defaults(foreground=style.foreground).padding(style.padding),
        )

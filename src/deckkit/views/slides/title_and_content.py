"""Theme-overridable title-and-content composition."""

from __future__ import annotations

from dataclasses import dataclass

from ...context import Context
from ...theme import SpacingUnit, TitleTextStyle, Typography
from ...tokens import DesignToken, TokenResolver
from ...units import Length
from ..semantic.semantic_view import StyledSemanticView
from ..view import View, _as_view
from ..vstack import VStack


@dataclass(frozen=True, init=False)
class TitleAndContent(StyledSemanticView["TitleAndContent.Style"]):
    """A title followed by content."""

    @dataclass(frozen=True)
    class Style:
        title_font: Typography
        spacing: Length

    @staticmethod
    def _default_style(values: TokenResolver) -> Style:
        return TitleAndContent.Style(values[TitleTextStyle], values[SpacingUnit] * 8)

    style_token = DesignToken[Style](
        "component.title-and-content",
        lambda values: TitleAndContent._default_style(values),
        value_type=Style,
    )

    title: View
    content: View

    def __init__(self, title: str | View, content: str | View) -> None:
        object.__setattr__(self, "title", _as_view(title, "TitleAndContent.title"))
        object.__setattr__(
            self, "content", _as_view(content, "TitleAndContent.content")
        )

    def body(self, context: Context) -> View:
        style = context.environment[self.style_token]
        return VStack(
            self.title.defaults(font=style.title_font),
            self.content,
            spacing=style.spacing,
        )

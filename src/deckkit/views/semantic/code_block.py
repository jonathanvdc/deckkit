"""A themed container for code text."""

from __future__ import annotations

from dataclasses import dataclass

from ...context import Context
from ...theme import ColorStyle
from ...tokens import DesignToken
from ..code import Code, CodeMarkRegion, CodeMarkRegionStyle
from ..modifier_views import _padding_insets
from ..view import View
from .card import Card
from .semantic_view import SemanticView


@dataclass(frozen=True)
class CodeBlock(SemanticView):
    """Place code on a padded, theme-overridable surface."""

    content: Code
    background_style: ColorStyle | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.content, Code):
            raise TypeError("CodeBlock.content must be Code")

    def body(self, context: Context) -> View:
        card = Card(self.content)
        background = self.background_style
        if isinstance(background, DesignToken):
            background = context.environment[background]
        if background is not None:
            card = card.style(background=background)
        padding = _padding_insets(context.environment[Card.style_token].padding, None)
        return card.with_token(
            CodeMarkRegionStyle,
            CodeMarkRegionStyle.set(
                CodeMarkRegion(padding.leading, padding.trailing, fill_width=True)
            ),
        )

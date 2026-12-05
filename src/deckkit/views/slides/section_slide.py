"""A theme-overridable section opener."""

from __future__ import annotations

from dataclasses import dataclass

from ...context import Context
from ...theme import (
    BodyTextStyle,
    CaptionTextStyle,
    SpacingUnit,
    TitleTextStyle,
    Typography,
)
from ...tokens import DesignToken, TokenResolver
from ...units import Length
from ..modifier_views import unbounded
from ..section_number import SectionNumber
from ..semantic.semantic_view import StyledSemanticView
from ..slide import Slide
from ..view import View
from ..vstack import VStack
from .slide_margins import SlideMargins


@dataclass(frozen=True, init=False)
class SectionSlide(Slide, StyledSemanticView["SectionSlide.Style"]):
    """Start a deck section with a title and optional subtitle."""

    @dataclass(frozen=True)
    class Style:
        title_font: Typography
        subtitle_font: Typography
        number_font: Typography
        spacing: Length
        show_number: bool = True
        number_format: str = "02d"

    @staticmethod
    def _default_style(values: TokenResolver) -> Style:
        return SectionSlide.Style(
            values[TitleTextStyle],
            values[BodyTextStyle],
            values[CaptionTextStyle],
            values[SpacingUnit] * 2,
        )

    style_token = DesignToken[Style](
        "component.section-slide",
        lambda values: SectionSlide._default_style(values),
        value_type=Style,
    )

    title: View
    subtitle: View | None

    def __init__(self, title: View, *, subtitle: View | None = None) -> None:
        if not isinstance(title, View):
            raise TypeError("SectionSlide.title must be a View")
        if subtitle is not None and not isinstance(subtitle, View):
            raise TypeError("SectionSlide.subtitle must be a View")
        object.__setattr__(self, "title", title)
        object.__setattr__(self, "subtitle", subtitle)

    def body(self, context: Context) -> View:
        style = context.environment[self.style_token]
        return SlideMargins(
            VStack(
                SectionNumber(format=style.number_format).font(style.number_font)
                if style.show_number
                else None,
                self.title.font(style.title_font),
                self.subtitle.font(style.subtitle_font)
                if self.subtitle is not None
                else None,
                alignment="center",
                spacing=style.spacing,
            ).frame(max_width=unbounded, max_height=unbounded)
        )

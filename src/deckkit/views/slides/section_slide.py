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
from ..text import Text
from ..view import View, _as_view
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
    notes: str | None = None

    def __init__(
        self,
        title: str | View,
        *,
        subtitle: str | View | None = None,
        notes: str | None = None,
    ) -> None:
        object.__setattr__(self, "title", _as_view(title, "SectionSlide.title"))
        object.__setattr__(
            self,
            "subtitle",
            None if subtitle is None else _as_view(subtitle, "SectionSlide.subtitle"),
        )
        object.__setattr__(self, "notes", notes)

    @property
    def speaker_notes(self) -> str | None:
        return self.notes

    def _diagnostic_label(self) -> str | None:
        if isinstance(self.title, Text):
            return " ".join(self.title.text.split())
        return super()._diagnostic_label()

    def body(self, context: Context) -> View:
        style = context.environment[self.style_token]
        return SlideMargins(
            VStack(
                SectionNumber(format=style.number_format).font(style.number_font)
                if style.show_number
                else None,
                self.title.defaults(font=style.title_font),
                self.subtitle.defaults(font=style.subtitle_font)
                if self.subtitle is not None
                else None,
                alignment="center",
                spacing=style.spacing,
            ).frame(max_width=unbounded, max_height=unbounded)
        )

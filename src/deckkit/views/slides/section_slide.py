"""A theme-overridable section opener."""

from __future__ import annotations

from dataclasses import dataclass, field

from ...context import Context
from ...layout.specifications import unbounded
from ...theme import (
    BodyTextStyle,
    CaptionTextStyle,
    SpacingUnit,
    TitleTextStyle,
    Typography,
)
from ...tokens import DesignToken, TokenResolver
from ...units import Length
from ..section_number import SectionNumber
from ..semantic.semantic_view import StyledSemanticView
from ..text import Text
from ..view import View, _as_view
from ..vstack import VStack
from .slide_with_margins import SlideWithMargins


@dataclass(frozen=True, init=False)
class SectionSlide(SlideWithMargins, StyledSemanticView["SectionSlide.Style"]):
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

    _title: View | None = field(default=None, init=False)
    _subtitle: View | None = field(default=None, init=False)

    def __init__(
        self,
        title: str | View | None = None,
        *,
        subtitle: str | View | None = None,
        notes: str | None = None,
    ) -> None:
        super().__init__(notes=notes)
        heading = self._slot(
            "title", title, overridden=type(self).title is not SectionSlide.title
        )
        subheading = self._slot(
            "subtitle",
            subtitle,
            overridden=type(self).subtitle is not SectionSlide.subtitle,
            required=False,
        )
        object.__setattr__(self, "_title", heading)
        object.__setattr__(self, "_subtitle", subheading)

    @property
    def title(self) -> str | View:
        """The section heading."""
        if self._title is None:
            raise TypeError(f"{type(self).__name__} requires a title")
        return self._title

    @property
    def subtitle(self) -> str | View | None:
        """The optional supporting text below the heading."""
        return self._subtitle

    @property
    def section_title(self) -> str:
        """Plain text for the deck outline and the PowerPoint section header."""
        title = self.title
        if isinstance(title, Text):
            title = title.text
        if isinstance(title, str) and title.strip():
            return " ".join(title.split())
        return self.slide_key or "Untitled section"

    def _diagnostic_label(self) -> str | None:
        if isinstance(self._title, Text):
            return " ".join(self._title.text.split())
        return super()._diagnostic_label()

    def content(self, context: Context) -> View:
        style = context.environment[self.style_token]
        subtitle = self.subtitle
        return VStack(
            SectionNumber(format=style.number_format).font(style.number_font)
            if style.show_number
            else None,
            _as_view(self.title, "SectionSlide.title").defaults(font=style.title_font),
            _as_view(subtitle, "SectionSlide.subtitle").defaults(
                font=style.subtitle_font
            )
            if subtitle is not None
            else None,
            alignment="center",
            spacing=style.spacing,
        ).frame(max_width=unbounded, max_height=unbounded)

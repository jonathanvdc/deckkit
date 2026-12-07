"""A semantic slide with a title and content."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass

from ...context import Context
from ..text import Text
from ..view import View
from .slide_with_margins import SlideWithMargins
from .title_and_content import TitleAndContent


class TitleAndContentSlide(SlideWithMargins, ABC):
    """A slide with a title and content."""

    @staticmethod
    def of(
        title: str | View, content: View, *, notes: str | None = None
    ) -> TitleAndContentSlide:
        """Create a static slide from a title and a content view."""
        title_view = Text(title) if isinstance(title, str) else title
        return _StaticTitleAndContentSlide(TitleAndContent(title_view, content), notes)

    @property
    @abstractmethod
    def title(self) -> View:
        """The slide's title."""
        raise NotImplementedError

    @abstractmethod
    def content(self, context: Context) -> View:
        """Return the slide's content for the current presentation state."""
        raise NotImplementedError

    def body_without_margins(self, context: Context) -> View:
        return TitleAndContent(self.title, self.content(context))


@dataclass(frozen=True)
class _StaticTitleAndContentSlide(TitleAndContentSlide):
    _composition: TitleAndContent
    _notes: str | None

    @property
    def speaker_notes(self) -> str | None:
        return self._notes

    @property
    def title(self) -> View:
        return self._composition.title

    def content(self, context: Context) -> View:
        return self._composition.content

    def body_without_margins(self, context: Context) -> View:
        return self._composition

    def _diagnostic_label(self) -> str | None:
        title = self._composition.title
        return " ".join(title.text.split()) if isinstance(title, Text) else None

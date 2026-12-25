"""A slide with a themed title, content and margins."""

from __future__ import annotations

from dataclasses import dataclass, field

from ..text import Text
from ..view import View
from .slide_with_margins import SlideWithMargins
from .title_and_content import TitleAndContent


@dataclass(frozen=True, init=False)
class TitledSlide(SlideWithMargins):
    """Supply title and content directly or override them in a subclass."""

    _title: View | None = field(default=None, init=False)

    def __init__(
        self,
        title: str | View | None = None,
        content: str | View | None = None,
        *,
        notes: str | None = None,
    ) -> None:
        heading = self._slot(
            "title", title, overridden=type(self).title is not TitledSlide.title
        )
        object.__setattr__(self, "_title", heading)
        super().__init__(content, notes=notes)

    @property
    def title(self) -> str | View:
        """The slide heading, also definable as a class attribute or property."""
        if self._title is None:
            raise TypeError(f"{type(self).__name__} requires a title")
        return self._title

    def _layout(self, content: View) -> View:
        return super()._layout(TitleAndContent(self.title, content))

    def _diagnostic_label(self) -> str | None:
        if isinstance(self._title, Text):
            return " ".join(self._title.text.split())
        return super()._diagnostic_label()

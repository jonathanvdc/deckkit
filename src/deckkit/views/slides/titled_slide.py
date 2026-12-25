"""A slide with a themed title, content and margins."""

from __future__ import annotations

from dataclasses import dataclass, field

from ..text import Text
from ..view import View, _as_view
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
        cls = type(self)
        if cls.title is TitledSlide.title:
            if title is None:
                raise TypeError(f"{cls.__name__} requires a title or a title override")
            object.__setattr__(self, "_title", _as_view(title, "TitledSlide.title"))
        elif title is not None:
            raise TypeError(f"{cls.__name__} overrides title and cannot take a title")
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

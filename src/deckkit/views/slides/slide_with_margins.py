"""A slide with theme-provided margins."""

from __future__ import annotations

from ..slide import Slide
from ..view import View
from .slide_margins import SlideMargins


class SlideWithMargins(Slide):
    """Inset the supplied content or the result of content(context)."""

    def _layout(self, content: View) -> View:
        return SlideMargins(content)

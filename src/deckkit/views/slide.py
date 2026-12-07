from __future__ import annotations

from dataclasses import dataclass

from ..animation import SlideTimeline
from ..context import Context
from .semantic.semantic_view import SemanticView
from .view import View


class Slide(SemanticView):
    """A theme-overridable top-level presentation view."""

    @staticmethod
    def from_view(view: View, *, notes: str | None = None) -> Slide:
        """Create a static slide with the given view as its body."""
        if not isinstance(view, View):
            raise TypeError("Slide.from_view() requires a View")
        return _ViewSlide(view, notes)

    @property
    def speaker_notes(self) -> str | None:
        """Plain-text speaker notes shared by every build of this slide."""
        return None

    def timeline(self) -> SlideTimeline:
        """Describe this slide's authored presentation states and triggers."""
        return SlideTimeline.static()

    def _diagnostic_label(self) -> str | None:
        return type(self).__name__


@dataclass(frozen=True)
class _ViewSlide(Slide):
    _view: View
    _notes: str | None

    @property
    def speaker_notes(self) -> str | None:
        return self._notes

    def body(self, context: Context) -> View:
        return self._view

    def _diagnostic_label(self) -> str | None:
        return None

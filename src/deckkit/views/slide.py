from __future__ import annotations

from dataclasses import dataclass, field

from ..animation import SlideTimeline
from ..context import Context
from .semantic.semantic_view import SemanticView
from .view import View, _as_view


@dataclass(frozen=True, init=False)
class Slide(SemanticView):
    """A slide with a complete layout, supplied directly or built from state."""

    # Dataclass subclasses can declare their own constructor fields.
    _content: View | None = field(default=None, init=False)
    _speaker_notes: str | None = field(default=None, init=False)

    def __init__(
        self, content: str | View | None = None, *, notes: str | None = None
    ) -> None:
        cls = type(self)
        custom = cls.content is not Slide.content or cls.body is not Slide.body
        if content is None:
            if not custom:
                raise TypeError(
                    f"{cls.__name__} requires a string or a View as content, "
                    "or a subclass that overrides content(context) or body(context)"
                )
        elif custom:
            raise TypeError(
                f"{cls.__name__} overrides content(context) or body(context) "
                "and cannot also take content"
            )
        else:
            object.__setattr__(self, "_content", _as_view(content, "Slide.content"))
        if notes is not None and cls.speaker_notes is not Slide.speaker_notes:
            raise TypeError(
                f"{cls.__name__} overrides speaker_notes and cannot take notes"
            )
        object.__setattr__(self, "_speaker_notes", notes)

    def content(self, context: Context) -> str | View:
        """Return the content for this build, before any slide layout."""
        if self._content is None:
            raise TypeError(f"{type(self).__name__} requires content")
        return self._content

    def body(self, context: Context) -> View:
        """Compose the complete slide, including its layout."""
        return self._layout(_as_view(self.content(context), "Slide.content(context)"))

    def _layout(self, content: View) -> View:
        return content

    @property
    def speaker_notes(self) -> str | None:
        """Plain-text speaker notes shared by every build of this slide."""
        return self._speaker_notes

    def timeline(self) -> SlideTimeline:
        """Describe this slide's authored presentation states and triggers."""
        return SlideTimeline.static()

    def _diagnostic_label(self) -> str | None:
        return None if type(self) is Slide else type(self).__name__

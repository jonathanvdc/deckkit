from __future__ import annotations

from copy import copy
from dataclasses import dataclass, field

from typing_extensions import Self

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
        supplied = self._slot(
            "content",
            content,
            overridden=cls.content is not Slide.content or cls.body is not Slide.body,
        )
        object.__setattr__(self, "_content", supplied)
        if notes is not None and cls.speaker_notes is not Slide.speaker_notes:
            raise TypeError(
                f"{cls.__name__} overrides speaker_notes and cannot take notes"
            )
        object.__setattr__(self, "_speaker_notes", notes)

    @classmethod
    def _slot(
        cls,
        name: str,
        value: str | View | None,
        *,
        overridden: bool,
        required: bool = True,
    ) -> View | None:
        """Keep constructor values separate from subclass methods and properties."""
        if value is None:
            if required and not overridden:
                raise TypeError(
                    f"{cls.__name__} requires {name} (a string or a View) "
                    f"or a subclass override"
                )
            return None
        if overridden:
            raise TypeError(
                f"{cls.__name__} overrides {name} and cannot also take {name}"
            )
        return _as_view(value, f"{cls.__name__}.{name}")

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

    def with_notes(self, notes: str | None) -> Self:
        """Replace this slide's notes, preserving subclass fields and modifiers."""
        if type(self).speaker_notes is not Slide.speaker_notes:
            raise TypeError(
                f"{type(self).__name__} overrides speaker_notes and cannot take notes"
            )
        if notes is not None and not isinstance(notes, str):
            raise TypeError("Slide notes must be a string or None")
        result = copy(self)
        object.__setattr__(result, "_speaker_notes", notes)
        return result

    def timeline(self) -> SlideTimeline:
        """Describe this slide's authored presentation states and triggers."""
        return SlideTimeline.static()

    @property
    def slide_key(self) -> str | None:
        """The last key assigned to this slide, independent of its deck position."""
        for modifier in reversed(self._modifiers):
            if modifier[0] == "key":
                return modifier[1]
        return None

    def _diagnostic_label(self) -> str | None:
        return None if type(self) is Slide else type(self).__name__

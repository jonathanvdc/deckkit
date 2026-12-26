"""Selections in the authored source shared by text and code views."""

from __future__ import annotations

from copy import copy
from dataclasses import dataclass, field

from typing_extensions import Self

from ..measurement import grapheme_ends
from ..theme import Color, ColorStyle, HighlightColor, Typography
from ..tokens import DesignToken


@dataclass(frozen=True)
class TextRange:
    """A nonempty, zero-based, half-open slice of the original Python string."""

    start: int
    end: int

    def __post_init__(self) -> None:
        if type(self.start) is not int or type(self.end) is not int:
            raise TypeError("TextRange offsets must be integers")
        if not 0 <= self.start < self.end:
            raise ValueError("TextRange requires 0 <= start < end")


def _select(
    source: str, selection: str | TextRange, occurrence: int | None
) -> TextRange:
    if isinstance(selection, str):
        if not selection:
            raise ValueError("A text selection must not be empty")
        if occurrence is not None and (type(occurrence) is not int or occurrence < 1):
            raise ValueError("Expected a one-based occurrence")
        end = 0
        for _ in range(occurrence or 1):
            start = source.find(selection, end)
            if start == -1:
                raise ValueError(
                    f"Text selection {selection!r} not found (occurrence {occurrence or 1})"
                )
            end = start + len(selection)
        if occurrence is None and source.find(selection, end) != -1:
            raise ValueError(
                f"Ambiguous text selection {selection!r}, specify occurrence"
            )
        selection = TextRange(end - len(selection), end)
    elif not isinstance(selection, TextRange):
        raise TypeError("Expected a string or TextRange")
    elif occurrence is not None:
        raise ValueError("Only string selections accept an occurrence")
    if selection.end > len(source):
        raise ValueError("TextRange extends beyond the source")
    ends = grapheme_ends(source)
    if (selection.start and selection.start not in ends) or selection.end not in ends:
        raise ValueError("Text ranges cannot split a grapheme")
    return selection


@dataclass(frozen=True)
class _RangeStyle:
    selection: TextRange
    foreground: ColorStyle | None
    background: ColorStyle | None
    font: Typography | DesignToken[Typography] | None


@dataclass(frozen=True, init=False)
class _TextRanges:
    _range_styles: tuple[_RangeStyle, ...] = field(default=(), init=False)
    _range_anchors: tuple[tuple[str, TextRange], ...] = field(default=(), init=False)

    @property
    def text(self) -> str:
        raise NotImplementedError

    def _anchor_names(self) -> set[str]:
        return {name for name, _ in self._range_anchors}

    def range_anchor(
        self, name: str, selection: str | TextRange, *, occurrence: int | None = None
    ) -> Self:
        """Export the measured bounds of a literal or source slice for annotations."""
        return self._with_anchor(name, _select(self.text, selection, occurrence))

    def _with_anchor(self, name: str, selected: TextRange) -> Self:
        if not isinstance(name, str) or not name:
            raise ValueError("A range anchor must have a nonempty name")
        if name in self._anchor_names():
            raise ValueError(f"Duplicate text anchor {name!r}")
        if not self.text[selected.start : selected.end].strip("\n"):
            raise ValueError("A range anchor cannot select only line breaks")
        result = copy(self)
        object.__setattr__(
            result, "_range_anchors", (*self._range_anchors, (name, selected))
        )
        return result

    def style_range(
        self,
        selection: str | TextRange,
        *,
        occurrence: int | None = None,
        foreground: ColorStyle | None = None,
        background: ColorStyle | None = None,
        font: Typography | DesignToken[Typography] | None = None,
        key: str | None = None,
    ) -> Self:
        """Override only the specified span styles, in declaration order."""
        if foreground is None and background is None and font is None:
            raise ValueError("style_range requires a foreground, background or font")
        for color in (foreground, background):
            if color is not None and not isinstance(color, (Color, DesignToken)):
                raise TypeError("Range colors must be Color values or design tokens")
        if font is not None and not isinstance(font, (Typography, DesignToken)):
            raise TypeError("Range font must be Typography or a design token")
        selected = _select(self.text, selection, occurrence)
        style = _RangeStyle(selected, foreground, background, font)
        result = copy(self)
        object.__setattr__(result, "_range_styles", (*self._range_styles, style))
        return result._with_anchor(key, selected) if key is not None else result

    def highlight_range(
        self,
        selection: str | TextRange,
        *,
        occurrence: int | None = None,
        background: ColorStyle = HighlightColor,
        foreground: ColorStyle | None = None,
        key: str | None = None,
    ) -> Self:
        """Highlight the selected runs and optionally export their bounds by key."""
        return self.style_range(
            selection,
            occurrence=occurrence,
            foreground=foreground,
            background=background,
            key=key,
        )

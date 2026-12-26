"""Selections in the authored source shared by text and code views."""

from __future__ import annotations

from copy import copy
from dataclasses import dataclass, field

from typing_extensions import Self

from ..selection import (
    ResolvedSelection,
    Selection,
    SourceIndex,
    TextRange,
    TextSelection,
)
from ..theme import Color, ColorStyle, HighlightColor, Typography
from ..tokens import DesignToken


@dataclass(frozen=True)
class _RangeStyle:
    selection: TextRange
    foreground: ColorStyle | None
    background: ColorStyle | None
    font: Typography | DesignToken[Typography] | None


@dataclass(frozen=True, init=False)
class _TextRanges:
    _range_styles: tuple[_RangeStyle, ...] = field(default=(), init=False)
    _range_anchors: tuple[tuple[str, ResolvedSelection], ...] = field(
        default=(), init=False
    )

    @property
    def text(self) -> str:
        raise NotImplementedError

    @property
    def source(self) -> SourceIndex:
        raise NotImplementedError

    def _select(
        self, selection: Selection, occurrence: int | None
    ) -> ResolvedSelection:
        if occurrence is not None:
            if not isinstance(selection, str):
                raise ValueError("Only string selections accept an occurrence")
            selection = TextSelection.literal(selection, occurrence=occurrence)
        return self.source.resolve(selection)

    def _anchor_names(self) -> set[str]:
        return {name for name, _ in self._range_anchors}

    def range_anchor(
        self, name: str, selection: Selection, *, occurrence: int | None = None
    ) -> Self:
        """Export the measured bounds of a literal or source slice for annotations."""
        return self._with_anchor(name, self._select(selection, occurrence))

    def _with_anchor(self, name: str, selected: ResolvedSelection) -> Self:
        if not isinstance(name, str) or not name:
            raise ValueError("A range anchor must have a nonempty name")
        if name in self._anchor_names():
            raise ValueError(f"Duplicate text anchor {name!r}")
        if not selected.lines and not any(
            self.text[r.start : r.end].strip("\n") for r in selected.ranges
        ):
            raise ValueError("A range anchor cannot select only line breaks")
        result = copy(self)
        object.__setattr__(
            result, "_range_anchors", (*self._range_anchors, (name, selected))
        )
        return result

    def style_range(
        self,
        selection: Selection,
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
        selected = self._select(selection, occurrence)
        styles = (_RangeStyle(r, foreground, background, font) for r in selected.ranges)
        result = copy(self)
        object.__setattr__(result, "_range_styles", (*self._range_styles, *styles))
        return result._with_anchor(key, selected) if key is not None else result

    def highlight_range(
        self,
        selection: Selection,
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

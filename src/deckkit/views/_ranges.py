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
from ..theme import (
    ColorStyle,
    HighlightColor,
    SpanStyle,
    Strikethrough,
    Typography,
    Underline,
)
from ..tokens import DesignToken
from .decorations import LineBand, Outline, _Decoration
from .view import View


@dataclass(frozen=True)
class _RangeStyle:
    selection: TextRange
    style: SpanStyle


@dataclass(frozen=True, init=False)
class _TextRanges:
    _decorations: tuple[_Decoration, ...] = field(default=(), init=False)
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
        return self.style(
            selection,
            SpanStyle(foreground, background, font),
            occurrence=occurrence,
            key=key,
        )

    def style(
        self,
        selection: Selection,
        style: SpanStyle,
        *,
        occurrence: int | None = None,
        key: str | None = None,
    ) -> Self:
        if not isinstance(style, SpanStyle):
            raise TypeError("Expected a SpanStyle")
        selected = self._select(selection, occurrence)
        styles = (_RangeStyle(r, style) for r in selected.ranges)
        result = copy(self)
        object.__setattr__(result, "_range_styles", (*self._range_styles, *styles))
        return result._with_anchor(key, selected) if key is not None else result

    def decorate(
        self,
        selection: Selection,
        decoration: Underline | Strikethrough | LineBand | Outline | View,
        *,
        key: str | None = None,
    ) -> Self:
        if isinstance(decoration, Underline):
            return self.style(selection, SpanStyle(underline=decoration), key=key)
        if isinstance(decoration, Strikethrough):
            return self.style(selection, SpanStyle(strikethrough=decoration), key=key)
        name = key if key is not None else f"decoration:{len(self._decorations)}"
        result = self.range_anchor(name, selection)
        item = _Decoration.make(name, decoration)
        object.__setattr__(result, "_decorations", (*self._decorations, item))
        return result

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

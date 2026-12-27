"""Selections in the authored source shared by text and code views."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import ClassVar

from typing_extensions import Self

from ..selection import (
    ResolvedSelection,
    Selection,
    SourceIndex,
    TextRange,
)
from ..theme import (
    ColorStyle,
    HighlightColor,
    SpanStyle,
    Strikethrough,
    Underline,
)
from .decorations import LineBand, Outline, _Decoration
from .view import View


@dataclass(frozen=True)
class _RangeStyle:
    selection: TextRange
    style: SpanStyle


def range_styles(
    selected: ResolvedSelection, style: SpanStyle
) -> tuple[_RangeStyle, ...]:
    if not isinstance(style, SpanStyle):
        raise TypeError("Expected a SpanStyle")
    return tuple(_RangeStyle(r, style) for r in selected.ranges)


@dataclass(frozen=True, init=False)
class _TextRanges(View):
    _highlight_whole_lines: ClassVar[bool] = False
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

    def _anchor_names(self) -> set[str]:
        return {name for name, _ in self._range_anchors}

    def anchor(self, name: str, selection: Selection) -> Self:
        """Export the measured bounds of a literal or source slice for annotations."""
        return self._with_anchor(name, self.source.resolve(selection))

    def _with_anchor(self, name: str, selected: ResolvedSelection) -> Self:
        if not isinstance(name, str) or not name:
            raise ValueError("A range anchor must have a nonempty name")
        if name in self._anchor_names():
            raise ValueError(f"Duplicate text anchor {name!r}")
        if not selected.lines and not any(
            self.text[r.start : r.end].strip("\n") for r in selected.ranges
        ):
            raise ValueError("A range anchor cannot select only line breaks")
        result = self._copy()
        object.__setattr__(
            result, "_range_anchors", (*self._range_anchors, (name, selected))
        )
        return result

    def style(
        self,
        selection: Selection,
        style: SpanStyle,
        *,
        key: str | None = None,
    ) -> Self:
        return self._with_style(self.source.resolve(selection), style, key)

    def _with_style(
        self, selected: ResolvedSelection, style: SpanStyle, key: str | None
    ) -> Self:
        styles = range_styles(selected, style)
        result = self._copy()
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
        return self._with_decoration(self.source.resolve(selection), decoration, key)

    def _with_decoration(
        self,
        selected: ResolvedSelection,
        decoration: LineBand | Outline | View,
        key: str | None,
        *,
        anchor_band: bool = False,
    ) -> Self:
        name = key if key is not None else f"decoration:{len(self._decorations)}"
        result = self._with_anchor(name, selected)
        item = _Decoration.make(name, decoration, anchor_band=anchor_band)
        object.__setattr__(result, "_decorations", (*self._decorations, item))
        return result

    def highlight(
        self,
        selection: Selection,
        *,
        background: ColorStyle = HighlightColor,
        foreground: ColorStyle | None = None,
        key: str | None = None,
    ) -> Self:
        """Highlight runs, or a full-width band for explicit code line selections."""
        selected = self.source.resolve(selection)
        style = SpanStyle(foreground=foreground, background=background)
        if self._highlight_whole_lines and selected.lines is not None:
            result = self._with_decoration(
                selected, LineBand(fill=background), key, anchor_band=True
            )
            if foreground is not None:
                result = result._with_style(
                    selected, SpanStyle(foreground=foreground), None
                )
            return result
        return self._with_style(selected, style, key)

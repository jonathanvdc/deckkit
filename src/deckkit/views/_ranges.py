"""Selections in the authored source shared by text and code views."""

from __future__ import annotations

from abc import abstractmethod
from dataclasses import dataclass, field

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
from .decorations import Highlight, LineBand, Outline, _Decoration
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


def _require_anchor(name: str | None) -> None:
    if not isinstance(name, str) or not name:
        raise ValueError("A range anchor must have a nonempty name")


@dataclass(frozen=True)
class _RangeEdit:
    selection: Selection
    style: SpanStyle | None
    key: str | None

    def __post_init__(self) -> None:
        if self.style is None or self.key is not None:
            _require_anchor(self.key)


class SelectableText(View):
    """Text whose selections resolve either immediately or at build time."""

    @abstractmethod
    def _edit(self, edit: _RangeEdit) -> Self: ...

    def anchor(self, name: str, selection: Selection) -> Self:
        """Export the measured bounds of a selected range for annotations."""
        return self._edit(_RangeEdit(selection, None, name))

    def style(
        self,
        selection: Selection,
        style: SpanStyle,
        *,
        key: str | None = None,
    ) -> Self:
        if not isinstance(style, SpanStyle):
            raise TypeError("Expected a SpanStyle")
        return self._edit(_RangeEdit(selection, style, key))

    def highlight(
        self,
        selection: Selection,
        *,
        background: ColorStyle = HighlightColor,
        foreground: ColorStyle | None = None,
        key: str | None = None,
    ) -> Self:
        """Highlight the selected text, optionally also exporting its bounds."""
        return self.style(
            selection, SpanStyle(foreground=foreground, background=background), key=key
        )


@dataclass(frozen=True, init=False)
class _TextRanges(SelectableText):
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

    def _edit(self, edit: _RangeEdit) -> Self:
        selected = self.source.resolve(edit.selection)
        if edit.style is None:
            assert edit.key is not None
            return self._with_anchor(edit.key, selected)
        return self._with_style(selected, edit.style, edit.key)

    def _with_anchor(self, name: str, selected: ResolvedSelection) -> Self:
        _require_anchor(name)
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
        decoration: Underline | Strikethrough | LineBand | Outline | Highlight | View,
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
        decoration: LineBand | Outline | Highlight | View,
        key: str | None,
        *,
        anchor_band: bool = False,
    ) -> Self:
        name = key if key is not None else f"decoration:{len(self._decorations)}"
        result = self._with_anchor(name, selected)
        item = _Decoration.make(name, decoration, anchor_band=anchor_band)
        object.__setattr__(result, "_decorations", (*self._decorations, item))
        return result

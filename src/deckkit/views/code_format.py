"""Source-bound formatting reusable between code presentations."""

from __future__ import annotations

from abc import ABC, abstractmethod
from copy import copy
from dataclasses import dataclass, field

from typing_extensions import Self

from .._line_breaks import NO_BREAKS, Breaks
from ..selection import Selection, SourceIndex
from ..theme import SpanStyle
from ._code_breaks import resolve_breaks
from ._ranges import _RangeStyle, range_styles
from .code_document import CodeDocument, CodeLine


@dataclass(frozen=True, init=False)
class _SoftBreaks(ABC):
    _breaks: Breaks = field(default=NO_BREAKS, init=False)

    @property
    @abstractmethod
    def source(self) -> SourceIndex: ...

    @abstractmethod
    def _copy(self) -> Self: ...

    def soft_breaks(
        self,
        *before: Selection,
        indent: int | None = None,
        align_after: Selection | None = None,
        grouped: bool = False,
    ) -> Self:
        """Allow wrapping before selected tokens, retaining all source offsets.

        Indent relative to the original line (four spaces by default) or
        align with the caret after a delimiter. A grouped set breaks together.
        """
        points = resolve_breaks(self.source, before, indent, align_after, grouped)
        result = self._copy()
        object.__setattr__(result, "_breaks", Breaks((*self._breaks.points, *points)))
        return result


@dataclass(frozen=True)
class CodeFormat(_SoftBreaks):
    """Wrapping opportunities and inline typography for one source document."""

    document: CodeDocument
    _styles: tuple[_RangeStyle, ...] = field(default=(), init=False)

    def __post_init__(self) -> None:
        if not isinstance(self.document, CodeDocument):
            raise TypeError("CodeFormat requires a CodeDocument")

    @property
    def source(self) -> SourceIndex:
        return self.document.source

    def _copy(self) -> Self:
        return copy(self)

    def style(self, selection: Selection, style: SpanStyle) -> Self:
        """Overlay a range style without changing source text or line identity."""
        result = self._copy()
        styles = range_styles(self.source.resolve(selection), style)
        object.__setattr__(result, "_styles", (*self._styles, *styles))
        return result

    def _keyed(self, lines: tuple[CodeLine, ...]) -> Self:
        """Install evolution keys and marks without disturbing source offsets."""
        document = CodeDocument(lines or (CodeLine(),), self.document.language)
        if document.text != self.document.text:
            raise ValueError("Line identities cannot change the code source")
        result = self._copy()
        object.__setattr__(result, "document", document)
        return result

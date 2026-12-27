"""Immutable source documents shared by code listings, comparisons and edits."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from functools import cached_property
from typing import Protocol

from .._characters import grapheme_ends, span_ranges
from ..selection import SourceIndex, TextRange, normalize_newlines
from ..theme import ColorStyle, SpanStyle


def indent_end(text: str) -> int:
    """Offset after leading tabs and spaces, preserving decorated spaces."""
    end = len(text) - len(text.lstrip(" \t"))
    if 0 < end < len(text) and end not in grapheme_ends(text[: end + 1]):
        return end - 1
    return end


def _scope(value: str | None, name: str) -> None:
    if value is not None and (
        not value
        or value != value.strip()
        or any(not part for part in value.split("."))
    ):
        raise ValueError(f"{name} must be a dot-separated scope")


@dataclass(frozen=True)
class CodeSpan:
    """A source fragment classified by a language-defined token scope."""

    text: str
    token: str | None = None
    style: SpanStyle = field(default_factory=SpanStyle)

    def __post_init__(self) -> None:
        if not isinstance(self.text, str):
            raise TypeError("CodeSpan.text must be a string")
        if "\n" in self.text or "\r" in self.text:
            raise ValueError(
                "CodeSpan cannot contain newlines; use separate CodeLine values"
            )
        _scope(self.token, "CodeSpan.token")


@dataclass(frozen=True, init=False)
class CodeMark:
    """A named band that retains its identity as it moves between code lines."""

    role: str
    key: str

    def __init__(self, role: str, key: str | int) -> None:
        if not isinstance(role, str) or not role.strip():
            raise ValueError("CodeMark.role must name a mark role")
        if not isinstance(key, (str, int)) or not str(key):
            raise ValueError("CodeMark.key must name a mark")
        object.__setattr__(self, "role", role)
        object.__setattr__(self, "key", str(key))


@dataclass(frozen=True, init=False)
class CodeLine:
    """One logical source line with optional styling and build identity."""

    spans: tuple[CodeSpan, ...]
    background_style: ColorStyle | None
    key: str | None
    marks: tuple[CodeMark, ...]

    def __init__(
        self,
        *spans: CodeSpan | str,
        background_style: ColorStyle | None = None,
        key: str | int | None = None,
        marks: Sequence[CodeMark] = (),
    ) -> None:
        bands = tuple(marks)
        if not all(isinstance(band, CodeMark) for band in bands):
            raise TypeError("CodeLine.marks must contain CodeMark values")
        normalized = []
        for span in spans:
            if isinstance(span, CodeSpan):
                normalized.append(span)
            elif isinstance(span, str):
                normalized.append(CodeSpan(span))
            else:
                raise TypeError("CodeLine values must be strings or CodeSpan values")
        object.__setattr__(self, "spans", tuple(normalized) or (CodeSpan(""),))
        object.__setattr__(self, "background_style", background_style)
        object.__setattr__(self, "key", None if key is None else str(key))
        object.__setattr__(self, "marks", bands)

    @property
    def text(self) -> str:
        return "".join(span.text for span in self.spans)

    @cached_property
    def indent(self) -> str:
        """The leading spaces and tabs, up to a grapheme boundary."""
        return self.text[: indent_end(self.text)]

    @property
    def body(self) -> str:
        return self.text[len(self.indent) :]


class CodeHighlighter(Protocol):
    """Convert source text into Deckkit's code representation."""

    def highlight(self, source: str, language: str) -> tuple[CodeLine, ...]: ...


@dataclass(frozen=True)
class CodeDocument:
    """Source lines and lexical information independent of layout and builds."""

    lines: tuple[CodeLine, ...]
    language: str | None = None

    def __post_init__(self) -> None:
        _scope(self.language, "CodeDocument.language")
        if (
            not isinstance(self.lines, tuple)
            or not self.lines
            or not all(isinstance(line, CodeLine) for line in self.lines)
        ):
            raise TypeError("CodeDocument requires a nonempty tuple of CodeLine")
        keys = [line.key for line in self.lines if line.key is not None]
        if len(keys) != len(set(keys)):
            raise ValueError("CodeLine.key values must be unique in a document")

    @classmethod
    def from_text(
        cls,
        source: str,
        *,
        language: str | None = None,
        highlighter: CodeHighlighter | None = None,
    ) -> CodeDocument:
        if not isinstance(source, str):
            raise TypeError("Code source must be a string")
        _scope(language, "CodeDocument.language")
        source = normalize_newlines(source)
        if language is None:
            if highlighter is not None:
                raise ValueError("A highlighter requires a language")
            lines = tuple(CodeLine(line) for line in source.split("\n"))
        else:
            if highlighter is None:
                from .pygments_highlighter import PygmentsHighlighter

                highlighter = PygmentsHighlighter()
            lines = highlighter.highlight(source, language)
        document = cls(lines, language)
        if document.text != source:
            raise ValueError(
                "Code highlighters must preserve source lines and whitespace"
            )
        return document

    @cached_property
    def text(self) -> str:
        return "\n".join(line.text for line in self.lines)

    @cached_property
    def source(self) -> SourceIndex:
        tokens = []
        offset = 0
        for line in self.lines:
            text = line.text
            ranges = span_ranges(text, (len(span.text) for span in line.spans))
            for span, (start, end) in zip(line.spans, ranges):
                if span.token and end > start:
                    tokens.append((span.token, TextRange(offset + start, offset + end)))
            offset += len(text) + 1
        return SourceIndex(
            self.text, keys=tuple(line.key for line in self.lines), tokens=tuple(tokens)
        )

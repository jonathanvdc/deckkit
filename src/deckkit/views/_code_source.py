"""Shared source handling for code comparisons."""

from __future__ import annotations

from collections.abc import Sequence

from .code import Code
from .code_document import CodeHighlighter, CodeLine


def _code_text(line: CodeLine) -> str:
    return "".join(span.text for span in line.spans)


def _source_lines(source: str) -> tuple[str, tuple[str, ...]]:
    if not isinstance(source, str):
        raise TypeError("Code sources must be strings")
    normalized = source.replace("\r\n", "\n").replace("\r", "\n")
    return normalized, tuple(
        normalized.removesuffix("\n").split("\n")
    ) if normalized else ()


def _highlight_lines(
    source: str,
    lines: tuple[str, ...],
    language: str | None,
    highlighter: CodeHighlighter | None,
) -> Sequence[str | CodeLine]:
    if not lines or language is None:
        return lines
    highlighted = Code.from_source(
        source, language=language, highlighter=highlighter
    ).lines
    if (
        source.endswith("\n")
        and len(highlighted) == len(lines) + 1
        and not _code_text(highlighted[-1])
    ):
        highlighted = highlighted[:-1]
    if tuple(map(_code_text, highlighted)) != lines:
        raise ValueError("Code highlighters must preserve source lines and whitespace")
    return highlighted

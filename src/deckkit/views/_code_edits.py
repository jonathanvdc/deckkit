"""Compute inline edits without dividing a visual character or a token."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
from difflib import SequenceMatcher
from typing import Literal

from .._characters import grapheme_ends
from ..selection import TextRange
from .code_document import CodeLine

CodeEditUnit = Literal["token", "grapheme"]


@dataclass(frozen=True)
class _Tokens:
    values: tuple[str, ...]
    boundaries: tuple[int, ...]

    def range(self, first: int, end: int, offset: int) -> TextRange:
        return TextRange(offset + self.boundaries[first], offset + self.boundaries[end])


def _tokens(line: CodeLine, unit: CodeEditUnit) -> _Tokens:
    """Use classified spans when available and word runs in plain source."""
    text = line.text
    i = len(line.indent)
    boundaries = [i]
    previous: int | str | None = None
    span_at = [n if s.token else None for n, s in enumerate(line.spans) for _ in s.text]
    for end in grapheme_ends(text):
        if end <= i:
            continue
        token: int | str | None = None
        if unit == "token":
            token = span_at[i]
            if token is None:
                if text[i].isalnum() or text[i] == "_":
                    token = "word"
                elif text[i].isspace():
                    token = "space"
        if token is not None and token == previous:
            boundaries[-1] = end
        else:
            boundaries.append(end)
        # A grapheme may join adjacent classified spans. Its left edge
        # belongs to the first span and its right edge to the last.
        previous = (
            span_at[end - 1]
            if unit == "token" and span_at[end - 1] != span_at[i]
            else token
        )
        i = end
    return _Tokens(
        tuple(text[a:b] for a, b in zip(boundaries, boundaries[1:])), tuple(boundaries)
    )


def changed_fragments(
    old: CodeLine, new: CodeLine, unit: CodeEditUnit, *, before: bool, offset: int
) -> Iterator[TextRange]:
    left, right = _tokens(old, unit), _tokens(new, unit)
    matcher = SequenceMatcher(None, left.values, right.values, autojunk=False)
    for op, i, j, k, m in matcher.get_opcodes():
        if op == "equal":
            continue
        if before and i < j:
            yield left.range(i, j, offset)
        if not before and k < m:
            yield right.range(k, m, offset)

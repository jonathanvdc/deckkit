"""Unicode cluster boundaries shared by source selection, shaping and export."""

from __future__ import annotations

from bisect import bisect_left
from collections.abc import Iterable, Iterator

from regex import compile as compile_regex

_GRAPHEMES = compile_regex(r"\X")


def grapheme_ends(text: str) -> list[int]:
    """Return source offsets after each user-perceived character."""
    return [match.end() for match in _GRAPHEMES.finditer(text)]


def span_ranges(text: str, lengths: Iterable[int]) -> Iterator[tuple[int, int]]:
    """Let the span owning a grapheme's first code point own it in full."""
    stops = grapheme_ends(text) if not text.isascii() else []
    start = offset = 0
    for size in lengths:
        offset += size
        end = stops[bisect_left(stops, offset)] if stops and offset else offset
        yield start, end
        start = end


_TAB_STOP = 4


def logical_columns(text: str, initial: int = 0) -> list[int]:
    """Map source offsets on a logical line to grapheme-based tab columns."""
    column = initial
    if text.isascii() and "\t" not in text:
        return list(range(initial, initial + len(text) + 1))
    columns = [initial]
    for match in _GRAPHEMES.finditer(text):
        column += _TAB_STOP - column % _TAB_STOP if match.group() == "\t" else 1
        columns.extend([column] * (match.end() - match.start()))
    return columns


def expand_tabs(
    text: str, *, initial: int = 0, offset: int = 0
) -> tuple[str, tuple[int, ...], int]:
    """Return display text, source ends for each character and the next column."""
    if "\t" not in text:
        width = (
            len(text) if text.isascii() else sum(1 for _ in _GRAPHEMES.finditer(text))
        )
        return text, tuple(range(offset + 1, offset + len(text) + 1)), initial + width
    columns = logical_columns(text, initial)
    characters = []
    ends = []
    for i, c in enumerate(text):
        count = columns[i + 1] - columns[i] if c == "\t" else 1
        characters.append(" " * count if c == "\t" else c)
        ends.extend([offset + i + 1] * count)
    return "".join(characters), tuple(ends), columns[-1]

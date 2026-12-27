"""Unicode cluster boundaries shared by source selection, shaping and export."""

from __future__ import annotations

from bisect import bisect_left
from collections.abc import Iterable, Iterator
from re import finditer

from fontTools.unicodedata import script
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


_NONBREAKING = frozenset("\u00a0\u2007\u202f")


def word_parts(text: str) -> Iterator[tuple[int, int, bool]]:
    """Source ranges of alternating words and collapsible whitespace.

    Keep glue spaces and graphemes with combining marks inside words.
    """
    if text.isascii():
        for match in finditer(r"\s+|\S+", text):
            yield match.start(), match.end(), text[match.start()].isspace()
        return
    start = 0
    space = False
    for cluster in _GRAPHEMES.finditer(text):
        value = cluster.group()
        collapsible = value.isspace() and value not in _NONBREAKING
        if space != collapsible:
            if cluster.start() > start:
                yield start, cluster.start(), space
            space = collapsible
            start = cluster.start()
    if start < len(text):
        yield start, len(text), space


def emergency_breaks(text: str) -> Iterator[tuple[int, bool]]:
    """Grapheme ends usable for emergency wrapping and whether to trim them."""
    for start, end, space in word_parts(text):
        part = text[start:end]
        if not space and not _NONBREAKING.isdisjoint(part):
            yield end, False
        else:
            for stop in grapheme_ends(part):
                yield start + stop, space


def script_ranges(text: str) -> Iterator[tuple[int, int]]:
    """Split at script changes without separating a grapheme.

    Neutral clusters stay with the preceding script. Leading punctuation
    joins the first script, matching HarfBuzz's segment inference.
    """
    start = 0
    current = None
    if not text.isascii():
        for cluster in _GRAPHEMES.finditer(text):
            for char in cluster.group():
                code = script(char)
                if code in ("Zyyy", "Zinh", "Zzzz"):
                    continue
                if current is not None and current != code:
                    yield start, cluster.start()
                    start = cluster.start()
                current = code
                break
    if start < len(text):
        yield start, len(text)

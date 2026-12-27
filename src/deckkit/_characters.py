"""Unicode cluster boundaries shared by source selection, shaping and export."""

from __future__ import annotations

from regex import compile as compile_regex

_GRAPHEMES = compile_regex(r"\X")


def grapheme_ends(text: str) -> list[int]:
    """Return source offsets after each user-perceived character."""
    return [match.end() for match in _GRAPHEMES.finditer(text)]

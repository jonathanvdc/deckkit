"""Placement-local labels for inspection, independent of authored identity."""

from __future__ import annotations

from collections.abc import Iterable


def tag_name(name: str) -> str:
    if not isinstance(name, str) or not name.strip():
        raise ValueError("A tag must be a nonempty string")
    return str.__str__(name)


def tag_set(names: Iterable[str]) -> frozenset[str]:
    if isinstance(names, str):
        raise TypeError("Expected a collection of tag names")
    return frozenset(map(tag_name, names))

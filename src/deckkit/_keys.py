"""Normalize authored mappings in the same string namespace as View.key."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import TypeVar, Union

Key = Union[str, int]
K = TypeVar("K", bound=Key)
T = TypeVar("T")


def key_name(key: Key, kind: str) -> str:
    if not isinstance(key, (str, int)):
        raise TypeError(f"{kind.capitalize()} keys must be strings or integers")
    if key == "":
        raise ValueError(f"{kind.capitalize()} keys must not be empty")
    return str(key)


def keyed(values: Mapping[K, T], kind: str) -> dict[str, T]:
    result: dict[str, T] = {}
    for key, value in values.items():
        name = key_name(key, kind)
        if name in result:
            raise ValueError(f"Duplicate {kind} key {name!r}")
        result[name] = value
    return result


def components(keys: Iterable[K], pairs: Iterable[tuple[K, K]]) -> dict[K, K]:
    """Collapse connected keys, preserving their original declaration order."""
    parent = {key: key for key in keys}

    def root(key: K) -> K:
        while parent[key] != key:
            parent[key] = parent[parent[key]]
            key = parent[key]
        return key

    for left, right in pairs:
        parent[root(right)] = root(left)
    return {key: root(key) for key in parent}

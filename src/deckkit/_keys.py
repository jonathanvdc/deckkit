"""Normalize authored mappings in the same string namespace as View.key."""

from __future__ import annotations

from collections.abc import Mapping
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

"""Normalize graph names into the view key namespace."""

from __future__ import annotations

from collections.abc import Mapping
from typing import TypeVar, Union

_Key = TypeVar("_Key", bound=Union[str, int])
_T = TypeVar("_T")


def _key(key: str | int) -> str:
    if not isinstance(key, (str, int)):
        raise TypeError("Graph keys must be strings or integers")
    if key == "":
        raise ValueError("Graph keys must not be empty")
    return str(key)


def _keyed(values: Mapping[_Key, _T]) -> dict[str, _T]:
    """Match View.key's string namespace, including integer zero."""
    result: dict[str, _T] = {}
    for key, value in values.items():
        name = _key(key)
        if name in result:
            raise ValueError(f"Duplicate graph key {name!r}")
        result[name] = value
    return result

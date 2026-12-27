"""Normalize graph names into the view key namespace."""

from __future__ import annotations

from collections.abc import Mapping
from typing import TypeVar

from .._keys import K as _Key
from .._keys import key_name, keyed

_T = TypeVar("_T")


def _key(key: str | int) -> str:
    return key_name(key, "graph")


def _keyed(values: Mapping[_Key, _T]) -> dict[str, _T]:
    """Match View.key's string namespace, including integer zero."""
    return keyed(values, "graph")

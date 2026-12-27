"""Typed outputs shared by layout policies within one measurement."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Generic, TypeVar, cast

_T = TypeVar("_T")


@dataclass(frozen=True, eq=False)
class LayoutValueKey(Generic[_T]):
    """Keys have identity semantics. Their names are for diagnostics."""

    name: str
    value_type: type[_T]


@dataclass(frozen=True)
class LayoutValues:
    """An immutable set of local results. Values must themselves be immutable."""

    _items: tuple[tuple[LayoutValueKey[Any], object], ...] = field(
        default=(), repr=False
    )

    def __post_init__(self) -> None:
        for key, value in self._items:
            if not isinstance(value, key.value_type):
                raise TypeError(f"{key.name} requires {key.value_type.__name__}")

    def with_value(self, key: LayoutValueKey[_T], value: _T) -> LayoutValues:
        others = tuple(pair for pair in self._items if pair[0] is not key)
        return LayoutValues((*others, (key, value)))

    def get(self, key: LayoutValueKey[_T]) -> _T | None:
        for k, value in self._items:
            if k is key:
                return cast(_T, value)
        return None

    def require(self, key: LayoutValueKey[_T]) -> _T:
        for k, value in self._items:
            if k is key:
                return cast(_T, value)
        raise KeyError(f"No layout value for {key.name!r}")

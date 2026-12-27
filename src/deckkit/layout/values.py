"""Typed layout preferences and measurement outputs."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, Generic, TypeVar, cast

from .dimensions import LayoutDimension, LayoutRect, LayoutSize
from .geometry import LayoutGeometry
from .provenance import ProposalBinding

_T = TypeVar("_T")


@dataclass(frozen=True, eq=False)
class _TypedKey(Generic[_T]):
    """Identity-keyed inputs and outputs share one runtime type contract."""

    name: str
    value_type: type[_T]
    validate: Callable[[_T], None] | None = None

    def checked(self, value: object) -> _T:
        # Match the numeric widening allowed by static typing, while keeping
        # boolean flags distinct from physical and proportional quantities.
        if (
            self.value_type is float
            and isinstance(value, int)
            and not isinstance(value, bool)
        ):
            value = float(value)
        if not isinstance(value, self.value_type):
            raise TypeError(f"{self.name} requires {self.value_type.__name__}")
        if self.validate is not None:
            self.validate(value)
        return value


@dataclass(frozen=True, eq=False)
class LayoutValueKey(_TypedKey[_T]):
    """Keys have identity semantics. Their names are for diagnostics."""

    bind: Callable[[_T, ProposalBinding], _T] | None = None

    def _bound(self, value: _T, binding: ProposalBinding) -> _T:
        if self.bind is not None:
            return self.bind(value, binding)
        if isinstance(value, (LayoutDimension, LayoutSize, LayoutRect, LayoutGeometry)):
            return cast(_T, value.bound(binding))
        return value


@dataclass(frozen=True)
class LayoutValues:
    """An immutable set of local results. Values must themselves be immutable."""

    _items: tuple[tuple[LayoutValueKey[Any], object], ...] = field(
        default=(), repr=False
    )

    def __post_init__(self) -> None:
        if self._items:
            checked = tuple((k, k.checked(v)) for k, v in self._items)
            object.__setattr__(self, "_items", checked)

    def bound(self, binding: ProposalBinding) -> LayoutValues:
        """Resolve dimension-bearing outputs in this caller's coordinates."""
        if not self._items:
            return self
        return LayoutValues(tuple((k, k._bound(v, binding)) for k, v in self._items))

    def merging(self, overrides: LayoutValues) -> LayoutValues:
        """Keep one value per key, with explicit overrides taking precedence."""
        if not self._items:
            return overrides
        if not overrides._items:
            return self
        return LayoutValues(tuple(dict((*self._items, *overrides._items)).items()))

    def selecting(self, *keys: LayoutValueKey[Any]) -> LayoutValues:
        """Retain only the published outputs named by a wrapper."""
        return LayoutValues(tuple(pair for pair in self._items if pair[0] in keys))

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

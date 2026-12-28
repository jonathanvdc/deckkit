"""Ordered source versions shared by code, graph and equation builds."""

from __future__ import annotations

from collections.abc import Callable, Hashable, Iterator, Mapping
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Protocol, TypeVar

_K = TypeVar("_K", bound=Hashable)
_V = TypeVar("_V")
_U = TypeVar("_U")
_View_co = TypeVar("_View_co", covariant=True)
_Comparison_co = TypeVar("_Comparison_co", covariant=True)


@dataclass(frozen=True, init=False, eq=False)
class Versions(Mapping[_K, _V]):
    """An immutable snapshot in declaration order. None denotes no baseline."""

    _items: Mapping[_K, _V]
    _previous: Mapping[_K, _V | None] = field(repr=False)

    def __init__(self, versions: Mapping[_K, _V]) -> None:
        if not isinstance(versions, Mapping):
            raise TypeError("Expected a mapping of versions")
        if not versions:
            raise ValueError("Expected at least one version")
        items = dict(versions)
        previous: dict[_K, _V | None] = {}
        last: _V | None = None
        for key, item in items.items():
            if key is None:
                raise ValueError("None is reserved for the default comparison baseline")
            previous[key] = last
            last = item
        object.__setattr__(self, "_items", MappingProxyType(items))
        object.__setattr__(self, "_previous", MappingProxyType(previous))

    def __len__(self) -> int:
        return len(self._items)

    def __iter__(self) -> Iterator[_K]:
        return iter(self._items)

    def __getitem__(self, key: _K) -> _V:
        return self._items[key]

    def previous(self, key: _K) -> _V | None:
        """Return the preceding value, or None at the first version."""
        return self._previous[key]

    def map(self, transform: Callable[[_K, _V], _U]) -> Versions[_K, _U]:
        return Versions({k: transform(k, v) for k, v in self.items()})


class Evolution(Protocol[_K, _V, _View_co, _Comparison_co]):
    """Common operations, independent of how a domain matches its elements."""

    @property
    def versions(self) -> Versions[_K, _V]: ...

    def at(self, version: _K) -> _View_co: ...

    def compare(self, version: _K, *, since: _K | None = None) -> _Comparison_co: ...

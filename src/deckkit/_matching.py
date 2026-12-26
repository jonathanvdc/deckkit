"""Join two occurrence trees by identity, independently of their parentage."""

from __future__ import annotations

from collections.abc import Callable, Hashable, Iterable
from dataclasses import dataclass
from functools import cached_property
from typing import Generic, TypeVar

_K = TypeVar("_K", bound=Hashable)
_T = TypeVar("_T")


@dataclass(frozen=True)
class Match(Generic[_K, _T]):
    identity: _K
    before: _T
    after: _T
    before_parent: _K | None
    after_parent: _K | None

    @property
    def reparented(self) -> bool:
        return self.before_parent != self.after_parent


@dataclass(frozen=True)
class Matches(Generic[_K, _T]):
    inserted: tuple[_T, ...]
    removed: tuple[_T, ...]
    matched: tuple[Match[_K, _T], ...]

    @cached_property
    def _index(self) -> dict[_K, Match[_K, _T]]:
        return {pair.identity: pair for pair in self.matched}

    def lookup(self, identity: _K) -> Match[_K, _T]:
        try:
            return self._index[identity]
        except KeyError:
            raise LookupError(f"No match for {identity}") from None


class TreeIndex(Generic[_K, _T]):
    def __init__(
        self,
        root: _T,
        identity: Callable[[_T], _K],
        children: Callable[[_T], Iterable[_T]],
    ) -> None:
        self.nodes: dict[_K, _T] = {}
        self.parents: dict[_K, _K | None] = {}

        def visit(item: _T, parent: _K | None) -> None:
            key = identity(item)
            if key in self.nodes:
                raise ValueError(f"Duplicate occurrence identity {key}")
            self.nodes[key] = item
            self.parents[key] = parent
            for child in children(item):
                visit(child, key)

        visit(root, None)

    def match(self, other: TreeIndex[_K, _T]) -> Matches[_K, _T]:
        """Preserve traversal order on the source side for all shared occurrences."""
        return Matches(
            tuple(v for k, v in other.nodes.items() if k not in self.nodes),
            tuple(v for k, v in self.nodes.items() if k not in other.nodes),
            tuple(
                Match(k, v, other.nodes[k], self.parents[k], other.parents[k])
                for k, v in self.nodes.items()
                if k in other.nodes
            ),
        )

"""Join two occurrence trees by identity, independently of their parentage."""

from __future__ import annotations

from collections.abc import Callable, Hashable, Iterable, Iterator
from typing import Generic, TypeVar

_K = TypeVar("_K", bound=Hashable)
_T = TypeVar("_T")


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

    def match(
        self, other: TreeIndex[_K, _T]
    ) -> Iterator[tuple[_K, _T | None, _T | None]]:
        """Preserve original traversal order, followed by additions in their new order."""
        for key, old in self.nodes.items():
            yield key, old, other.nodes.get(key)
        for key, new in other.nodes.items():
            if key not in self.nodes:
                yield key, None, new

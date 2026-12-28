"""Select occurrences in the syntax tree before any measurement or rendering."""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Hashable, Iterator
from dataclasses import dataclass
from typing import Literal, Union

from .expressions import (
    Delimited,
    MathExpr,
    Matrix,
    Named,
    Path,
    Row,
    Script,
    Symbol,
    linear_text,
    unwrapped,
)
from .parser import parse_math

# One occurrence can span several adjacent siblings. Each path is local
# to one expression, never a term identity across versions.
Match = tuple[Path, ...]


def signature(item: MathExpr) -> Hashable:
    """Compare mathematical structure independently of author-supplied keys."""
    item = unwrapped(item)
    if isinstance(item, Symbol):
        return item
    detail: Hashable = None
    if isinstance(item, Script):
        detail = item.lower is not None
    elif isinstance(item, Matrix):
        detail = len(item.rows)
    elif isinstance(item, Delimited):
        detail = (item.left, item.right)
    return type(item), detail, tuple(map(signature, item.children))


class MathSelection(ABC):
    """A reusable term query with one-based occurrence selection."""

    @staticmethod
    def term(name: str) -> MathSelection:
        """Select the expression carrying a particular term key."""
        return _Term(name)

    @staticmethod
    def expression(
        pattern: str | MathExpr, *, occurrence: int | Literal["all"] | None = None
    ) -> MathSelection:
        """Find a subtree or consecutive run of row atoms in source order."""
        return _Expression(
            parse_math(pattern) if isinstance(pattern, str) else pattern, occurrence
        )

    @abstractmethod
    def resolve(self, expression: MathExpr) -> tuple[Match, ...]:
        """Return disjoint occurrences in expression order."""


@dataclass(frozen=True)
class _Term(MathSelection):
    name: str

    def resolve(self, expression: MathExpr) -> tuple[Match, ...]:
        matches = tuple(
            (path,)
            for path, item in expression.walk()
            if isinstance(item, Named) and item.name == self.name
        )
        if len(matches) != 1:
            raise ValueError(f"Expected a unique math term {self.name!r}")
        return matches


@dataclass(frozen=True)
class _Expression(MathSelection):
    pattern: MathExpr
    occurrence: int | Literal["all"] | None

    def __post_init__(self) -> None:
        if not isinstance(self.pattern, MathExpr):
            raise TypeError("Expected a mathematical expression or notation")
        which = self.occurrence
        if which not in (None, "all") and (type(which) is not int or which < 1):
            raise ValueError("Expected a one-based occurrence or 'all'")

    def resolve(self, expression: MathExpr) -> tuple[Match, ...]:
        pattern = unwrapped(self.pattern)
        target = signature(pattern)
        span = tuple(map(signature, pattern.items)) if isinstance(pattern, Row) else ()

        def find(item: MathExpr, path: Path) -> Iterator[Match]:
            if signature(item) == target:
                yield (path,)
                return
            if isinstance(item, Row) and span:
                keys = tuple(map(signature, item.items))
                i = 0
                while i < len(keys):
                    if keys[i : i + len(span)] == span:
                        yield tuple((*path, i + j) for j in range(len(span)))
                        i += len(span)
                    else:
                        yield from find(item.items[i], (*path, i))
                        i += 1
            else:
                for i, child in enumerate(item.children):
                    yield from find(child, (*path, i))

        found = tuple(find(expression, ()))
        which = self.occurrence
        if not found or (isinstance(which, int) and which > len(found)):
            raise ValueError(
                f"Math selection {linear_text(pattern)!r} not found (occurrence {which or 1})"
            )
        if which is None and len(found) > 1:
            raise ValueError(
                f"Ambiguous math selection {linear_text(pattern)!r}, specify occurrence"
            )
        return (found[which - 1],) if isinstance(which, int) else found


Selection = Union[str, MathExpr, MathSelection]


def resolve(expression: MathExpr, selection: Selection) -> tuple[Match, ...]:
    query = (
        selection
        if isinstance(selection, MathSelection)
        else MathSelection.expression(selection)
    )
    return query.resolve(expression)

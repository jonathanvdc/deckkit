"""Select occurrences in the syntax tree before any measurement or rendering."""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Iterator
from dataclasses import dataclass
from typing import Literal, Union

from .expressions import (
    MathExpr,
    Named,
    Path,
    Row,
    linear_text,
    signature,
    unwrapped,
)
from .parser import parse_math

# One occurrence can span several adjacent siblings. Each path is local
# to one expression, never a term identity across versions.
Match = tuple[Path, ...]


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
        """Find a subtree or consecutive run of row atoms in tree order."""
        return _Expression(
            parse_math(pattern) if isinstance(pattern, str) else pattern, occurrence
        )

    def resolve(self, expression: MathExpr) -> tuple[Match, ...]:
        """Validate the paths returned by a selector, including custom queries."""
        groups = self.select(expression)
        if not isinstance(groups, tuple) or not groups:
            raise ValueError("A math selection must contain at least one match")
        paths = {path for path, _ in expression.walk()}
        previous: Path | None = None
        for group in groups:
            if not isinstance(group, tuple) or not group:
                raise ValueError("A math match must contain at least one path")
            for path in group:
                if (
                    not isinstance(path, tuple)
                    or any(type(i) is not int for i in path)
                    or path not in paths
                ):
                    raise ValueError(f"Invalid math selection path {path!r}")
                if previous is not None and (
                    path <= previous or path[: len(previous)] == previous
                ):
                    raise ValueError("Math matches must be disjoint and in tree order")
                previous = path
        return groups

    @abstractmethod
    def select(self, expression: MathExpr) -> tuple[Match, ...]:
        """Return disjoint occurrences in expression order."""


@dataclass(frozen=True)
class _Term(MathSelection):
    name: str

    def select(self, expression: MathExpr) -> tuple[Match, ...]:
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

    def select(self, expression: MathExpr) -> tuple[Match, ...]:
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

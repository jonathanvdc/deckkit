"""Compare outer math atoms while retaining the structure inside each one."""

from __future__ import annotations

from collections.abc import Hashable
from dataclasses import dataclass
from functools import cached_property
from typing import Literal

from .._sequence_matching import MatchItem, match_sequence, moved_indices
from .expressions import (
    MathExpr,
    Named,
    Path,
    Row,
    Symbol,
    signature,
    term_paths,
    unwrapped,
)

MathChangeKind = Literal["added", "removed", "moved", "edited"]


@dataclass(frozen=True)
class TermReference:
    """One indivisible term and its path in this particular expression."""

    path: Path
    expression: MathExpr

    @property
    def key(self) -> str | None:
        return self.expression.name if isinstance(self.expression, Named) else None

    def _item(self) -> MatchItem[Hashable]:
        return MatchItem(self.key, signature(self.expression))


def _terms(expr: MathExpr | None) -> tuple[TermReference, ...]:
    if expr is None:
        return ()
    if not isinstance(expr, Row):
        return (TermReference((), expr),)
    terms = []
    for i, item in enumerate(expr.items):
        base = unwrapped(item)
        if isinstance(base, Symbol) and base.kind == "space":
            continue
        terms.append(TermReference((i,), item))
    return tuple(terms)


@dataclass(frozen=True)
class TermChange:
    before: TermReference | None
    after: TermReference | None
    kinds: frozenset[MathChangeKind]


@dataclass(frozen=True)
class MathComparison:
    """Align equal outer atoms, respecting explicit identities across edits."""

    before: MathExpr | None
    after: MathExpr

    def __post_init__(self) -> None:
        if self.before is not None:
            term_paths(self.before)
        term_paths(self.after)

    @cached_property
    def alignment(self) -> tuple[TermChange, ...]:
        before, after = _terms(self.before), _terms(self.after)
        old = tuple(t._item() for t in before)
        new = tuple(t._item() for t in after)
        matches = match_sequence(old, new)
        moved = moved_indices(matches)
        changes = []
        for i, term in enumerate(after):
            if i not in matches:
                changes.append(TermChange(None, term, frozenset({"added"})))
                continue
            index = matches[i]
            kinds: set[MathChangeKind] = set()
            if old[index].body != new[i].body:
                kinds.add("edited")
            if i in moved:
                kinds.add("moved")
            changes.append(TermChange(before[index], term, frozenset(kinds)))
        used = set(matches.values())
        changes.extend(
            TermChange(term, None, frozenset({"removed"}))
            for i, term in enumerate(before)
            if i not in used
        )
        return tuple(changes)

    @property
    def changes(self) -> tuple[TermChange, ...]:
        return tuple(pair for pair in self.alignment if pair.kinds)

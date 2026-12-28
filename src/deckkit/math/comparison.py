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
from .notation import operand_owners

MathChangeKind = Literal["added", "removed", "moved", "edited"]


@dataclass(frozen=True)
class TermReference:
    """A motion unit covering one subtree or a contiguous operator and operand."""

    path: Path
    expression: MathExpr
    count: int = 1

    @property
    def paths(self) -> tuple[Path, ...]:
        if self.count == 1:
            return (self.path,)
        return tuple((self.path[0] + i,) for i in range(self.count))

    def relative(self, path: Path) -> Path | None:
        """Project a style from the complete equation into this term."""
        if not path or not self.path:
            return path
        index = path[0] - self.path[0]
        if 0 <= index < self.count:
            return path[1:] if self.count == 1 else (index, *path[1:])
        return None

    @property
    def key(self) -> str | None:
        item = self.expression if self.count == 1 else self.expression.children[0]
        return item.name if isinstance(item, Named) else None

    def _item(self) -> MatchItem[Hashable]:
        return MatchItem(self.key, signature(self.expression))


def _terms(expr: MathExpr | None) -> tuple[TermReference, ...]:
    if expr is None:
        return ()
    if not isinstance(expr, Row):
        return (TermReference((), expr),)
    terms = []
    starts = [i for i, owner in enumerate(operand_owners(expr)) if owner is None]
    for i, stop in zip(starts, (*starts[1:], len(expr.items))):
        item = expr.items[i]
        base = unwrapped(item)
        if isinstance(base, Symbol) and base.kind == "space":
            continue
        if stop > i + 1:
            item = Row(*expr.items[i:stop])
        terms.append(TermReference((i,), item, stop - i))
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

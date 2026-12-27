"""Identity-aware comparisons of two immutable code documents."""

from __future__ import annotations

from bisect import bisect_left
from dataclasses import dataclass
from functools import cached_property
from typing import Literal

from ._line_matching import line_body, match_lines
from .code_document import CodeDocument, CodeLine

CodeChangeKind = Literal["added", "removed", "moved", "edited", "reindented"]
Side = Literal["before", "after"]


@dataclass(frozen=True)
class LineReference:
    """One-based location and source on one side of a comparison."""

    number: int
    line: CodeLine


@dataclass(frozen=True)
class LineChange:
    """A matched pair, an insertion or a deletion. A move can also be an edit."""

    before: LineReference | None
    after: LineReference | None
    kinds: frozenset[CodeChangeKind]

    def on(self, side: Side) -> LineReference | None:
        if side not in ("before", "after"):
            raise ValueError("Choose the before or after side")
        return self.before if side == "before" else self.after


def _moved(matches: dict[int, int]) -> set[int]:
    """Keep a longest order-preserving subsequence stationary."""
    tails: list[int] = []
    ends: list[int] = []
    previous: dict[int, int] = {}
    for new, old in sorted(matches.items()):
        i = bisect_left(tails, old)
        if i:
            previous[new] = ends[i - 1]
        if i == len(tails):
            tails.append(old)
            ends.append(new)
        else:
            tails[i] = old
            ends[i] = new
    moved = set(matches)
    if ends:
        current = ends[-1]
        while True:
            moved.remove(current)
            if current not in previous:
                break
            current = previous[current]
    return moved


def _kinds(old: CodeLine, new: CodeLine, moved: bool) -> frozenset[CodeChangeKind]:
    kinds: set[CodeChangeKind] = set()
    if moved:
        kinds.add("moved")
    if line_body(old) != line_body(new):
        kinds.add("edited")
    if old.text.removesuffix(line_body(old)) != new.text.removesuffix(line_body(new)):
        kinds.add("reindented")
    return frozenset(kinds)


@dataclass(frozen=True)
class CodeComparison:
    """Compare lines by declared keys, exact content and unambiguous edits."""

    before: CodeDocument
    after: CodeDocument

    @cached_property
    def alignment(self) -> tuple[LineChange, ...]:
        """All resulting rows in order, followed by removals in source order."""
        old = self.before.lines if self.before.text else ()
        new = self.after.lines if self.after.text else ()
        matches = match_lines(old, new)
        moved = _moved(matches)
        rows = []
        for j, line in enumerate(new):
            after = LineReference(j + 1, line)
            if j in matches:
                i = matches[j]
                rows.append(
                    LineChange(
                        LineReference(i + 1, old[i]),
                        after,
                        _kinds(old[i], line, j in moved),
                    )
                )
            else:
                rows.append(LineChange(None, after, frozenset({"added"})))
        used = set(matches.values())
        rows.extend(
            LineChange(LineReference(i + 1, line), None, frozenset({"removed"}))
            for i, line in enumerate(old)
            if i not in used
        )
        return tuple(rows)

    @cached_property
    def changes(self) -> tuple[LineChange, ...]:
        """Only the rows that changed."""
        return tuple(row for row in self.alignment if row.kinds)

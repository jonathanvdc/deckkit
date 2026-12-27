"""Identity-aware comparisons of two immutable code documents."""

from __future__ import annotations

from bisect import bisect_left
from collections.abc import Iterator
from dataclasses import dataclass
from functools import cached_property
from itertools import groupby
from typing import Literal, get_args

from ..selection import TextRange, TextSelection
from ._code_edits import CodeEditUnit, changed_fragments
from ._line_matching import match_lines
from .code_document import CodeDocument, CodeLine

CodeChangeKind = Literal["added", "removed", "moved", "edited", "reindented"]
CodeChangeSide = Literal["before", "after"]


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

    def __post_init__(self) -> None:
        if self.before is self.after is None:
            raise ValueError("A line change must contain at least one line")

    def on(self, side: CodeChangeSide) -> LineReference | None:
        _check_side(side)
        return self.before if side == "before" else self.after


def _check_side(side: CodeChangeSide) -> None:
    if side not in ("before", "after"):
        raise ValueError("Choose the before or after side")


def _rows(document: CodeDocument) -> tuple[CodeLine, ...]:
    if document.lines == (CodeLine(),):
        return ()
    return document.lines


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
    if old.body != new.body:
        kinds.add("edited")
    if old.indent != new.indent:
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
        old = _rows(self.before)
        new = _rows(self.after)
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

    def _selected(
        self, kinds: tuple[CodeChangeKind, ...], side: CodeChangeSide
    ) -> Iterator[tuple[LineReference, LineChange]]:
        _check_side(side)
        if any(k not in get_args(CodeChangeKind) for k in kinds):
            raise ValueError(f"Unknown code change kind in {kinds!r}")
        matches = [
            (ref, row)
            for row in self.changes
            if (not kinds or row.kinds.intersection(kinds))
            and (ref := row.on(side)) is not None
        ]
        yield from sorted(matches, key=lambda item: item[0].number)

    def lines(
        self, *kinds: CodeChangeKind, side: CodeChangeSide = "after"
    ) -> tuple[TextSelection, ...]:
        """A whole-line selection for each contiguous run on the requested side."""
        numbers = (ref.number for ref, _ in self._selected(kinds, side))
        groups = groupby(enumerate(numbers), lambda item: item[1] - item[0])
        result = []
        for _, group in groups:
            rows = [n for _, n in group]
            result.append(TextSelection.lines(rows[0], rows[-1]))
        return tuple(result)

    def ranges(
        self,
        *kinds: CodeChangeKind,
        side: CodeChangeSide = "after",
        unit: CodeEditUnit = "token",
    ) -> tuple[TextRange, ...]:
        """Select changed fragments in source order, omitting empty spans.

        Edits use token or grapheme boundaries. Other changes select the
        affected line contents, or leading whitespace for reindentations.
        """
        if unit not in ("token", "grapheme"):
            raise ValueError("Choose token or grapheme edits")
        source = (self.before if side == "before" else self.after).source
        result: list[TextRange] = []
        for ref, row in self._selected(kinds, side):
            start = source.starts[ref.number - 1]
            selected = row.kinds.intersection(kinds) if kinds else row.kinds
            length = len(ref.line.text)
            if "moved" in selected or row.before is None or row.after is None:
                if length:
                    result.append(TextRange(start, start + length))
                continue
            if "reindented" in selected:
                indent = len(ref.line.indent)
                if indent:
                    result.append(TextRange(start, start + indent))
            if "edited" in selected:
                result.extend(
                    changed_fragments(
                        row.before.line,
                        row.after.line,
                        unit,
                        before=side == "before",
                        offset=start,
                    )
                )
        return tuple(result)

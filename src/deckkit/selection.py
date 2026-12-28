"""Selections refer to authored source, before wrapping or tab expansion."""

from __future__ import annotations

from abc import ABC, abstractmethod
from bisect import bisect_left, bisect_right
from dataclasses import dataclass
from functools import cached_property
from typing import Literal, Union

from ._characters import grapheme_ends


def normalize_newlines(text: str) -> str:
    """Use a single LF for every authored line break, including the last."""
    return text.replace("\r\n", "\n").replace("\r", "\n")


class TextSelection(ABC):
    """A reusable query evaluated independently against each source version."""

    @staticmethod
    def range(start: int, end: int) -> TextRange:
        return TextRange(start, end)

    @staticmethod
    def literal(
        text: str, *, occurrence: int | Literal["all"] | None = None
    ) -> TextSelection:
        return _Literal(text, occurrence)

    @staticmethod
    def lines(first: int, last: int | None = None) -> TextSelection:
        """One-based inclusive logical lines."""
        return _Lines(first, first if last is None else last)

    @staticmethod
    def covering_lines(first: Selection, *others: Selection) -> TextSelection:
        """Select whole lines from the earliest through the last match."""
        return _CoveringLines((first, *others))

    @staticmethod
    def span(key: str) -> TextSelection:
        """Select a keyed TextSpan in the authored paragraph."""
        return _Span(key)

    @staticmethod
    def between(start: str, end: str) -> TextSelection:
        """Select between two named TextBoundary positions."""
        return _Between(start, end)

    def resolve(self, source: SourceIndex) -> ResolvedSelection:
        """Resolve and validate grapheme boundaries against this source."""
        return source.resolve(self)

    @abstractmethod
    def select(self, source: SourceIndex) -> ResolvedSelection:
        """Return proposed ranges or one inclusive line span for resolve() to check."""
        raise NotImplementedError


@dataclass(frozen=True)
class TextRange(TextSelection):
    """Zero-based Python offsets, including start and excluding end."""

    start: int
    end: int

    def __post_init__(self) -> None:
        if type(self.start) is not int or type(self.end) is not int:
            raise TypeError("TextRange offsets must be integers")
        if not 0 <= self.start < self.end:
            raise ValueError("TextRange requires 0 <= start < end")

    def select(self, source: SourceIndex) -> ResolvedSelection:
        return ResolvedSelection((self,))


@dataclass(frozen=True)
class ResolvedSelection:
    ranges: tuple[TextRange, ...]
    # Whole lines include empty rows, which cannot be represented by text slices.
    lines: tuple[int, int] | None = None

    def __post_init__(self) -> None:
        if any(a.end > b.start for a, b in zip(self.ranges, self.ranges[1:])):
            raise ValueError("Selection ranges must be disjoint and in source order")

    @cached_property
    def _starts(self) -> tuple[int, ...]:
        return tuple(r.start for r in self.ranges)

    @cached_property
    def _ends(self) -> tuple[int, ...]:
        return tuple(r.end for r in self.ranges)

    def intersecting(self, start: int, end: int) -> tuple[TextRange, ...]:
        """Source ranges that overlap the half-open interval, without clipping."""
        if end <= start:
            return ()
        return self.ranges[
            bisect_right(self._ends, start) : bisect_left(self._starts, end)
        ]

    def project(self, row: int, offset: int, length: int) -> ResolvedSelection | None:
        """Intersect with a piece of an authored row and rebase onto its text."""
        if self.lines:
            return (
                ResolvedSelection((), (1, 1))
                if self.lines[0] <= row <= self.lines[1]
                else None
            )
        clipped = tuple(
            TextRange(max(0, r.start - offset), min(length, r.end - offset))
            for r in self.intersecting(offset, offset + length)
        )
        return ResolvedSelection(clipped) if clipped else None


@dataclass(frozen=True)
class SourceIndex:
    text: str
    boundaries: tuple[tuple[str, int], ...] = ()
    keys: tuple[str | None, ...] = ()
    tokens: tuple[tuple[str, TextRange], ...] = ()
    spans: tuple[tuple[str, TextRange], ...] = ()

    @cached_property
    def starts(self) -> tuple[int, ...]:
        return (0, *(i + 1 for i, c in enumerate(self.text) if c == "\n"))

    @cached_property
    def ends(self) -> tuple[int, ...]:
        return tuple(grapheme_ends(self.text))

    @cached_property
    def positions(self) -> frozenset[int]:
        return frozenset((0, *self.ends))

    def boundary(self, name: str) -> int:
        try:
            return dict(self.boundaries)[name]
        except KeyError:
            raise ValueError(f"Unknown text boundary {name!r}") from None

    def line(self, key: str) -> int:
        if self.keys.count(key) != 1:
            raise ValueError(f"Expected one code line with key {key!r}")
        return self.keys.index(key) + 1

    def _lines(self, first: int, last: int) -> ResolvedSelection:
        if (
            type(first) is not int
            or type(last) is not int
            or not 1 <= first <= last <= len(self.starts)
        ):
            raise ValueError("Expected one-based lines within the source")
        start = self.starts[first - 1]
        end = self.starts[last] - 1 if last < len(self.starts) else len(self.text)
        return ResolvedSelection(
            (TextRange(start, end),) if end > start else (), (first, last)
        )

    def resolve(self, selection: Selection) -> ResolvedSelection:
        if isinstance(selection, str):
            selection = TextSelection.literal(selection)
        if not isinstance(selection, TextSelection):
            raise TypeError("Expected a string, TextRange or TextSelection")
        result = selection.select(self)
        if not isinstance(result, ResolvedSelection):
            raise TypeError("TextSelection.select must return a ResolvedSelection")
        if result.lines is not None:
            whole = self._lines(*result.lines)
            if result.ranges and result.ranges != whole.ranges:
                raise ValueError("Selection ranges must agree with the whole lines")
            result = whole
        if not result.ranges and not result.lines:
            raise ValueError("Selection did not match any source text")
        for r in result.ranges:
            if r.end > len(self.text):
                raise ValueError("TextRange extends beyond the source")
            if r.start not in self.positions or r.end not in self.positions:
                raise ValueError("Text ranges cannot split a grapheme")
        return result


Selection = Union[str, TextSelection]


@dataclass(frozen=True)
class _Literal(TextSelection):
    text: str
    occurrence: int | Literal["all"] | None

    def select(self, source: SourceIndex) -> ResolvedSelection:
        if not isinstance(self.text, str) or not self.text:
            raise ValueError("A text selection must not be empty")
        needle = normalize_newlines(self.text)
        which = self.occurrence
        if which not in (None, "all") and (type(which) is not int or which < 1):
            raise ValueError("Expected a one-based occurrence or 'all'")
        found = []
        end = 0
        while (start := source.text.find(needle, end)) >= 0:
            end = start + len(needle)
            found.append(TextRange(start, end))
            if which == len(found):
                return ResolvedSelection((found[-1],))
            if which is None and len(found) > 1:
                raise ValueError(
                    f"Ambiguous text selection {self.text!r}, specify occurrence"
                )
        if not found or isinstance(which, int):
            raise ValueError(
                f"Text selection {self.text!r} not found (occurrence {which or 1})"
            )
        return ResolvedSelection(tuple(found))


@dataclass(frozen=True)
class _Lines(TextSelection):
    first: int
    last: int

    def select(self, source: SourceIndex) -> ResolvedSelection:
        return ResolvedSelection((), (self.first, self.last))


@dataclass(frozen=True)
class _CoveringLines(TextSelection):
    parts: tuple[Selection, ...]

    def select(self, source: SourceIndex) -> ResolvedSelection:
        intervals = []
        for part in self.parts:
            selected = source.resolve(part)
            if selected.lines:
                intervals.append(selected.lines)
            else:
                intervals.append(
                    (
                        bisect_right(source.starts, selected.ranges[0].start),
                        bisect_left(source.starts, selected.ranges[-1].end),
                    )
                )
        return source._lines(min(a for a, _ in intervals), max(b for _, b in intervals))


@dataclass(frozen=True)
class _Span(TextSelection):
    key: str

    def select(self, source: SourceIndex) -> ResolvedSelection:
        try:
            return ResolvedSelection((dict(source.spans)[self.key],))
        except KeyError:
            raise ValueError(f"Unknown text span {self.key!r}") from None


@dataclass(frozen=True)
class _Between(TextSelection):
    start: str
    end: str

    def select(self, source: SourceIndex) -> ResolvedSelection:
        return ResolvedSelection(
            (TextRange(source.boundary(self.start), source.boundary(self.end)),)
        )


class CodeSelection:
    """Selections that need the line keys or syntax scopes of a code document."""

    @staticmethod
    def line(key: str | int) -> TextSelection:
        return _InLine(str(key), None)

    @staticmethod
    def within(key: str | int, selection: Selection) -> TextSelection:
        return _InLine(str(key), selection)

    @staticmethod
    def token(scope: str) -> TextSelection:
        return _Token(scope)


@dataclass(frozen=True)
class _InLine(TextSelection):
    key: str
    selection: Selection | None

    def select(self, source: SourceIndex) -> ResolvedSelection:
        row = source.line(self.key)
        line = source.resolve(TextSelection.lines(row))
        if self.selection is None:
            return line
        start = source.starts[row - 1]
        end = line.ranges[0].end if line.ranges else start
        local = SourceIndex(
            source.text[start:end],
            tokens=tuple(
                (scope, TextRange(r.start - start, r.end - start))
                for scope, r in source.tokens
                if start <= r.start and r.end <= end
            ),
        )
        selected = local.resolve(self.selection)
        return ResolvedSelection(
            tuple(TextRange(r.start + start, r.end + start) for r in selected.ranges),
            line.lines if selected.lines else None,
        )


@dataclass(frozen=True)
class _Token(TextSelection):
    scope: str

    def select(self, source: SourceIndex) -> ResolvedSelection:
        return ResolvedSelection(
            tuple(
                r
                for scope, r in source.tokens
                if scope == self.scope or scope.startswith(self.scope + ".")
            )
        )

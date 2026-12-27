"""Plan visual rows without rewriting authored source offsets."""

from __future__ import annotations

from bisect import bisect_left, bisect_right
from collections.abc import Callable, Iterable, Iterator, Sequence
from dataclasses import dataclass, field, replace
from functools import cached_property
from heapq import heappop, heappush
from typing import Protocol, TypeVar

from .units import Length, exceeds, pt


@dataclass(frozen=True)
class BreakPoint:
    """A possible break, with indentation relative to a preceding caret."""

    offset: int
    align: int
    columns: int = 0
    group: int | None = None

    def shifted(self, offset: int) -> BreakPoint:
        return replace(self, offset=self.offset + offset, align=self.align + offset)


@dataclass(frozen=True)
class Breaks:
    """An ordered set of possible break positions in one source."""

    points: tuple[BreakPoint, ...] = ()

    def __post_init__(self) -> None:
        points = tuple(sorted(self.points, key=lambda p: p.offset))
        if len({p.offset for p in points}) != len(points):
            raise ValueError("Duplicate code break position")
        object.__setattr__(self, "points", points)

    def __bool__(self) -> bool:
        return bool(self.points)

    @cached_property
    def offsets(self) -> tuple[int, ...]:
        return tuple(p.offset for p in self.points)

    def within(self, start: int, end: int) -> tuple[BreakPoint, ...]:
        return self.points[
            bisect_right(self.offsets, start) : bisect_left(self.offsets, end)
        ]

    def project(self, start: int, end: int) -> Breaks:
        return (
            Breaks(tuple(p.shifted(-start) for p in self.within(start, end)))
            if self
            else self
        )


NO_BREAKS = Breaks()


@dataclass(frozen=True)
class Row:
    start: int
    end: int
    indent: Length


@dataclass(frozen=True)
class RowMetrics:
    """A candidate fragment's width and source carets in that shaping context."""

    width: Length
    caret: Callable[[int], Length]


def plan_rows(
    start: int,
    end: int,
    breaks: Sequence[BreakPoint],
    limit: Length,
    measure: Callable[[int, int], RowMetrics],
    space: Length,
) -> tuple[Row, ...]:
    """Minimize overflow, then row count, then favor longer initial rows.

    Two prefixes are interchangeable if they reach the same break with
    the same indent, pending groups and alignment positions. Keep the
    better one and discard the other without enumerating full partitions.
    """
    if not breaks or not exceeds(measure(start, end).width, limit):
        return (Row(start, end, pt(0)),)
    first: dict[int, int] = {}
    last: dict[int, int] = {}
    for i, hint in enumerate(breaks):
        if hint.group is not None:
            first.setdefault(hint.group, i)
            last[hint.group] = i

    # Every completion after a break has a final fragment. Its width
    # without indentation is a lower bound, even for nonmonotone shaping.
    # A long indivisible suffix otherwise forces exploration of every
    # zero-overflow prefix when groups interleave.
    floor = float("inf")
    for hint in reversed(breaks):
        suffix = measure(hint.offset, end).width
        if not exceeds(suffix, limit):
            floor = 0
            break
        floor = min(floor, (suffix - limit).points ** 2)

    # Track a caret only as far as its last use.
    uses = {p.align: i for i, p in enumerate(breaks)}
    # A pending group still requires at least one further break. This
    # lower bound lets a short complete plan win without enumerating all
    # combinations of overlapping groups.
    initial = _State(0, pt(0), frozenset(), ())
    queue = [_Plan(0, 1, (), initial, ())]
    seen: set[_State] = set()

    while queue:
        plan = heappop(queue)
        state = plan.state
        if state is None:
            return plan.rows
        if state in seen:
            continue
        seen.add(state)
        i = state.index
        left = breaks[i - 1].offset if i else start
        for j in range(i, len(breaks) + 1):
            point = breaks[j] if j < len(breaks) else None
            right = point.offset if point else end
            following = None
            if point is not None and (
                point.group is not None
                and point.group not in state.active
                and first[point.group] != j
            ):
                continue
            metrics = measure(left, right)
            if point is not None:
                following = state.advance(j, point, left, metrics, space, uses, last)
            row = Row(left, right, state.indent)
            extent = state.indent + metrics.width
            excess = (extent - limit).points if exceeds(extent, limit) else 0
            heappush(queue, plan.append(row, following, excess, floor))
            # A longer fragment can be narrower due to contextual shaping.
            # Only a mandatory break can rule out every longer candidate.
            if point is not None and point.group in state.active:
                break
    raise AssertionError("A line always admits the unbroken layout")


@dataclass(frozen=True)
class _State:
    index: int
    indent: Length
    active: frozenset[int]
    references: tuple[tuple[int, Length], ...]

    def advance(
        self,
        index: int,
        point: BreakPoint,
        left: int,
        metrics: RowMetrics,
        space: Length,
        uses: dict[int, int],
        last: dict[int, int],
    ) -> _State:
        def caret(at: int) -> Length:
            if at <= left and self.index:
                return dict(self.references)[at]
            return self.indent + metrics.caret(at)

        group = point.group
        active = self.active
        if group is not None:
            active = active | {group} if index < last[group] else active - {group}
        refs = tuple(
            (k, caret(k))
            for k, until in uses.items()
            if k <= point.offset and until > index
        )
        return _State(
            index + 1, caret(point.align) + space * point.columns, active, refs
        )


@dataclass(frozen=True, order=True)
class _Plan:
    """Ordered by a lower bound on the cost of completing a row prefix."""

    estimate: float
    min_rows: int
    order: tuple[int, ...]
    state: _State | None = field(compare=False)
    rows: tuple[Row, ...] = field(compare=False)
    overflow: float = field(default=0, compare=False)

    def append(
        self, row: Row, state: _State | None, excess: float, floor: float
    ) -> _Plan:
        remaining = 0 if state is None else 1 + len(state.active)
        overflow = self.overflow + excess**2
        return _Plan(
            overflow + (floor if state else 0),
            len(self.rows) + 1 + remaining,
            (*self.order, -row.end),
            state,
            (*self.rows, row),
            overflow,
        )


class _Measured(Protocol):
    @property
    def width(self) -> Length: ...


_Piece = TypeVar("_Piece", bound=_Measured)


def _words(
    parts: Iterable[tuple[bool, _Piece]],
) -> Iterator[tuple[_Piece | None, list[_Piece]]]:
    """A word can span many shaped pieces. Preserve its first preceding space."""
    separator: _Piece | None = None
    word: list[_Piece] = []
    for space, piece in parts:
        if not space:
            word.append(piece)
            continue
        if word:
            yield separator, word
            word = []
            separator = piece
    if word:
        yield separator, word


def wrap_words(
    parts: Iterable[tuple[bool, _Piece]], limit: Length
) -> Iterator[tuple[_Piece | None, list[_Piece]]]:
    """Pack whole words, retaining a dropped space for each continuation.

    Each input pairs a collapsible-space flag with a shaped fragment. Reuse
    its actual advance even when adjacent fragments have different fonts.
    """
    trimmed: _Piece | None = None
    row: list[_Piece] = []
    width = pt(0)
    for separator, word in _words(parts):
        advance = sum((item.width for item in word), pt(0))
        if separator is not None:
            if exceeds(width + separator.width + advance, limit):
                yield trimmed, row
                trimmed = separator
                row, width = [], pt(0)
            else:
                row.append(separator)
                width += separator.width
        row.extend(word)
        width += advance
    yield trimmed, row

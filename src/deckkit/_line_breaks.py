"""Plan visual rows without rewriting authored source offsets."""

from __future__ import annotations

from bisect import bisect_left, bisect_right
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass, field, replace
from functools import cached_property
from heapq import heapify, heappop, heappush
from typing import Protocol, TypeVar

from ._characters import word_parts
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
    *,
    monotone_widths: bool = False,
) -> tuple[Row, ...]:
    """Minimize overflow, then row count, then favor longer initial rows.

    Two prefixes are interchangeable if they reach the same break with
    the same indent, pending groups and alignment positions. Keep the
    better one and discard the other without enumerating full partitions.

    Set monotone_widths only when extending a fragment to the right
    cannot make it narrower (e.g. independently shaped advances).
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

    def search(*, require_fit: bool) -> tuple[Row, ...] | None:
        # A pending group still requires at least one further break. This
        # lower bound lets a short complete plan win without enumerating all
        # combinations of overlapping groups.
        initial = _State(0, pt(0), frozenset(), ())
        queue = [_Plan(0, 1, (), initial, ())]
        seen: set[_State] = set()
        pending: dict[_State | None, _Plan] = {initial: queue[0]}

        while queue:
            # A series of ever cheaper prefixes can leave stale entries in
            # the heap. Compact only once they outnumber the live plans.
            if len(queue) > 2 * len(pending) + 64:
                queue = list(pending.values())
                heapify(queue)
            plan = heappop(queue)
            state = plan.state
            if state is None:
                return plan.rows
            if pending.get(state) is not plan:
                continue
            del pending[state]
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
                extent = state.indent + metrics.width
                excess = (extent - limit).points if exceeds(extent, limit) else 0
                if require_fit and excess:
                    break
                if point is not None:
                    following = state.advance(
                        j, point, left, metrics, space, uses, last
                    )
                row = Row(left, right, state.indent)
                # Prefix costs are comparable only at identical continuation
                # states, including alignment references and pending groups.
                candidate = plan.append(row, following, excess, floor)
                previous = pending.get(following)
                if following not in seen and (previous is None or candidate < previous):
                    pending[following] = candidate
                    heappush(queue, candidate)
                # A longer fragment can be narrower due to contextual shaping.
                # Only a mandatory break can rule out every longer candidate.
                if point is not None and point.group in state.active:
                    break
        return None

    # For additive advances, a fitting layout can usually be found by
    # exploring just the few fragments that fit one row at each break.
    # If none exists, consider the full set to minimize unavoidable overflow.
    if monotone_widths and not floor:
        fitting = search(require_fit=True)
        if fitting is not None:
            return fitting
    best = search(require_fit=False)
    if best is not None:
        return best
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


_Sample = TypeVar("_Sample")


def fitting_prefix(
    first: int,
    last: int,
    measure: Callable[[int, int], _Sample],
    fits: Callable[[_Sample], bool],
) -> tuple[int, _Sample]:
    """Find a fitting prefix and its measurement on a nonempty interval.

    If no prefix fits, return the start and the first indivisible unit.
    Bracket the break locally. Testing the entire remaining suffix for every
    line can require quadratic work in a narrow frame.
    """
    if first >= last:
        raise ValueError("Expected at least one candidate")
    lo = first
    initial = min(first + 8, last)
    hi = initial
    sample = measure(first, hi)
    best = sample
    while fits(sample):
        lo, best = hi, sample
        if hi == last:
            return hi, best
        hi = min(last, first + 2 * (hi - first))
        sample = measure(first, hi)
    rejected = {hi}
    while hi - lo > 1:
        mid = (lo + hi) // 2
        sample = measure(first, mid)
        if fits(sample):
            lo, best = mid, sample
        else:
            hi = mid
            rejected.add(mid)
    # Adding a character can complete a ligature and shrink a prefix.
    # Check nearby skipped boundaries without scanning the entire suffix.
    # An overflow on the first unit merits checking the whole initial bracket.
    through = initial if lo == first else min(last, lo + 4)
    for end in range(through, lo + 1, -1):
        if end not in rejected:
            candidate = measure(first, end)
            if fits(candidate):
                return end, candidate
    return lo, best if lo > first else sample


class _Measured(Protocol):
    @property
    def width(self) -> Length: ...


_Line = TypeVar("_Line", bound=_Measured)


def wrap_words(
    source: str,
    limit: Length,
    shape: Callable[[str, tuple[int, ...]], _Line],
    *,
    offset: int = 0,
) -> Iterator[tuple[int | None, _Line]]:
    """Shape whole candidate lines so kerning across spaces survives wrapping.

    Offsets map display characters back to the source. Each continuation
    also retains the omitted space for editable reflow and selection.
    """
    parts = []
    ends: list[int] = []
    offsets: list[int] = []
    for a, b, space in word_parts(source):
        if space:
            continue
        if ends:
            parts.append(" ")
            offsets.append(offsets[-1] + 1)
        parts.append(source[a:b])
        offsets.extend(range(offset + a + 1, offset + b + 1))
        ends.append(len(offsets))
    text = "".join(parts)
    if not ends:
        yield None, shape("", ())
        return

    def measure(first: int, stop: int) -> _Line:
        start = ends[first - 1] + 1 if first else 0
        end = ends[stop - 1]
        return shape(text[start:end], tuple(offsets[start:end]))

    first = 0
    while first < len(ends):
        stop, row = fitting_prefix(
            first, len(ends), measure, lambda r: not exceeds(r.width, limit)
        )
        yield offsets[ends[first - 1]] if first else None, row
        first = max(first + 1, stop)

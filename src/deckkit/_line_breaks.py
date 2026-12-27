"""Plan visual rows without rewriting authored source offsets."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace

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
class Row:
    start: int
    end: int
    indent: Length


def plan_rows(
    start: int,
    end: int,
    breaks: Sequence[BreakPoint],
    limit: Length,
    measure: Callable[[int, int, int], Length],
    space: Length,
) -> tuple[Row, ...]:
    """Minimize overflow, then row count, then favor longer initial rows.

    Two prefixes are interchangeable if they reach the same break with
    the same indent, pending groups and alignment positions. Keep the
    better one and discard the other without enumerating full partitions.
    """
    if not breaks or not exceeds(measure(start, end, end), limit):
        return (Row(start, end, pt(0)),)
    first: dict[int, int] = {}
    last: dict[int, int] = {}
    for i, hint in enumerate(breaks):
        if hint.group is not None:
            first.setdefault(hint.group, i)
            last[hint.group] = i

    # Track a caret only as far as its last use.
    uses = {p.align: i for i, p in enumerate(breaks)}
    prefixes: list[dict[_State, _Plan]] = [{} for _ in range(len(breaks) + 1)]
    prefixes[0][_State(pt(0), frozenset(), ())] = _Plan((), 0)
    best: _Plan | None = None
    for i, choices in enumerate(prefixes):
        left = breaks[i - 1].offset if i else start
        for state, plan in choices.items():

            def caret(
                at: int, right: int, left: int = left, state: _State = state
            ) -> Length:
                if at <= left and left != start:
                    return dict(state.references)[at]
                return state.indent + measure(left, right, at)

            for j in range(i, len(breaks) + 1):
                point = breaks[j] if j < len(breaks) else None
                right = point.offset if point else end
                extent = state.indent + measure(left, right, right)
                overflow = (extent - limit).points if exceeds(extent, limit) else 0
                trial = _Plan(
                    (*plan.rows, Row(left, right, state.indent)),
                    plan.overflow + overflow**2,
                )
                if point is None:
                    if best is None or trial.cost < best.cost:
                        best = trial
                    break
                group = point.group
                forced = group is not None and group in state.active
                if group is None or forced or first[group] == j:
                    active = state.active
                    if group is not None:
                        active = (
                            active | {group} if j < last[group] else active - {group}
                        )
                    refs = tuple(
                        (k, caret(k, right))
                        for k, until in uses.items()
                        if k <= right and until > j
                    )
                    next_state = _State(
                        caret(point.align, right) + space * point.columns, active, refs
                    )
                    row = prefixes[j + 1]
                    if next_state not in row or trial.cost < row[next_state].cost:
                        row[next_state] = trial
                if forced:
                    break
                if best and trial.overflow > best.overflow:
                    break
    assert best is not None
    return best.rows


@dataclass(frozen=True)
class _State:
    indent: Length
    active: frozenset[int]
    references: tuple[tuple[int, Length], ...]


@dataclass(frozen=True)
class _Plan:
    rows: tuple[Row, ...]
    overflow: float

    @property
    def cost(self) -> tuple[float, int, tuple[int, ...]]:
        return self.overflow, len(self.rows), tuple(-r.end for r in self.rows)

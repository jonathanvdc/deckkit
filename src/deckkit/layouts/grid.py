"""Shared column sizing and row placement for grids and tables."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from math import isfinite

from ..geometry import RelativePoint
from ..layout import (
    LayoutChild,
    LayoutContext,
    LayoutOverflow,
    LayoutPlan,
    Placement,
    ProposedSize,
)
from ..units import Length, pt, require_length

_EPSILON = pt(1e-6)


@dataclass(frozen=True)
class ColumnWidth:
    """Bounds, preferred width and share of extra width for a column."""

    minimum: Length = pt(0)
    ideal: Length | None = None
    maximum: Length | None = None
    weight: float = 0

    def __post_init__(self) -> None:
        for length in (self.minimum, self.ideal, self.maximum):
            if length is not None:
                require_length(length)
                if length < pt(0):
                    raise ValueError("Column widths must be nonnegative")
        if self.maximum is not None and self.maximum < self.minimum:
            raise ValueError("Column maximum must be at least its minimum")
        if self.ideal is not None and (
            self.ideal < self.minimum
            or (self.maximum is not None and self.ideal > self.maximum)
        ):
            raise ValueError("Column ideal must be within its width limits")
        if not isfinite(self.weight) or self.weight < 0:
            raise ValueError("Column weight must be finite and nonnegative")


@dataclass(frozen=True)
class _SpanWidth:
    start: int
    end: int
    minimum: Length
    ideal: Length


def _fit_spans(
    widths: list[Length],
    maximums: Sequence[Length | None],
    spans: Sequence[tuple[int, int, Length]],
) -> list[Length]:
    if not spans:
        return widths
    # A span constrains the difference between two column boundaries.
    # Propagate lower bounds forward and upper bounds backward so overlapping
    # spans can share width. The least feasible boundaries minimize total width.
    edges = [(i, i + 1, width) for i, width in enumerate(widths)]
    edges.extend(spans)
    edges.extend(
        (i + 1, i, -limit) for i, limit in enumerate(maximums) if limit is not None
    )
    boundaries = [pt(0)] * (len(widths) + 1)
    for _ in boundaries:
        changed = False
        for start, end, width in edges:
            bound = boundaries[start] + width
            if bound > boundaries[end] + _EPSILON:
                boundaries[end] = bound
                changed = True
        if not changed:
            return [end - start for start, end in zip(boundaries, boundaries[1:])]
    raise AssertionError("Infeasible column widths")


def _resolve_column_widths(
    columns: Sequence[Length | ColumnWidth],
    natural: Sequence[Length],
    required: Sequence[Length],
    proposal: ProposedSize,
    *,
    spacing: Length = pt(0),
    spans: Sequence[_SpanWidth] = (),
    minimum_only: bool = False,
) -> list[Length]:
    minimums = []
    ideals = []
    maximums: list[Length | None] = []
    for column, preferred, minimum in zip(columns, natural, required):
        if isinstance(column, Length):
            ideal = column
            maximum: Length | None = column
        else:
            minimum = max(column.minimum, minimum)
            ideal = max(minimum, column.ideal or preferred)
            maximum = column.maximum
            if maximum is not None:
                ideal = min(ideal, maximum)
        if ideal + _EPSILON < minimum:
            raise LayoutOverflow(None, (ideal, pt(0)), (minimum, None))
        minimums.append(ideal if isinstance(column, Length) else minimum)
        ideals.append(ideal)
        maximums.append(maximum)

    required_spans = []
    preferred_spans = []
    for span in spans:
        limits = maximums[span.start : span.end]
        ideal = max(span.minimum, span.ideal)
        if all(limit is not None for limit in limits):
            maximum = sum((limit for limit in limits if limit is not None), pt(0))
            if span.minimum > maximum + _EPSILON:
                raise LayoutOverflow(
                    None, (maximum, proposal.height or pt(0)), (span.minimum, None)
                )
            ideal = min(ideal, maximum)
        required_spans.append((span.start, span.end, span.minimum))
        preferred_spans.append((span.start, span.end, ideal))
    minimums = _fit_spans(minimums, maximums, required_spans)
    if minimum_only:
        return minimums
    # Use a feasible preferred arrangement as the other end of interpolation.
    # When spans move width among columns, both endpoints still honor the
    # required constraints.
    widths = _fit_spans(ideals, maximums, preferred_spans)
    if proposal.width is None:
        return widths
    gaps = spacing * max(0, len(columns) - 1)
    floor = sum(minimums, gaps)
    if floor > proposal.width + _EPSILON:
        raise LayoutOverflow(
            None, (proposal.width, proposal.height or pt(0)), (floor, None)
        )
    preferred = sum(widths, gaps)
    if preferred > proposal.width:
        slack = preferred - floor
        fraction = max(0.0, (proposal.width - floor) / slack) if slack else 0.0
        return [lo + (hi - lo) * fraction for lo, hi in zip(minimums, widths)]

    # Redistribute shares when a growing column reaches its maximum.
    extra = proposal.width - preferred
    growing = {
        index: column
        for index, column in enumerate(columns)
        if isinstance(column, ColumnWidth) and column.weight > 0
    }
    while growing and extra > _EPSILON:
        weight = sum(column.weight for column in growing.values())
        for index, column in tuple(growing.items()):
            share = extra * (column.weight / weight)
            if column.maximum is not None and widths[index] + share >= column.maximum:
                extra -= column.maximum - widths[index]
                widths[index] = column.maximum
                del growing[index]
                break
        else:
            for index, column in growing.items():
                widths[index] += extra * (column.weight / weight)
            break
    return widths


@dataclass(frozen=True)
class _CellArea:
    x: Length
    width: Length
    alignment: RelativePoint
    leading: Length = pt(0)
    top: Length = pt(0)
    horizontal_padding: Length = pt(0)
    vertical_padding: Length = pt(0)


def _measure_grid_row(
    children: Sequence[LayoutChild], areas: Sequence[_CellArea], width: Length
) -> LayoutPlan:
    plans = []
    height = pt(0)
    for child, area in zip(children, areas):
        inner_width = max(pt(0), area.width - area.horizontal_padding)
        plan = child.measure(ProposedSize(width=inner_width))
        outer_height = plan.height + area.vertical_padding
        if plan.width > inner_width + _EPSILON:
            raise LayoutOverflow(
                child.identity,
                (area.width, outer_height),
                (plan.width + area.horizontal_padding, None),
            )
        plans.append(plan)
        height = max(height, outer_height)
    placements = tuple(
        Placement(
            child,
            plan,
            area.x
            + area.leading
            + (area.width - area.horizontal_padding - plan.width) * area.alignment.x,
            area.top
            + (height - area.vertical_padding - plan.height) * area.alignment.y,
        )
        for child, area, plan in zip(children, areas, plans)
    )
    return LayoutPlan(width, height, placements)


@dataclass(frozen=True)
class _GridSlot:
    start: int
    end: int
    alignment: RelativePoint
    contributes_width: bool


@dataclass(frozen=True)
class GridLayout:
    columns: tuple[Length | ColumnWidth, ...]
    rows: tuple[tuple[_GridSlot, ...], ...]
    horizontal_spacing: Length
    vertical_spacing: Length

    def measure(
        self,
        proposal: ProposedSize,
        children: Sequence[LayoutChild],
        context: LayoutContext,
    ) -> LayoutPlan:
        slots = (slot for row in self.rows for slot in row)
        natural = [pt(0)] * len(self.columns)
        minimums = natural.copy()
        spans = []
        for child, slot in zip(children, slots):
            if not slot.contributes_width:
                continue
            ideal = child.measure(ProposedSize()).width
            try:
                minimum = child.measure(ProposedSize(width=pt(0))).width
            except LayoutOverflow:
                # Some views require a usable proposal. Their ideal size is
                # a conservative floor when they cannot answer a zero probe.
                minimum = ideal
            index = slot.start
            count = slot.end - index
            if count == 1:
                minimums[index] = max(minimums[index], minimum)
                natural[index] = max(natural[index], ideal)
            else:
                gaps = (count - 1) * self.horizontal_spacing
                spans.append(
                    _SpanWidth(
                        index,
                        slot.end,
                        max(pt(0), minimum - gaps),
                        max(pt(0), ideal - gaps),
                    )
                )
        widths = _resolve_column_widths(
            self.columns,
            natural,
            minimums,
            proposal,
            spacing=self.horizontal_spacing,
            spans=spans,
            minimum_only=proposal.width == pt(0),
        )
        offsets = [pt(0)]
        for width in widths:
            offsets.append(offsets[-1] + width + self.horizontal_spacing)
        extent = offsets[-1] - self.horizontal_spacing if widths else pt(0)
        placements: list[Placement] = []
        index = 0
        y = pt(0)
        for row in self.rows:
            areas = [
                _CellArea(
                    offsets[slot.start],
                    offsets[slot.end] - offsets[slot.start] - self.horizontal_spacing,
                    slot.alignment,
                )
                for slot in row
            ]
            end = index + len(row)
            plan = _measure_grid_row(children[index:end], areas, extent)
            placements.extend(
                Placement(p.child, p.plan, p.x, p.y + y) for p in plan.placements
            )
            index = end
            y += plan.height + self.vertical_spacing
        return LayoutPlan(
            extent, max(pt(0), y - self.vertical_spacing), tuple(placements)
        )

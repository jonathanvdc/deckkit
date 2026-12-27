"""Shared column sizing and row placement for grids and tables."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from math import isfinite
from typing import Union

from ...geometry import RelativePoint
from ...units import FractionalWidth, Length, pt, require_length
from .. import (
    LayoutCapabilities,
    LayoutChild,
    LayoutContext,
    LayoutOverflow,
    LayoutPlan,
    MeasurementEnvironment,
    Placement,
    ProposedSize,
)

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


ColumnSpec = Union[Length, ColumnWidth, FractionalWidth]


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
    shares: Sequence[float],
    unit: Length | None = None,
) -> tuple[list[Length], float]:
    """Return the tightest widths and the slope of total width per share."""
    if not spans:
        return widths, 0.0
    # A span constrains the difference between two column boundaries.
    # Propagate lower bounds forward and upper bounds backward so overlapping
    # spans can share width. The least feasible boundaries minimize total width.
    edges = []
    for i, (width, limit, share) in enumerate(zip(widths, maximums, shares)):
        # With a pinned share size both bounds move together. Track the
        # slope of each active bound along with its position.
        if unit is not None and share:
            width = limit = unit * share
        else:
            share = 0.0
        edges.append((i, i + 1, width, share))
        if limit is not None:
            edges.append((i + 1, i, -limit, -share))
    edges.extend((start, end, size, 0.0) for start, end, size in spans)
    boundaries = [pt(0)] * (len(widths) + 1)
    slopes = [0.0] * len(boundaries)
    for _ in boundaries:
        changed = False
        for start, end, width, slope in edges:
            bound = boundaries[start] + width
            if bound > boundaries[end] + _EPSILON:
                boundaries[end] = bound
                slopes[end] = slopes[start] + slope
                changed = True
        if not changed:
            return [
                end - start for start, end in zip(boundaries, boundaries[1:])
            ], slopes[-1]
    raise AssertionError("Infeasible column widths")


def _fit_columns(
    widths: list[Length],
    maximums: Sequence[Length | None],
    spans: Sequence[tuple[int, int, Length]],
    shares: Sequence[float],
    *,
    minimum: bool = False,
) -> list[Length]:
    """Find the width of one share that fits each cell and spanning cell."""
    if not any(shares):
        return _fit_spans(widths, maximums, spans, shares)[0]

    # Resolve spans containing only ordinary columns first. For other spans,
    # subtract the ordinary columns before dividing by the shares they cover.
    ordinary = [(a, b, size) for a, b, size in spans if not any(shares[a:b])]
    base, _ = _fit_spans(widths, maximums, ordinary, shares)
    unit = max(width / share for width, share in zip(widths, shares) if share)
    lower = unit
    for start, end, size in spans:
        count = sum(shares[start:end])
        if not count:
            continue
        others = [i for i in range(start, end) if not shares[i]]
        reserved = sum((base[i] for i in others), pt(0))
        unit = max(unit, (size - reserved) / count)
        # An uncapped content column can absorb the entire span.
        capacity = sum((maximums[i] or size for i in others), pt(0))
        lower = max(lower, (size - capacity) / count)
    result = [unit * share if share else width for width, share in zip(base, shares)]
    if not minimum or lower >= unit:
        return result

    # In a tight mixed span, growing a content column can save space across
    # all fractional columns. Total width is the maximum of linear bounds.
    # Start at the smallest possible share. While the total is decreasing,
    # intersect its active bound with the rising bound from the other end.
    rising = sum(shares)
    intercept = sum(result, pt(0)) - unit * rising
    value = lower
    while True:
        sizes, slope = _fit_spans(widths, maximums, spans, shares, value)
        total = sum(sizes, pt(0))
        if slope == 0 or (value == lower and slope > 0):
            return sizes
        if slope < 0:
            falling = slope
            offset = total - slope * value
        else:
            rising = slope
            intercept = total - slope * value
        crossing = (offset - intercept) / (rising - falling)
        if total <= intercept + rising * crossing + _EPSILON:
            return sizes
        value = crossing


def _resolve_column_widths(
    columns: Sequence[ColumnSpec],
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
    shares = [c.shares if isinstance(c, FractionalWidth) else 0.0 for c in columns]
    # Only ratios matter. Keep the size of a share in the range of the layout.
    scale = max(shares, default=0.0)
    if scale:
        shares = [share / scale for share in shares]
    for column, preferred, minimum in zip(columns, natural, required):
        if isinstance(column, Length):
            ideal = column
            maximum: Length | None = column
        elif isinstance(column, FractionalWidth):
            # Under a finite proposal, content-sized columns get their
            # preferred width before fractional columns divide the rest.
            ideal = max(preferred, minimum) if proposal.width is None else minimum
            maximum = None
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
        if proposal.width is not None and any(shares[span.start : span.end]):
            ideal = span.minimum
        if all(limit is not None for limit in limits):
            maximum = sum((limit for limit in limits if limit is not None), pt(0))
            if span.minimum > maximum + _EPSILON:
                raise LayoutOverflow(
                    None,
                    (maximum, proposal.length("height") or pt(0)),
                    (span.minimum, None),
                )
            ideal = min(ideal, maximum)
        required_spans.append((span.start, span.end, span.minimum))
        preferred_spans.append((span.start, span.end, ideal))
    if minimum_only:
        return _fit_columns(minimums, maximums, required_spans, shares, minimum=True)
    # Use a feasible preferred arrangement as the other end of interpolation.
    # When spans move width among columns, both endpoints still honor the
    # required constraints.
    widths = _fit_columns(ideals, maximums, preferred_spans, shares)
    available = proposal.length("width")
    if available is None:
        return widths
    gaps = spacing * max(0, len(columns) - 1)
    preferred = sum(widths, gaps)
    if any(shares) and preferred <= available:
        extra = (available - preferred) / sum(shares)
        return [width + extra * share for width, share in zip(widths, shares)]
    minimums = _fit_columns(minimums, maximums, required_spans, shares, minimum=True)
    floor = sum(minimums, gaps)
    if floor > available + _EPSILON:
        raise LayoutOverflow(
            None, (available, proposal.length("height") or pt(0)), (floor, None)
        )
    if preferred > available:
        slack = preferred - floor
        # An exact fit can land just over the proposal after rounding.
        if slack <= _EPSILON:
            return minimums
        fraction = max(0.0, (available - floor) / slack)
        return [lo + (hi - lo) * fraction for lo, hi in zip(minimums, widths)]

    # Redistribute shares when a growing column reaches its maximum.
    extra = available - preferred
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


def _cell_widths(child: LayoutChild) -> tuple[Length, Length]:
    """Measure the preferred and minimum widths before adding cell padding."""
    ideal = child.measure(ProposedSize()).geometry.fitting_bounds.width
    try:
        minimum = child.measure(ProposedSize(width=pt(0))).geometry.fitting_bounds.width
    except LayoutOverflow:
        # Some views cannot answer a zero-width probe.
        minimum = ideal
    return ideal, minimum


def _measure_grid_row(
    children: Sequence[LayoutChild],
    areas: Sequence[_CellArea],
    width: Length,
    *,
    environment: MeasurementEnvironment | None = None,
) -> LayoutPlan:
    plans = []
    height = pt(0)
    for child, area in zip(children, areas):
        inner_width = max(pt(0), area.width - area.horizontal_padding)
        plan = child.measure(ProposedSize(width=inner_width), environment=environment)
        outer_height = plan.height + area.vertical_padding
        if plan.geometry.fitting_bounds.width > inner_width + _EPSILON:
            raise LayoutOverflow(
                child.identity,
                (area.width, outer_height),
                (plan.geometry.fitting_bounds.width + area.horizontal_padding, None),
            )
        plans.append(plan)
        height = max(height, outer_height)
    placements = []
    for child, plan, area in zip(children, plans, areas):
        offset = plan.geometry.aligned(
            area.width - area.horizontal_padding,
            height - area.vertical_padding,
            area.alignment,
        )
        placements.append(
            Placement(
                child, plan, area.x + area.leading + offset.x, area.top + offset.y
            )
        )
    return LayoutPlan.box(width, height, tuple(placements))


@dataclass(frozen=True)
class _GridSlot:
    start: int
    end: int
    alignment: RelativePoint
    contributes_width: bool


@dataclass(frozen=True)
class GridLayout:
    capabilities = staticmethod(LayoutCapabilities.combining)

    columns: tuple[ColumnSpec, ...]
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
            ideal, minimum = _cell_widths(child)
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
            minimum_only=proposal.length("width") == pt(0),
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
                Placement(p.child, p.measurement, p.x, p.y + y) for p in plan.placements
            )
            index = end
            y += plan.height + self.vertical_spacing
        return LayoutPlan.box(
            extent, max(pt(0), y - self.vertical_spacing), tuple(placements)
        )

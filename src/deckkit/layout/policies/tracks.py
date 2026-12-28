"""Shared column sizing and row placement for grids and tables."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from functools import cached_property
from typing import Union

from ...geometry import Point, RelativePoint
from ...units import (
    POINT_TOLERANCE,
    FractionalWidth,
    Length,
    exceeds,
    pt,
    require_length,
    require_nonnegative,
)
from .. import (
    LayoutChild,
    LayoutDimension,
    LayoutOverflow,
    LayoutPlan,
    LayoutRejection,
    LayoutSize,
    LayoutValueKey,
    Measurement,
    MeasurementEnvironment,
    ProposedSize,
)
from ..placement import VerticalAlignment, guide_offsets
from ..provenance import ProposalBinding
from ._distribution import distribute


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
        require_nonnegative(self.weight, "Column weight")


ColumnSpec = Union[Length, ColumnWidth, FractionalWidth]


def require_column_spec(spec: ColumnSpec) -> None:
    if not isinstance(spec, (ColumnWidth, FractionalWidth)):
        require_length(spec)
        if spec < pt(0):
            raise ValueError("Column widths must be nonnegative")


@dataclass(frozen=True)
class TrackRequirement:
    start: int
    end: int
    minimum: LayoutDimension
    ideal: LayoutDimension

    def __post_init__(self) -> None:
        if any(
            isinstance(i, bool) or not isinstance(i, int)
            for i in (self.start, self.end)
        ):
            raise TypeError("Column indices must be integers")
        if self.start < 0 or self.end <= self.start:
            raise ValueError("A track requirement must cover at least one column")
        for width in (self.minimum, self.ideal):
            if not isinstance(width, LayoutDimension):
                raise TypeError("Column requirements need LayoutDimension inputs")
            if width.axis != "width" or width.value < pt(0):
                raise ValueError("Column requirements must be nonnegative widths")

    @classmethod
    def for_cell(
        cls,
        child: LayoutChild,
        start: int,
        end: int,
        *,
        padding: Length = pt(0),
        keep_together: bool = False,
    ) -> TrackRequirement:
        """Probe intrinsic content once for both grid and table columns."""

        # Intrinsic probes are advisory. Even a height rejection can go
        # away at the allocated width, e.g. after reflowing a chart legend.
        # Never use a nested failure's demand as the cell's own minimum.
        def probe(width: Length | None = None) -> LayoutDimension | None:
            result = child.probe(ProposedSize(width=width))
            return None if isinstance(result, LayoutRejection) else result.size.width

        preferred = probe()
        minimum = (preferred if keep_together else probe(pt(0))) or (
            preferred.constant(pt(0), "unknown minimum")
            if preferred
            else LayoutDimension("width", pt(0))
        )
        ideal = preferred or minimum
        if padding != pt(0):
            minimum = minimum.adding(padding, "padding")
            ideal = ideal.adding(padding, "padding")
        return cls(start, end, minimum, ideal)


@dataclass(frozen=True)
class TrackAllocation:
    """Resolved column widths and gaps, including each sizing calculation."""

    dimensions: tuple[LayoutDimension, ...]
    spacing: Length = pt(0)

    def __post_init__(self) -> None:
        if self.spacing < pt(0) or any(
            d.axis != "width" or d.value < pt(0) for d in self.dimensions
        ):
            raise ValueError("Tracks require nonnegative widths and spacing")

    def bound(self, binding: ProposalBinding) -> TrackAllocation:
        return TrackAllocation(
            tuple(d.bound(binding) for d in self.dimensions), self.spacing
        )

    @cached_property
    def _positions(self) -> tuple[tuple[Length, ...], LayoutDimension]:
        return LayoutDimension.spaced("width", self.dimensions, self.spacing)

    @property
    def extent(self) -> LayoutDimension:
        return self._positions[1]

    def origin(self, index: int) -> Length:
        if index < 0:
            raise IndexError("Invalid column index")
        return self._positions[0][index]

    def span(self, start: int, end: int) -> LayoutDimension:
        """Width of the half-open column interval, including interior gaps."""
        if not 0 <= start < end <= len(self.dimensions):
            raise IndexError("Invalid column span")
        if end == start + 1:
            return self.dimensions[start]
        if start == 0 and end == len(self.dimensions):
            return self.extent
        return LayoutDimension.spaced(
            "width", self.dimensions[start:end], self.spacing
        )[1]


ResolvedTracks = LayoutValueKey("columns", TrackAllocation, bind=TrackAllocation.bound)


def resolve_tracks(
    columns: Sequence[ColumnSpec],
    requirements: Sequence[TrackRequirement],
    proposal: ProposedSize,
    *,
    spacing: Length = pt(0),
) -> TrackAllocation:
    """Resolve intrinsic and spanning requirements, then distribute the offered width."""
    require_length(spacing)
    for column in columns:
        require_column_spec(column)
    limits = _collect_requirements(columns, requirements, proposal, spacing)
    widths = _allocate(columns, limits, proposal, spacing)
    return TrackAllocation(tuple(widths), spacing)


def _total(widths: Sequence[LayoutDimension]) -> LayoutDimension:
    return LayoutDimension.total("width", widths)


def _widest(*widths: LayoutDimension) -> LayoutDimension:
    return LayoutDimension.maximum("width", widths)


def _fit_spans(
    widths: list[LayoutDimension],
    maximums: Sequence[LayoutDimension | None],
    spans: Sequence[tuple[int, int, LayoutDimension]],
    shares: Sequence[float],
    unit: LayoutDimension | None = None,
) -> tuple[list[LayoutDimension], float]:
    """Return the tightest widths and the slope of total width per share."""
    if not spans:
        return widths, 0.0
    # A span constrains the difference between two column boundaries.
    # Propagate lower bounds forward and upper bounds backward so overlapping
    # spans can share width. The least feasible boundaries minimize total width.
    edges = []
    limits = []
    for i, (width, limit, share) in enumerate(zip(widths, maximums, shares)):
        # With a pinned share size both bounds move together. Track the
        # slope of each active bound along with its position.
        if unit is not None and share:
            width = limit = unit * share
        else:
            share = 0.0
        limits.append((width, limit))
        edges.append((i, i + 1, width, share))
        if limit is not None:
            edges.append((i + 1, i, limit * -1, -share))
    edges.extend((start, end, size, 0.0) for start, end, size in spans)
    boundaries = [LayoutDimension("width", pt(0))] * (len(widths) + 1)
    slopes = [0.0] * len(boundaries)
    for _ in boundaries:
        changed = False
        for start, end, width, slope in edges:
            bound = boundaries[start] + width
            if exceeds(bound.value, boundaries[end].value):
                boundaries[end] = bound
                slopes[end] = slopes[start] + slope
                changed = True
        if not changed:
            # Cancellation when subtracting two large boundaries can turn
            # a pinned zero into a negative width. Restore the original
            # bound (and its derivation) whenever it is active.
            sizes = []
            for i, (minimum, maximum) in enumerate(limits):
                size = boundaries[i + 1] - boundaries[i]
                if size.value <= minimum.value:
                    size = minimum
                elif maximum is not None and size.value >= maximum.value:
                    size = maximum
                sizes.append(size)
            return sizes, slopes[-1]
    raise AssertionError("Infeasible column widths")


def _fit_columns(
    widths: list[LayoutDimension],
    maximums: Sequence[LayoutDimension | None],
    spans: Sequence[tuple[int, int, LayoutDimension]],
    shares: Sequence[float],
    *,
    minimum: bool = False,
) -> list[LayoutDimension]:
    """Find the width of one share that fits each cell and spanning cell."""
    if not any(shares):
        return _fit_spans(widths, maximums, spans, shares)[0]

    # Resolve spans containing only ordinary columns first. For other spans,
    # subtract the ordinary columns before dividing by the shares they cover.
    ordinary = [(a, b, size) for a, b, size in spans if not any(shares[a:b])]
    base, _ = _fit_spans(widths, maximums, ordinary, shares)
    unit = _widest(*(width / share for width, share in zip(widths, shares) if share))
    lower = unit
    for start, end, size in spans:
        count = sum(shares[start:end])
        if not count:
            continue
        others = [i for i in range(start, end) if not shares[i]]
        reserved = _total([base[i] for i in others])
        unit = _widest(unit, (size - reserved) / count)
        # An uncapped content column can absorb the entire span.
        capacity = _total([maximums[i] or size for i in others])
        lower = _widest(lower, (size - capacity) / count)
    result = [unit * share if share else width for width, share in zip(base, shares)]
    if not minimum or lower.value >= unit.value:
        return result

    # In a tight mixed span, growing a content column can save space across
    # all fractional columns. Total width is the maximum of linear bounds.
    # Start at the smallest possible share. While the total is decreasing,
    # intersect its active bound with the rising bound from the other end.
    rising = sum(shares)
    intercept = _total(result) - unit * rising
    value = lower
    while True:
        sizes, slope = _fit_spans(widths, maximums, spans, shares, value)
        total = _total(sizes)
        if slope == 0 or (value == lower and slope > 0):
            return sizes
        if slope < 0:
            falling = slope
            offset = total - value * slope
        else:
            rising = slope
            intercept = total - value * slope
        # The mathematical crossing is feasible, but cancellation near
        # a boundary can place it just outside the share interval.
        crossing = ((offset - intercept) / (rising - falling)).clamped(
            lower.value, unit.value
        )
        if total.value <= intercept.value + rising * crossing.value + POINT_TOLERANCE:
            return sizes
        value = crossing


@dataclass(frozen=True)
class _TrackConstraints:
    minimums: tuple[LayoutDimension, ...]
    ideals: tuple[LayoutDimension, ...]
    maximums: tuple[LayoutDimension | None, ...]
    spans: tuple[TrackRequirement, ...]
    shares: tuple[float, ...]

    def solve(self, *, minimum: bool) -> list[LayoutDimension]:
        """Find one feasible endpoint of the interpolation range."""
        widths = self.minimums if minimum else self.ideals
        spans = [
            (s.start, s.end, s.minimum if minimum else s.ideal) for s in self.spans
        ]
        return _fit_columns(
            list(widths), self.maximums, spans, self.shares, minimum=minimum
        )


def _collect_requirements(
    columns: Sequence[ColumnSpec],
    requirements: Sequence[TrackRequirement],
    proposal: ProposedSize,
    spacing: Length,
) -> _TrackConstraints:
    if spacing < pt(0):
        raise ValueError("Track spacing must be nonnegative")
    natural: list[list[LayoutDimension]] = [[] for _ in columns]
    required: list[list[LayoutDimension]] = [[] for _ in columns]
    spans = []
    for demand in requirements:
        if not isinstance(demand, TrackRequirement):
            raise TypeError("Expected a TrackRequirement")
        if demand.end > len(columns):
            raise ValueError("Track requirement extends beyond the columns")
        start, end = demand.start, demand.end
        if end == start + 1:
            natural[start].append(demand.ideal)
            required[start].append(demand.minimum)
        else:
            gaps = (end - start - 1) * spacing
            spans.append(
                TrackRequirement(
                    start,
                    end,
                    demand.minimum.subtracting(gaps, "spacing").clamped(minimum=pt(0)),
                    demand.ideal.subtracting(gaps, "spacing").clamped(minimum=pt(0)),
                )
            )
    minimums = []
    ideals = []
    maximums: list[LayoutDimension | None] = []
    shares = [c.shares if isinstance(c, FractionalWidth) else 0.0 for c in columns]
    # Only ratios matter. Keep the size of a share in the range of the layout.
    scale = max(shares, default=0.0)
    if scale:
        shares = [share / scale for share in shares]
    for column, preferences, needs in zip(columns, natural, required):
        preferred = _widest(*preferences)
        minimum = _widest(*needs)
        maximum = None
        if isinstance(column, Length):
            ideal = maximum = proposal.fixed("width", column, "fixed column")
        elif isinstance(column, FractionalWidth):
            # Under a finite proposal, content-sized columns get their
            # preferred width before fractional columns divide the rest.
            ideal = _widest(preferred, minimum) if proposal.width is None else minimum
        else:
            minimum = _widest(
                proposal.fixed("width", column.minimum, "column minimum"), minimum
            )
            if column.ideal is not None:
                preferred = proposal.fixed("width", column.ideal, "ideal column")
            ideal = _widest(minimum, preferred)
            if column.maximum is not None:
                maximum = proposal.fixed("width", column.maximum, "column maximum")
                ideal = LayoutDimension.minimum("width", (ideal, maximum))
        if exceeds(minimum.value, ideal.value):
            raise LayoutOverflow(ideal, minimum)
        minimums.append(ideal if isinstance(column, Length) else minimum)
        ideals.append(ideal)
        maximums.append(maximum)

    bounded_spans = []
    for span in spans:
        limits = maximums[span.start : span.end]
        ideal = _widest(span.minimum, span.ideal)
        if proposal.width is not None and any(shares[span.start : span.end]):
            ideal = span.minimum
        if all(limit is not None for limit in limits):
            maximum = _total([limit for limit in limits if limit is not None])
            if exceeds(span.minimum.value, maximum.value):
                raise LayoutOverflow(maximum, span.minimum)
            ideal = LayoutDimension.minimum("width", (ideal, maximum))
        bounded_spans.append(
            TrackRequirement(span.start, span.end, span.minimum, ideal)
        )
    return _TrackConstraints(
        tuple(minimums),
        tuple(ideals),
        tuple(maximums),
        tuple(bounded_spans),
        tuple(shares),
    )


def _allocate(
    columns: Sequence[ColumnSpec],
    limits: _TrackConstraints,
    proposal: ProposedSize,
    spacing: Length,
) -> list[LayoutDimension]:
    if proposal.length("width") == pt(0):
        return limits.solve(minimum=True)
    widths = limits.solve(minimum=False)
    shares = limits.shares
    available = proposal.width
    if available is None:
        return widths
    gaps = spacing * max(0, len(columns) - 1)
    preferred = _total([proposal.fixed("width", gaps, "spacing"), *widths]).labeled(
        "preferred width"
    )
    if any(shares) and preferred.value <= available.value:
        extra = (available - preferred) / sum(shares)
        return [
            width + extra * share if share else width
            for width, share in zip(widths, shares)
        ]
    minimums = limits.solve(minimum=True)
    floor = _total([proposal.fixed("width", gaps, "spacing"), *minimums])
    if exceeds(floor.value, available.value):
        raise LayoutOverflow(available, floor)
    if preferred.value > available.value:
        slack = preferred.value - floor.value
        # An exact fit can land just over the proposal after rounding.
        if slack <= POINT_TOLERANCE:
            return minimums
        return [
            lo.interpolated(hi, at=available, start=floor, end=preferred)
            if lo != hi
            else lo
            for lo, hi in zip(minimums, widths)
        ]

    extra = available - preferred
    if extra.value > POINT_TOLERANCE:
        growing = {
            i: column.weight
            for i, column in enumerate(columns)
            if isinstance(column, ColumnWidth) and column.weight > 0
        }

        def grow(
            i: int, offer: LayoutDimension
        ) -> tuple[LayoutDimension, LayoutDimension]:
            cap = limits.maximums[i]
            if cap is not None and widths[i].value + offer.value >= cap.value:
                return cap - widths[i], cap
            return offer, widths[i] + offer.labeled("extra width")

        for i, width in distribute(extra, growing, grow).items():
            widths[i] = width
    return widths


@dataclass(frozen=True)
class CellArea:
    x: Length
    width: LayoutDimension
    alignment: RelativePoint
    leading: Length = pt(0)
    top: Length = pt(0)
    horizontal_padding: Length = pt(0)
    vertical_padding: Length = pt(0)

    def offset(self, plan: Measurement, height: Length) -> Point:
        aligned = plan.geometry.aligned(
            self.width.value - self.horizontal_padding,
            height - self.vertical_padding,
            self.alignment,
        )
        return Point(self.x + self.leading + aligned.x, self.top + aligned.y)


def cell_height(plan: Measurement) -> LayoutDimension:
    """The unpadded row demand, including content outside the allocation."""
    allocated = plan.allocation.height
    required = plan.size.height
    return required if exceeds(required.value, allocated.value) else allocated


def measure_grid_row(
    children: Sequence[LayoutChild],
    areas: Sequence[CellArea],
    width: LayoutDimension,
    *,
    environment: MeasurementEnvironment | None = None,
    vertical_alignment: VerticalAlignment | None = None,
) -> LayoutPlan:
    plans = []
    heights = []
    for child, area in zip(children, areas):
        inner_width = area.width
        if area.horizontal_padding != pt(0):
            inner_width = inner_width.subtracting(
                area.horizontal_padding, "padding"
            ).clamped(minimum=pt(0))
        plan = child.measure(ProposedSize(width=inner_width), environment=environment)
        outer_height = cell_height(plan)
        if area.vertical_padding != pt(0):
            outer_height = outer_height.adding(area.vertical_padding, "padding")
        if exceeds(plan.size.width.value, inner_width.value):
            raise LayoutOverflow(
                area.width,
                plan.size.width.adding(area.horizontal_padding, "padding"),
                owner=child.view_identity,
            )
        plans.append(plan)
        heights.append(outer_height)
    placements = []
    if vertical_alignment is None:
        height = LayoutDimension.maximum("height", heights)
        for plan, area in zip(plans, areas):
            offset = area.offset(plan, height.value)
            placements.append(plan.place(offset.x, offset.y))
    else:
        # Start with the child's own row demand. Padding and any fitting
        # overhang contribute to the guide's position within that box.
        starts = [
            area.offset(plan, h.value) for area, plan, h in zip(areas, plans, heights)
        ]
        shifts = guide_offsets(
            {
                i: origin.y + plan.result.vertical_guide(vertical_alignment)
                for i, (origin, plan) in enumerate(zip(starts, plans))
            }
        )
        for i, (plan, origin) in enumerate(zip(plans, starts)):
            if shifts[i].points:
                heights[i] = heights[i].adding(shifts[i], "guide offset")
            placements.append(plan.place(origin.x, origin.y + shifts[i]))
        height = LayoutDimension.maximum("height", heights)
    return LayoutPlan.enclosing(LayoutSize(width, height), placements)

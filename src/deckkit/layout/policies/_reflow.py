"""Refine intrinsic width demands when a grid is too tall for its proposal."""

from __future__ import annotations

from collections.abc import Iterator, Sequence
from dataclasses import dataclass, replace

from ...units import POINT_TOLERANCE, Length, exceeds, pt
from .. import LayoutChild, LayoutDimension, LayoutRejection, ProposedSize
from .tracks import TrackAllocation, TrackRequirement, cell_height

# Limit full track solves even when many rows could absorb the reduction.
_MAX_INDIVIDUAL_ROWS = 8


@dataclass(frozen=True)
class ReflowCell:
    row: int
    child: LayoutChild
    requirement: TrackRequirement
    guide_shift: Length = pt(0)

    def _height(self, width: LayoutDimension) -> Length | None:
        # Match measure_grid_row: only width is proposed. Giving a child
        # a height limit here could select a different layout or font size.
        plan = self.child.probe(ProposedSize(width))
        if isinstance(plan, LayoutRejection) or not plan.fits(ProposedSize(width)):
            return None
        return cell_height(plan).value + self.guide_shift

    def width_for_height(
        self, limit: Length | None, current: LayoutDimension, tolerance: Length
    ) -> TrackRequirement | None:
        """Find a tested sufficient width, preserving the original ideal."""
        requirement = self.requirement
        low = requirement.minimum
        if not exceeds(requirement.ideal.value, low.value):
            return requirement

        def fits(width: LayoutDimension) -> bool:
            height = self._height(width)
            return height is not None and (limit is None or not exceeds(height, limit))

        if fits(low):
            return requirement
        if fits(current):
            high = current
        elif current != requirement.ideal and fits(requirement.ideal):
            high = requirement.ideal
        else:
            return None
        # Ordinary wrapping is a step function. A custom layout need not
        # be monotone, so this is a bounded heuristic, never a proof of fit.
        for _ in range(48):
            if high.value - low.value <= tolerance:
                break
            middle = low.constant((low.value + high.value) / 2, "reflow probe")
            if fits(middle):
                high = middle
            else:
                low = middle
        return replace(requirement, minimum=high.labeled("width for row height"))


def _row_limits(
    heights: Sequence[Length], savings: Sequence[Length], excess: Length | None
) -> Iterator[tuple[Length | None, ...]]:
    """Try sharing the reduction first, then a single row where possible."""
    if excess is None or excess <= pt(0):
        # A cell can overflow inside a fixed-height frame even when the
        # complete grid fits its own offer.
        yield tuple(heights)
        # Let neighboring cells wrap into any spare space. The complete
        # grid must still pass the final height check across all rows.
        if excess is None or excess < pt(0):
            yield tuple(h - excess if excess is not None else None for h in heights)
        return
    total = sum(savings, pt(0))
    if not total.points or exceeds(excess, total):
        return
    share = min(1.0, excess / total)
    shared = tuple(h - s * share for h, s in zip(heights, savings))
    yield shared
    if sum(s.points > 0 for s in savings) > 1:
        ranked = sorted(range(len(savings)), key=savings.__getitem__, reverse=True)
        for i in ranked[:_MAX_INDIVIDUAL_ROWS]:
            if exceeds(excess, savings[i]):
                break
            yield tuple(h - excess if i == j else h for j, h in enumerate(heights))
    if any(not s.points for s in savings) and exceeds(total, excess):
        # A row already at its shortest can give up a line if a neighbor
        # saves several. Verify the net effect on the assembled grid.
        yield tuple(h if s.points else None for h, s in zip(shared, savings))


def reflow_requirements(
    cells: Sequence[ReflowCell],
    tracks: TrackAllocation,
    heights: Sequence[Length],
    floors: Sequence[Length],
    excess: Length | None,
) -> Iterator[tuple[TrackRequirement, ...]]:
    """Offer additional minima to the ordinary track solver, row by row."""
    # Errors in distinct column minima can add up at an exact fit.
    tolerance = POINT_TOLERANCE / len(tracks.dimensions)
    natural = list(floors)
    widths = []
    for cell in cells:
        req = cell.requirement
        width = tracks.span(req.start, req.end)
        widths.append(width)
        upper = max(req.ideal, width, key=lambda d: d.value)
        height = cell._height(upper)
        if height is not None:
            natural[cell.row] = max(natural[cell.row], height)
    savings = tuple(max(pt(0), h - n) for h, n in zip(heights, natural))
    # Only shrinking rows have shared and solo targets. Rows that cannot
    # shrink have at most two targets (unchanged and unconstrained).
    results: dict[tuple[int, Length | None], TrackRequirement | None] = {}
    for limits in _row_limits(heights, savings, excess):
        adjusted = []
        for i, (cell, current) in enumerate(zip(cells, widths)):
            key = i, limits[cell.row]
            if key not in results:
                results[key] = cell.width_for_height(
                    limits[cell.row], current, tolerance
                )
            demand = results[key]
            if demand is None:
                break
            adjusted.append(demand)
        else:
            yield tuple(adjusted)

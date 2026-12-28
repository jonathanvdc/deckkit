"""Grid layout with sparse rows and spanning cells."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, replace

from ...geometry import RelativePoint
from ...units import Length, exceeds, pt
from .. import (
    LayoutChild,
    LayoutContext,
    LayoutDecisions,
    LayoutDependencies,
    LayoutDimension,
    LayoutOverflow,
    LayoutPlan,
    LayoutSize,
    LayoutValues,
    ProposedSize,
    VerticalAlignment,
)
from ._reflow import ReflowCell, reflow_requirements
from .tracks import (
    CellArea,
    ColumnSpec,
    ResolvedTracks,
    TrackAllocation,
    TrackRequirement,
    cell_height,
    measure_grid_row,
    resolve_tracks,
)


@dataclass(frozen=True)
class GridDecisions(LayoutDecisions):
    """Final track sizes in declaration order, excluding inter-cell spacing."""

    column_widths: tuple[Length, ...] = ()
    row_heights: tuple[Length, ...] = ()
    initial_widths: tuple[Length, ...] = ()
    initial_height: Length | None = None

    def detached(self) -> GridDecisions:
        return GridDecisions(
            column_widths=tuple(pt(w.points) for w in self.column_widths),
            row_heights=tuple(pt(h.points) for h in self.row_heights),
            initial_widths=tuple(pt(w.points) for w in self.initial_widths),
            initial_height=pt(self.initial_height.points)
            if self.initial_height is not None
            else None,
        )


@dataclass(frozen=True)
class _GridSlot:
    start: int
    end: int
    alignment: RelativePoint
    contributes_width: bool
    keep_together: bool = False


@dataclass(frozen=True)
class GridLayout:
    dependencies = staticmethod(LayoutDependencies.combining)

    columns: tuple[ColumnSpec, ...]
    rows: tuple[tuple[_GridSlot, ...], ...]
    horizontal_spacing: Length
    vertical_spacing: Length
    reflow: bool = False
    vertical_alignment: VerticalAlignment | None = None

    def measure(
        self,
        proposal: ProposedSize,
        children: Sequence[LayoutChild],
        context: LayoutContext,
    ) -> LayoutPlan:
        slots = ((i, slot) for i, row in enumerate(self.rows) for slot in row)
        cells = {}
        fixed = []
        for index, (child, (i, slot)) in enumerate(zip(children, slots)):
            # Fixed columns get a single measurement at the assigned width,
            # unless the author requires the unwrapped content to fit.
            if not slot.contributes_width or (
                not slot.keep_together
                and all(
                    isinstance(c, Length) for c in self.columns[slot.start : slot.end]
                )
            ):
                if self.reflow:
                    fixed.append((index, i))
                continue
            requirement = TrackRequirement.for_cell(
                child, slot.start, slot.end, keep_together=slot.keep_together
            )
            cells[index] = ReflowCell(i, child, requirement)

        def allocate(requirements: Sequence[TrackRequirement]) -> TrackAllocation:
            return resolve_tracks(
                self.columns, requirements, proposal, spacing=self.horizontal_spacing
            )

        initial = allocate([cell.requirement for cell in cells.values()])
        plan, decisions, rows = self._arrange(children, initial)
        height = plan.geometry.size.height.value
        limit = proposal.length("height")

        def fits(candidate: LayoutPlan) -> bool:
            if limit is not None and exceeds(
                candidate.geometry.size.height.value, limit
            ):
                return False
            return not any(p.result.overflow for p in candidate.placements)

        if (
            self.reflow
            # A zero width requests the intrinsic minimum.
            and proposal.width is not None
            and proposal.width.value > pt(0)
            and len(self.columns) > 1
            and not fits(plan)
        ):
            # Budget the initial alignment offsets when probing widths.
            # Guides can depend on wrapping, so verify the complete candidate.
            shifts = [
                max(pt(0), placement.y)
                if self.vertical_alignment is not None
                else pt(0)
                for row_plan in rows
                for placement in row_plan.placements
            ]
            floors = [pt(0)] * len(self.rows)
            for index, row in fixed:
                measured = plan.placements[index].measurement
                floors[row] = max(
                    floors[row], cell_height(measured).value + shifts[index]
                )
            original = decisions.column_widths
            for demands in reflow_requirements(
                [replace(cell, guide_shift=shifts[i]) for i, cell in cells.items()],
                initial,
                decisions.row_heights,
                floors,
                height - limit if limit is not None else None,
            ):
                try:
                    candidate = allocate(demands)
                    if candidate == initial:
                        continue
                    revised, sizes, _ = self._arrange(children, candidate)
                except LayoutOverflow:
                    continue
                # Only replace the ordinary plan with a verified fit.
                if fits(revised):
                    plan, decisions = revised, sizes
                    break
            decisions = replace(
                decisions, initial_widths=original, initial_height=height
            )
        return replace(plan, decisions=decisions)

    def _arrange(
        self, children: Sequence[LayoutChild], tracks: TrackAllocation
    ) -> tuple[LayoutPlan, GridDecisions, list[LayoutPlan]]:
        rows = []
        index = 0
        for row in self.rows:
            areas = [
                CellArea(
                    tracks.origin(slot.start),
                    tracks.span(slot.start, slot.end),
                    slot.alignment,
                )
                for slot in row
            ]
            end = index + len(row)
            rows.append(
                measure_grid_row(
                    children[index:end],
                    areas,
                    tracks.extent,
                    vertical_alignment=self.vertical_alignment,
                )
            )
            index = end
        origins, height = LayoutDimension.spaced(
            "height",
            [row.geometry.allocation.height for row in rows],
            self.vertical_spacing,
        )
        placements = tuple(
            replace(p, y=p.y + y)
            for plan, y in zip(rows, origins)
            for p in plan.placements
        )
        plan = LayoutPlan.enclosing(
            LayoutSize(tracks.extent, height),
            placements,
            values=LayoutValues().with_value(ResolvedTracks, tracks),
        )
        sizes = GridDecisions(
            column_widths=tuple(w.value for w in tracks.dimensions),
            row_heights=tuple(row.geometry.allocation.height.value for row in rows),
        )
        return plan, sizes, rows

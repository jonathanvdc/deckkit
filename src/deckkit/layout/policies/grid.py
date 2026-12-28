"""Grid layout with sparse rows and spanning cells."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, replace

from ...geometry import RelativePoint
from ...units import Length, pt
from .. import (
    LayoutChild,
    LayoutContext,
    LayoutDecisions,
    LayoutDependencies,
    LayoutDimension,
    LayoutPlan,
    LayoutSize,
    LayoutValues,
    ProposedSize,
)
from .tracks import (
    CellArea,
    ColumnSpec,
    ResolvedTracks,
    TrackRequirement,
    measure_grid_row,
    resolve_tracks,
)


@dataclass(frozen=True)
class GridDecisions(LayoutDecisions):
    """Final track sizes in declaration order, excluding inter-cell spacing."""

    column_widths: tuple[Length, ...] = ()
    row_heights: tuple[Length, ...] = ()

    def detached(self) -> GridDecisions:
        return GridDecisions(
            column_widths=tuple(pt(w.points) for w in self.column_widths),
            row_heights=tuple(pt(h.points) for h in self.row_heights),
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

    def measure(
        self,
        proposal: ProposedSize,
        children: Sequence[LayoutChild],
        context: LayoutContext,
    ) -> LayoutPlan:
        slots = (slot for row in self.rows for slot in row)
        requirements = []
        for child, slot in zip(children, slots):
            # A fixed span has no sizing choice. Measure its content once
            # at the assigned width, including all interior gaps.
            if not slot.contributes_width or (
                not slot.keep_together
                and all(
                    isinstance(column, Length)
                    for column in self.columns[slot.start : slot.end]
                )
            ):
                continue
            requirements.append(
                TrackRequirement.for_cell(
                    child, slot.start, slot.end, keep_together=slot.keep_together
                )
            )
        tracks = resolve_tracks(
            self.columns, requirements, proposal, spacing=self.horizontal_spacing
        )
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
            rows.append(measure_grid_row(children[index:end], areas, tracks.extent))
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
        return replace(
            plan,
            decisions=GridDecisions(
                column_widths=tuple(w.value for w in tracks.dimensions),
                row_heights=tuple(row.geometry.allocation.height.value for row in rows),
            ),
        )

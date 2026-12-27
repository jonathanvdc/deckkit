"""Grid layout with sparse rows and spanning cells."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, replace

from ...geometry import RelativePoint
from ...units import Length
from .. import (
    LayoutCapabilities,
    LayoutChild,
    LayoutContext,
    LayoutDimension,
    LayoutPlan,
    LayoutSize,
    ProposedSize,
)
from .tracks import (
    CellArea,
    ColumnSpec,
    TrackDemand,
    cell_widths,
    measure_grid_row,
    resolve_column_widths,
)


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
        demands = []
        for child, slot in zip(children, slots):
            if not slot.contributes_width:
                continue
            ideal, minimum = cell_widths(child)
            demands.append(TrackDemand(slot.start, slot.end, minimum, ideal))
        widths = resolve_column_widths(
            self.columns, demands, proposal, spacing=self.horizontal_spacing
        )
        offsets, extent = LayoutDimension.spaced(
            "width", widths, self.horizontal_spacing
        )
        rows = []
        index = 0
        for row in self.rows:
            areas = [
                CellArea(
                    offsets[slot.start],
                    widths[slot.start]
                    if slot.end == slot.start + 1
                    else LayoutDimension.spaced(
                        "width", widths[slot.start : slot.end], self.horizontal_spacing
                    )[1],
                    slot.alignment,
                )
                for slot in row
            ]
            end = index + len(row)
            rows.append(measure_grid_row(children[index:end], areas, extent))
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
        return LayoutPlan.enclosing(LayoutSize(extent, height), placements)

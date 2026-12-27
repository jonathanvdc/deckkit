"""Grid layout with sparse rows and spanning cells."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from ...geometry import RelativePoint
from ...units import Length, pt
from .. import (
    LayoutCapabilities,
    LayoutChild,
    LayoutContext,
    LayoutPlan,
    Placement,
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
        offsets = [pt(0)]
        for width in widths:
            offsets.append(offsets[-1] + width + self.horizontal_spacing)
        extent = offsets[-1] - self.horizontal_spacing if widths else pt(0)
        placements: list[Placement] = []
        index = 0
        y = pt(0)
        for row in self.rows:
            areas = [
                CellArea(
                    offsets[slot.start],
                    offsets[slot.end] - offsets[slot.start] - self.horizontal_spacing,
                    slot.alignment,
                )
                for slot in row
            ]
            end = index + len(row)
            plan = measure_grid_row(children[index:end], areas, extent)
            placements.extend(
                Placement(p.child, p.measurement, p.x, p.y + y) for p in plan.placements
            )
            index = end
            y += plan.height + self.vertical_spacing
        return LayoutPlan.box(
            extent, max(pt(0), y - self.vertical_spacing), tuple(placements)
        )

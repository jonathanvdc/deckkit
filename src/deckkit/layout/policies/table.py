"""Measure one grid across a table's independently keyed rows."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, replace

from ...canvas import Stroke
from ...drawables.table import TableRowGeometry
from ...units import FractionalWidth, Length, pt
from .. import (
    LayoutCapabilities,
    LayoutChild,
    LayoutContext,
    LayoutDimension,
    LayoutPlan,
    LayoutSize,
    MeasurementKey,
    ProposedSize,
)
from .tracks import (
    CellArea,
    ColumnSpec,
    TrackAllocation,
    TrackRequirement,
    cell_widths,
    measure_grid_row,
    resolve_tracks,
)


@dataclass(frozen=True)
class RowMetrics:
    requirements: tuple[TrackRequirement, ...]


_COLUMNS = MeasurementKey("table.columns", TrackAllocation)


@dataclass(frozen=True)
class TableRowLayout:
    @staticmethod
    def capabilities(children: Sequence[LayoutChild]) -> LayoutCapabilities:
        keys = LayoutCapabilities.combining(children).dependencies
        return LayoutCapabilities(None if keys is None else keys | {_COLUMNS})

    row: TableRowGeometry
    columns: tuple[ColumnSpec, ...]

    def measure(
        self,
        proposal: ProposedSize,
        children: Sequence[LayoutChild],
        context: LayoutContext,
    ) -> LayoutPlan:
        cells = self.row.cells
        tracks = context.environment.get(_COLUMNS)
        if tracks is None:
            requirements = []
            for i, (child, cell, column) in enumerate(
                zip(children, cells, self.columns)
            ):
                horizontal = cell.padding.horizontal
                padding = proposal.fixed("width", horizontal, "padding")
                if isinstance(column, Length):
                    ideal = proposal.fixed("width", column, "fixed column")
                    minimum = padding
                elif cell.plain_text or isinstance(column, FractionalWidth):
                    ideal, minimum = cell_widths(child)
                    ideal, minimum = ideal + padding, minimum + padding
                elif column.ideal is not None:
                    # An explicit ideal also supports views with no intrinsic width.
                    ideal = proposal.fixed("width", column.ideal, "ideal column")
                    minimum = padding
                else:
                    ideal = minimum = (
                        child.measure(ProposedSize()).allocation.width + padding
                    )
                requirements.append(TrackRequirement(i, i + 1, minimum, ideal))
            return LayoutPlan.box(
                LayoutDimension.total("width", [d.ideal for d in requirements]),
                pt(0),
                payload=RowMetrics(tuple(requirements)),
            )

        areas = []
        for i, cell in enumerate(cells):
            insets = cell.padding
            areas.append(
                CellArea(
                    tracks.origin(i),
                    tracks.dimensions[i],
                    cell.alignment,
                    insets.leading,
                    insets.top,
                    insets.horizontal,
                    insets.vertical,
                )
            )
        return measure_grid_row(
            children,
            areas,
            tracks.extent,
            environment=context.environment.without(_COLUMNS),
        )


@dataclass(frozen=True)
class TableLayout:
    @staticmethod
    def capabilities(children: Sequence[LayoutChild]) -> LayoutCapabilities:
        keys = LayoutCapabilities.combining(children).dependencies
        return LayoutCapabilities(None if keys is None else keys - {_COLUMNS})

    columns: tuple[ColumnSpec, ...]
    numeric: tuple[bool, ...]
    rows: tuple[TableRowGeometry, ...]
    horizontal_rules: tuple[Stroke | None, ...]
    vertical_rules: tuple[Stroke | None, ...]
    native: bool
    native_error: str | None

    def measure(
        self,
        proposal: ProposedSize,
        children: Sequence[LayoutChild],
        context: LayoutContext,
    ) -> LayoutPlan:
        ideal_rows = [
            child.measure(ProposedSize()).plan.require_payload(RowMetrics)
            for child in children
        ]
        resolved = self._tracks(ideal_rows, proposal)
        environment = context.environment.with_value(_COLUMNS, resolved)
        # Track calculations refer to the table's offered width. Forward that
        # parameter unchanged so cached row evidence binds to the same offer.
        row_proposal = ProposedSize(width=proposal.width)
        rows = [
            child.measure(row_proposal, environment=environment) for child in children
        ]
        origins, height = LayoutDimension.spaced(
            "height", [row.allocation.height for row in rows], pt(0)
        )
        placements = tuple(row.place(y=y) for row, y in zip(rows, origins))
        return LayoutPlan.enclosing(
            LayoutSize(resolved.extent, height), placements, payload=resolved
        )

    def _tracks(
        self, measured: Sequence[RowMetrics], proposal: ProposedSize
    ) -> TrackAllocation:
        requirements = []
        for index, (row, metrics) in enumerate(zip(self.rows, measured)):
            for i, demand in enumerate(metrics.requirements):
                # Keep numbers intact while allowing their headers to wrap.
                if (
                    index
                    and self.numeric[i]
                    and row.cells[i].plain_text
                    and not isinstance(self.columns[i], Length)
                ):
                    demand = replace(
                        demand,
                        minimum=LayoutDimension.maximum(
                            "width", (demand.minimum, demand.ideal)
                        ),
                    )
                requirements.append(demand)
        return resolve_tracks(self.columns, requirements, proposal)

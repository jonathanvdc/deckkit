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
    MeasurementKey,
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
class RowMetrics:
    demands: tuple[TrackDemand, ...]


@dataclass(frozen=True)
class TableWidths:
    columns: tuple[Length, ...]


_COLUMNS = MeasurementKey("table.columns", TableWidths)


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
            natural, minimums = [], []
            for child, cell, column in zip(children, cells, self.columns):
                horizontal = cell.padding.horizontal
                if isinstance(column, Length):
                    natural.append(column)
                    minimums.append(horizontal)
                elif cell.plain_text or isinstance(column, FractionalWidth):
                    ideal, minimum = cell_widths(child)
                    natural.append(horizontal + ideal)
                    minimums.append(horizontal + minimum)
                elif column.ideal is not None:
                    # An explicit ideal also supports views with no intrinsic width.
                    natural.append(column.ideal)
                    minimums.append(horizontal)
                else:
                    preferred = horizontal + child.measure(ProposedSize()).width
                    natural.append(preferred)
                    minimums.append(preferred)
            return LayoutPlan.box(
                sum(natural, pt(0)),
                pt(0),
                payload=RowMetrics(
                    tuple(
                        TrackDemand(i, i + 1, m, n)
                        for i, (m, n) in enumerate(zip(minimums, natural))
                    )
                ),
            )

        x = pt(0)
        areas = []
        for cell, width in zip(cells, tracks.columns):
            padding = cell.padding
            areas.append(
                CellArea(
                    x,
                    width,
                    cell.alignment,
                    padding.leading,
                    padding.top,
                    padding.horizontal,
                    padding.vertical,
                )
            )
            x += width
        return measure_grid_row(
            children, areas, x, environment=context.environment.without(_COLUMNS)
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
        widths = self._column_widths(ideal_rows, proposal)
        resolved = TableWidths(tuple(widths))
        environment = context.environment.with_value(_COLUMNS, resolved)
        row_proposal = ProposedSize(
            width=proposal.fixed("width", sum(widths, pt(0)), "columns")
        )
        rows = [
            child.measure(row_proposal, environment=environment) for child in children
        ]
        origins, height = LayoutDimension.spaced(
            "height", [row.allocation.height for row in rows], pt(0)
        )
        placements = tuple(
            Placement(child, row, y=y) for child, row, y in zip(children, rows, origins)
        )
        assert row_proposal.width is not None
        return LayoutPlan.box(row_proposal.width, height, placements, payload=resolved)

    def _column_widths(
        self, measured: Sequence[RowMetrics], proposal: ProposedSize
    ) -> list[Length]:
        demands = []
        for index, (row, metrics) in enumerate(zip(self.rows, measured)):
            for i, demand in enumerate(metrics.demands):
                # Keep numbers intact while allowing their headers to wrap.
                if (
                    index
                    and self.numeric[i]
                    and row.cells[i].plain_text
                    and not isinstance(self.columns[i], Length)
                ):
                    demand = replace(demand, minimum=max(demand.minimum, demand.ideal))
                demands.append(demand)
        return resolve_column_widths(self.columns, demands, proposal)

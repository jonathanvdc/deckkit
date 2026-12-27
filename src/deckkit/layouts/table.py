"""Measure one grid across a table's independently keyed rows."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from ..canvas import Stroke
from ..drawables.table import TableRowGeometry
from ..layout import (
    LayoutCapabilities,
    LayoutChild,
    LayoutContext,
    LayoutPlan,
    Placement,
    ProposedSize,
)
from ..units import FractionalWidth, Length, pt
from .grid import (
    ColumnSpec,
    _cell_widths,
    _CellArea,
    _measure_grid_row,
    _resolve_column_widths,
)


@dataclass(frozen=True)
class _RowWidths:
    natural: tuple[Length, ...]
    minimums: tuple[Length, ...]


@dataclass(frozen=True)
class TableWidths:
    columns: tuple[Length, ...]


@dataclass(frozen=True)
class _RowProposal(ProposedSize):
    columns: tuple[Length, ...] = ()


@dataclass(frozen=True)
class TableRowLayout:
    capabilities = staticmethod(LayoutCapabilities.combining)

    row: TableRowGeometry
    columns: tuple[ColumnSpec, ...]

    def measure(
        self,
        proposal: ProposedSize,
        children: Sequence[LayoutChild],
        context: LayoutContext,
    ) -> LayoutPlan:
        cells = self.row.cells
        if not isinstance(proposal, _RowProposal):
            natural, minimums = [], []
            for child, cell, column in zip(children, cells, self.columns):
                horizontal = cell.padding.horizontal
                if isinstance(column, Length):
                    natural.append(column)
                    minimums.append(horizontal)
                elif cell.plain_text or isinstance(column, FractionalWidth):
                    ideal, minimum = _cell_widths(child)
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
                payload=_RowWidths(tuple(natural), tuple(minimums)),
            )

        x = pt(0)
        areas = []
        for cell, width in zip(cells, proposal.columns):
            padding = cell.padding
            areas.append(
                _CellArea(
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
        return _measure_grid_row(children, areas, x)


@dataclass(frozen=True)
class TableLayout:
    capabilities = staticmethod(LayoutCapabilities.combining)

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
        # Each row's composite provides a key scope around its grid.
        ideal_rows = [
            child.measure(ProposedSize()).plan.placements[0].plan for child in children
        ]
        widths = self._column_widths(ideal_rows, proposal)
        row_proposal = _RowProposal(
            width=proposal.fixed("width", sum(widths, pt(0)), "columns"),
            columns=tuple(widths),
        )
        y = pt(0)
        placements = []
        for child in children:
            plan = child.measure(row_proposal)
            placements.append(Placement(child, plan, y=y))
            y += plan.height
        assert row_proposal.width is not None
        return LayoutPlan.box(
            row_proposal.width,
            y,
            tuple(placements),
            payload=TableWidths(tuple(widths)),
        )

    def _column_widths(
        self, rows: list[LayoutPlan], proposal: ProposedSize
    ) -> list[Length]:
        measured = [row.require_payload(_RowWidths) for row in rows]
        natural = [row.natural for row in measured]
        required = [row.minimums for row in measured]
        preferred = [max(row[i] for row in natural) for i in range(len(self.columns))]
        minimums = [max(row[i] for row in required) for i in range(len(self.columns))]
        for i, column in enumerate(self.columns):
            if self.numeric[i] and not isinstance(column, Length):
                # Keep numbers intact while allowing their headers to wrap.
                minimums[i] = max(
                    [minimums[i]]
                    + [
                        widths[i]
                        for row, widths in zip(self.rows[1:], natural[1:])
                        if row.cells[i].plain_text
                    ]
                )
        return _resolve_column_widths(
            self.columns,
            preferred,
            minimums,
            proposal,
            minimum_only=proposal.length("width") == pt(0),
        )

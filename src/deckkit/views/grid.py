"""A two-dimensional layout for arbitrary views."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass

from ..geometry import RelativePoint
from ..identity import ViewIdentity
from ..layout import (
    Layout,
    VerticalAlignment,
    VerticalAlignmentName,
    resolve_vertical_alignment,
)
from ..layout.policies.grid import GridLayout, _GridSlot
from ..layout.policies.tracks import ColumnSpec, ColumnWidth, require_column_spec
from ..units import Length, pt, require_length
from .layout_view import LayoutView
from .view import View, _as_view


@dataclass(frozen=True, init=False)
class GridCell:
    """Set how a view spans, aligns within, or contributes to its columns."""

    content: View
    column_span: int = 1
    alignment: RelativePoint | None = None
    contributes_width: bool = True
    keep_together: bool = False

    def __init__(
        self,
        content: str | View,
        column_span: int = 1,
        alignment: RelativePoint | None = None,
        contributes_width: bool = True,
        *,
        keep_together: bool = False,
    ) -> None:
        if type(column_span) is not int or column_span < 1:
            raise ValueError("GridCell.column_span must be a positive integer")
        if alignment is not None and not isinstance(alignment, RelativePoint):
            raise TypeError("GridCell.alignment must be a RelativePoint")
        if not isinstance(contributes_width, bool):
            raise TypeError("GridCell.contributes_width must be a bool")
        if not isinstance(keep_together, bool):
            raise TypeError("GridCell.keep_together must be a bool")
        if keep_together and not contributes_width:
            raise ValueError("A cell kept together must contribute to column width")
        object.__setattr__(self, "keep_together", keep_together)
        object.__setattr__(self, "content", _as_view(content, "GridCell.content"))
        object.__setattr__(self, "column_span", column_span)
        object.__setattr__(self, "alignment", alignment)
        object.__setattr__(self, "contributes_width", contributes_width)


@dataclass(frozen=True, init=False)
class GridRow:
    """Place cells in successive columns. A None cell leaves an empty column."""

    cells: tuple[View | GridCell | None, ...]
    alignment: RelativePoint | None

    def __init__(
        self,
        *cells: str | View | GridCell | None,
        alignment: RelativePoint | None = None,
    ) -> None:
        if alignment is not None and not isinstance(alignment, RelativePoint):
            raise TypeError("GridRow.alignment must be a RelativePoint")
        object.__setattr__(
            self,
            "cells",
            tuple(
                cell
                if cell is None or isinstance(cell, GridCell)
                else _as_view(cell, "GridRow cell")
                for cell in cells
            ),
        )
        object.__setattr__(self, "alignment", alignment)


@dataclass(frozen=True, init=False)
class Grid(LayoutView):
    """Arrange rows with shared column widths and content-sized row heights.

    Pass fixed lengths, content-based ColumnWidth specifications or
    fractional shares such as (fr(2), fr(1)) in columns.
    """

    _layout: GridLayout

    def __init__(
        self,
        *rows: GridRow | str | View | GridCell | None,
        columns: Sequence[ColumnSpec] = (),
        alignment: RelativePoint = RelativePoint.top_left,
        vertical_alignment: VerticalAlignmentName | VerticalAlignment | None = None,
        horizontal_spacing: Length = pt(16),
        vertical_spacing: Length = pt(16),
        reflow: bool = False,
    ) -> None:
        if not isinstance(reflow, bool):
            raise TypeError("Grid.reflow must be a bool")
        for spacing in (horizontal_spacing, vertical_spacing):
            require_length(spacing)
            if spacing < pt(0):
                raise ValueError("Grid spacing must be nonnegative")
        if not isinstance(alignment, RelativePoint):
            raise TypeError("Grid.alignment must be a RelativePoint")
        widths = tuple(columns)
        for width in widths:
            require_column_spec(width)

        count = len(widths)
        for row in rows:
            if isinstance(row, GridRow):
                count = max(
                    count,
                    sum(
                        cell.column_span if isinstance(cell, GridCell) else 1
                        for cell in row.cells
                    ),
                )
            elif row is not None:
                count = max(count, 1)

        children: list[View | None] = []
        slots: list[tuple[_GridSlot, ...]] = []
        for row in rows:
            if row is None:
                children.append(None)
                continue
            if isinstance(row, GridRow):
                row_slots = []
                row_alignment = row.alignment or alignment
                start = 0
                for content in row.cells:
                    cell = GridCell(content) if isinstance(content, View) else content
                    if cell is None:
                        children.append(None)
                        start += 1
                        continue
                    end = start + cell.column_span
                    children.append(cell.content)
                    row_slots.append(
                        _GridSlot(
                            start,
                            end,
                            cell.alignment or row_alignment,
                            cell.contributes_width,
                            cell.keep_together,
                        )
                    )
                    start = end
                slots.append(tuple(row_slots))
            else:
                cell = row if isinstance(row, GridCell) else GridCell(row)
                if cell.column_span != 1:
                    raise ValueError("Specify a column span inside a GridRow")
                children.append(cell.content)
                slots.append(
                    (
                        _GridSlot(
                            0,
                            count,
                            cell.alignment or alignment,
                            cell.contributes_width,
                            cell.keep_together,
                        ),
                    )
                )

        object.__setattr__(
            self,
            "_layout",
            GridLayout(
                widths + (ColumnWidth(),) * (count - len(widths)),
                tuple(slots),
                horizontal_spacing,
                vertical_spacing,
                reflow,
                resolve_vertical_alignment(vertical_alignment)
                if vertical_alignment is not None
                else None,
            ),
        )
        super().__init__(*children)

    def resolve_layout(self, lookup: Callable[[str], ViewIdentity]) -> Layout:
        return self._layout

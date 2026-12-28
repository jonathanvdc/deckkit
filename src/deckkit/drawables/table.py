"""Measured table data retained for native PowerPoint export."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
from functools import cached_property
from typing import TYPE_CHECKING

from ..geometry import RelativePoint
from ..units import Length
from .drawable import Drawable
from .group import DrawableGroup
from .line import DrawableLine

if TYPE_CHECKING:
    from ..fonts import ResolvedFont
    from ..layout.specifications import EdgeInsets
    from ..measurement import MeasuredTextRun


@dataclass(frozen=True)
class TableCellGeometry:
    padding: EdgeInsets
    alignment: RelativePoint
    background: str | None


@dataclass(frozen=True)
class TableRowGeometry:
    cells: tuple[TableCellGeometry, ...]
    background: str | None


@dataclass(frozen=True)
class TableGeometry:
    widths: tuple[Length, ...]
    rows: tuple[TableRowGeometry, ...]
    horizontal_rules: tuple[DrawableLine | None, ...]
    vertical_rules: tuple[DrawableLine | None, ...]
    column_labels: tuple[str, ...]


@dataclass(frozen=True)
class DrawableTableRow(DrawableGroup):
    """Background layers precede the keyed cell groups in paint order."""

    background_count: int = 0

    @property
    def cells(self) -> tuple[Drawable, ...]:
        return self.children[self.background_count :]


@dataclass(frozen=True)
class DrawableTable(DrawableGroup):
    geometry: TableGeometry | None = None

    def editable_fonts(self) -> Iterator[ResolvedFont]:
        for row in self.wrap_spaces:
            for space in row:
                if space is not None:
                    yield space.font

    @cached_property
    def wrap_spaces(self) -> tuple[tuple[MeasuredTextRun | None, ...], ...]:
        """Spaces omitted at visual wraps, by cell and row of text.

        Native cells can reflow, so these runs affect editing and fonts even
        though they do not contribute to the visible shapes.
        """
        return tuple(
            tuple(line.wrap_space for line in source.measured.lines)
            for row in self.children
            if isinstance(row, DrawableTableRow)
            for cell in row.cells
            for part in cell.children
            if (source := part.metadata.text_source) is not None
        )

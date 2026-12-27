"""Measured table data retained for native PowerPoint export."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from ..geometry import RelativePoint
from ..units import Length
from .drawable import Drawable
from .group import DrawableGroup
from .line import DrawableLine

if TYPE_CHECKING:
    from ..layout.specifications import EdgeInsets


@dataclass(frozen=True)
class TableCellGeometry:
    padding: EdgeInsets
    alignment: RelativePoint
    background: str | None
    plain_text: bool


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
    native_error: str | None = None

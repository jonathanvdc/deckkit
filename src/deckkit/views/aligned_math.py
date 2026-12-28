"""Aligned derivations use ordinary grid cells and baseline guides."""

from __future__ import annotations

from collections.abc import Iterable
from typing import Union

from ..geometry import RelativePoint
from ..math.expressions import MathExpr
from ..math.parser import parse_alignment
from ..units import Length, pt
from .grid import Grid, GridCell, GridRow
from .math import Math

_Cell = Union[str, MathExpr, Math, None]


def _row(source: str | Iterable[_Cell]) -> GridRow:
    items: tuple[_Cell, ...]
    if isinstance(source, str):
        items = parse_alignment(source)
    else:
        items = tuple(source)
    if not any(item is not None for item in items):
        raise ValueError("Expected at least one expression per aligned row")
    return GridRow(
        *(
            None
            if item is None
            else GridCell(
                item if isinstance(item, Math) else Math(item),
                alignment=RelativePoint.top_left if i % 2 else RelativePoint.top_right,
                keep_together=True,
            )
            for i, item in enumerate(items)
        )
    )


class AlignedMath(Grid):
    r"""Line up equations in pairs of right- and left-aligned columns.

    Supply a string such as "x &= y" per line, or pass a sequence of
    Math views, expressions or notation with None for a skipped cell.
    """

    def __init__(
        self,
        *rows: str | Iterable[_Cell],
        horizontal_spacing: Length = pt(6),
        vertical_spacing: Length = pt(8),
    ) -> None:
        if not rows:
            raise ValueError("Expected at least one aligned row")
        super().__init__(
            *map(_row, rows),
            horizontal_spacing=horizontal_spacing,
            vertical_spacing=vertical_spacing,
            vertical_alignment="first_baseline",
        )

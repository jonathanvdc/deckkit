"""A comparison table with typed cell views, row striping and a totals rule."""

from __future__ import annotations

from dataclasses import dataclass, replace

from deckkit.canvas import Stroke
from deckkit.geometry import RelativePoint
from deckkit.themes import AccentColor, Color, SurfaceColor
from deckkit.units import pt
from deckkit.views.semantic import (
    CellStyle,
    ColumnWidth,
    RowStyle,
    Sparkline,
    Table,
    TableColumn,
)


@dataclass(frozen=True)
class Timing:
    key: str
    name: str
    history: tuple[int, ...]
    is_total: bool = False

    @property
    def after_ms(self) -> int:
        return self.history[-1]

    @property
    def change(self) -> float:
        return self.after_ms / self.history[0] - 1


TIMINGS = (
    Timing("parse", "Parse", (40, 42, 41, 39, 39, 38)),
    Timing("types", "Type checking and inference", (89, 86, 90, 82, 77, 73)),
    Timing("optimize", "Optimize", (160, 151, 147, 138, 135, 112)),
    Timing("emit", "Emit", (60, 57, 59, 58, 56, 54)),
)
TOTAL = Timing(
    "total",
    "Total",
    tuple(sum(values) for values in zip(*(row.history for row in TIMINGS))),
    is_total=True,
)


def trend_cell(history: tuple[int, ...]) -> Sparkline:
    changes = (value / history[0] - 1 for value in history)
    return Sparkline(changes, domain=(-0.35, 0.10), reference=0).style(height=pt(20))


def style_timing(row: Timing, index: int, base: RowStyle) -> RowStyle:
    if row.is_total:
        return replace(base, rule_above=Stroke(AccentColor, pt(1)))
    return base


def style_change(change: float, base: CellStyle) -> CellStyle:
    return replace(base, background=Color("#DDF0E7")) if change <= -0.20 else base


def timing_table() -> Table[Timing]:
    return Table(
        (*TIMINGS, TOTAL),
        row_key=lambda row: row.key,
        row_style=style_timing,
        columns=(
            TableColumn(
                "Compiler pass",
                lambda row: row.name,
                width=ColumnWidth(minimum=pt(120), weight=1),
                key="pass",
            ),
            TableColumn(
                "After (ms)", lambda row: row.after_ms, width=pt(112), key="after"
            ),
            TableColumn(
                "Change",
                lambda row: row.change,
                format=lambda change: f"{change:+.0%}",
                style_cell=style_change,
                key="change",
            ),
            TableColumn(
                "Recent runs",
                lambda row: row.history,
                cell=trend_cell,
                width=pt(134),
                style=CellStyle(alignment=RelativePoint.center),
                key="trend",
            ),
        ),
    ).style(alternate_row=RowStyle(background=SurfaceColor))

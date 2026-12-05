"""Compact comparisons in table cells, with shared scales for each column."""

from dataclasses import dataclass

from deckkit.geometry import RelativePoint
from deckkit.themes import SurfaceColor
from deckkit.units import pt
from deckkit.views.semantic import (
    BulletGraph,
    CellStyle,
    ColumnWidth,
    EstimateInterval,
    RowStyle,
    Table,
    TableColumn,
)


@dataclass(frozen=True)
class ServiceLevel:
    team: str
    actual: int
    target: int


@dataclass(frozen=True)
class Latency:
    request: str
    estimate: int
    lower: int
    upper: int


def service_levels() -> Table[ServiceLevel]:
    return Table(
        (
            ServiceLevel("Billing", 91, 85),
            ServiceLevel("Accounts", 78, 85),
            ServiceLevel("Enterprise", 96, 95),
            ServiceLevel("Support", 87, 90),
        ),
        columns=(
            TableColumn("Team", lambda row: row.team),
            TableColumn("Actual", lambda row: row.actual, format=lambda n: f"{n}%"),
            TableColumn("Target", lambda row: row.target, format=lambda n: f"{n}%"),
            TableColumn(
                "Attainment (0–100%)",
                lambda row: row,
                cell=lambda row: BulletGraph(
                    row.actual, target=row.target, domain=(0, 100)
                ),
                width=ColumnWidth(minimum=pt(180), weight=1),
            ),
        ),
    ).style(alternate_row=RowStyle(background=SurfaceColor))


def latency_estimates() -> Table[Latency]:
    return Table(
        (
            Latency("Cache hit", 24, 18, 31),
            Latency("Cache miss", 47, 38, 60),
            Latency("Cold start", 83, 63, 109),
            Latency("Retry", 58, 39, 84),
        ),
        columns=(
            TableColumn("Request", lambda row: row.request),
            TableColumn("Est. (ms)", lambda row: row.estimate),
            TableColumn(
                "95% CI (ms)",
                lambda row: (row.lower, row.upper),
                format=lambda bounds: f"{bounds[0]}–{bounds[1]}",
                style=CellStyle(alignment=RelativePoint.right),
            ),
            TableColumn(
                "Latency (0–120 ms)",
                lambda row: row,
                cell=lambda row: EstimateInterval(
                    row.estimate, row.lower, row.upper, domain=(0, 120)
                ),
                width=ColumnWidth(minimum=pt(180), weight=1),
            ),
        ),
    ).style(alternate_row=RowStyle(background=SurfaceColor))

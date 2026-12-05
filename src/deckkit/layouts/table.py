"""Measure one grid across a table's independently keyed rows."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from math import isfinite

from ..canvas import Stroke
from ..drawables.table import TableRowGeometry
from ..layout import (
    LayoutChild,
    LayoutContext,
    LayoutOverflow,
    LayoutPlan,
    Placement,
    ProposedSize,
)
from ..units import Length, pt, require_length

_EPSILON = pt(1e-6)


@dataclass(frozen=True)
class ColumnWidth:
    """Bounds, preferred width and share of extra width for a table column."""

    minimum: Length = pt(0)
    ideal: Length | None = None
    maximum: Length | None = None
    weight: float = 0

    def __post_init__(self) -> None:
        for length in (self.minimum, self.ideal, self.maximum):
            if length is not None:
                require_length(length)
                if length < pt(0):
                    raise ValueError("Table column widths must be nonnegative")
        if self.maximum is not None and self.maximum < self.minimum:
            raise ValueError("Table column maximum must be at least its minimum")
        if self.ideal is not None and (
            self.ideal < self.minimum
            or (self.maximum is not None and self.ideal > self.maximum)
        ):
            raise ValueError("Table column ideal must be within its width limits")
        if not isfinite(self.weight) or self.weight < 0:
            raise ValueError("Table column weight must be finite and nonnegative")


@dataclass(frozen=True)
class _RowProposal(ProposedSize):
    columns: tuple[Length, ...] = ()


@dataclass(frozen=True)
class TableRowLayout:
    row: TableRowGeometry
    columns: tuple[Length | ColumnWidth, ...]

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
                padding = cell.padding.horizontal
                if isinstance(column, Length):
                    natural.append(column)
                    minimums.append(padding)
                elif cell.plain_text:
                    natural.append(padding + child.measure(ProposedSize()).width)
                    minimums.append(
                        padding + child.measure(ProposedSize(width=pt(0))).width
                    )
                elif column.ideal is not None:
                    # An explicit ideal also supports views with no intrinsic width.
                    natural.append(column.ideal)
                    minimums.append(padding)
                else:
                    preferred = padding + child.measure(ProposedSize()).width
                    natural.append(preferred)
                    minimums.append(preferred)
            return LayoutPlan(
                sum(natural, pt(0)),
                pt(0),
                properties={"natural": tuple(natural), "minimums": tuple(minimums)},
            )

        plans = []
        for child, cell, width in zip(children, cells, proposal.columns):
            inner_width = max(pt(0), width - cell.padding.horizontal)
            plan = child.measure(ProposedSize(width=inner_width))
            if plan.width > inner_width + _EPSILON:
                raise LayoutOverflow(
                    child.identity,
                    (width, plan.height + cell.padding.vertical),
                    (plan.width + cell.padding.horizontal, None),
                )
            plans.append(plan)
        height = max(
            plan.height + cell.padding.vertical for plan, cell in zip(plans, cells)
        )
        x = pt(0)
        placements = []
        for child, cell, width, plan in zip(children, cells, proposal.columns, plans):
            placements.append(
                Placement(
                    child,
                    plan,
                    x
                    + cell.padding.leading
                    + (width - cell.padding.horizontal - plan.width) * cell.alignment.x,
                    cell.padding.top
                    + (height - cell.padding.vertical - plan.height) * cell.alignment.y,
                )
            )
            x += width
        return LayoutPlan(x, height, tuple(placements))


@dataclass(frozen=True)
class TableLayout:
    columns: tuple[Length | ColumnWidth, ...]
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
            child.measure(ProposedSize()).placements[0].plan for child in children
        ]
        widths = self._column_widths(ideal_rows, proposal)
        row_proposal = _RowProposal(width=sum(widths, pt(0)), columns=tuple(widths))
        y = pt(0)
        placements = []
        for child in children:
            plan = child.measure(row_proposal)
            placements.append(Placement(child, plan, y=y))
            y += plan.height
        assert row_proposal.width is not None
        return LayoutPlan(
            row_proposal.width,
            y,
            tuple(placements),
            properties={"column_widths": tuple(widths)},
        )

    def _column_widths(
        self, rows: list[LayoutPlan], proposal: ProposedSize
    ) -> list[Length]:
        natural: list[tuple[Length, ...]] = [row.properties["natural"] for row in rows]
        required: list[tuple[Length, ...]] = [
            row.properties["minimums"] for row in rows
        ]
        minimums = []
        widths = []
        for index, column in enumerate(self.columns):
            if isinstance(column, Length):
                minimum = max(row[index] for row in required)
                ideal = column
            else:
                minimum = max(column.minimum, *(row[index] for row in required))
                if self.numeric[index]:
                    # Keep values intact while allowing longer headers to wrap.
                    minimum = max(
                        [minimum]
                        + [
                            widths[index]
                            for row, widths in zip(self.rows[1:], natural[1:])
                            if row.cells[index].plain_text
                        ]
                    )
                ideal = max(minimum, column.ideal or max(row[index] for row in natural))
                if column.maximum is not None:
                    ideal = min(ideal, column.maximum)
            if ideal + _EPSILON < minimum:
                raise LayoutOverflow(None, (ideal, pt(0)), (minimum, None))
            minimums.append(ideal if isinstance(column, Length) else minimum)
            widths.append(ideal)

        if proposal.width is None:
            return widths
        floor = sum(minimums, pt(0))
        if floor > proposal.width + _EPSILON:
            raise LayoutOverflow(
                None, (proposal.width, proposal.height or pt(0)), (floor, None)
            )
        preferred = sum(widths, pt(0))
        if preferred > proposal.width:
            slack = preferred - floor
            fraction = max(0.0, (proposal.width - floor) / slack) if slack else 0.0
            return [lo + (hi - lo) * fraction for lo, hi in zip(minimums, widths)]

        # Redistribute shares when a growing column reaches its maximum.
        extra = proposal.width - preferred
        growing = {
            index: column
            for index, column in enumerate(self.columns)
            if isinstance(column, ColumnWidth) and column.weight > 0
        }
        while growing and extra > _EPSILON:
            weight = sum(column.weight for column in growing.values())
            for index, column in tuple(growing.items()):
                share = extra * (column.weight / weight)
                if (
                    column.maximum is not None
                    and widths[index] + share >= column.maximum
                ):
                    extra -= column.maximum - widths[index]
                    widths[index] = column.maximum
                    del growing[index]
                    break
            else:
                for index, column in growing.items():
                    widths[index] += extra * (column.weight / weight)
                break
        return widths

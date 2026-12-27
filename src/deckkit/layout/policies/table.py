"""Measure one grid across a table's independently keyed rows."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from ...geometry import RelativePoint
from ...units import Length, pt
from .. import (
    LayoutChild,
    LayoutChildInfo,
    LayoutContext,
    LayoutDependencies,
    LayoutDimension,
    LayoutPlan,
    LayoutSize,
    LayoutValueKey,
    LayoutValues,
    MeasurementKey,
    ProposedSize,
)
from ..specifications import EdgeInsets
from .tracks import (
    CellArea,
    ColumnSpec,
    ColumnWidth,
    ResolvedTracks,
    TrackAllocation,
    TrackRequirement,
    measure_grid_row,
    resolve_tracks,
)


@dataclass(frozen=True)
class RowMetrics:
    requirements: tuple[TrackRequirement, ...]


_REQUIREMENTS = LayoutValueKey("table.row", RowMetrics)
_COLUMNS = MeasurementKey("table.columns", TrackAllocation)


@dataclass(frozen=True)
class CellLayout:
    padding: EdgeInsets
    alignment: RelativePoint
    plain_text: bool
    keep_together: bool


@dataclass(frozen=True)
class TableRowLayout:
    @staticmethod
    def dependencies(children: Sequence[LayoutChildInfo]) -> LayoutDependencies:
        keys = LayoutDependencies.combining(children).inputs
        return LayoutDependencies(None if keys is None else keys | {_COLUMNS})

    cells: tuple[CellLayout, ...]
    columns: tuple[ColumnSpec, ...]

    def measure(
        self,
        proposal: ProposedSize,
        children: Sequence[LayoutChild],
        context: LayoutContext,
    ) -> LayoutPlan:
        cells = self.cells
        tracks = context.environment.get(_COLUMNS)
        if tracks is None:
            requirements = []
            for i, (child, cell, column) in enumerate(
                zip(children, cells, self.columns)
            ):
                horizontal = cell.padding.horizontal
                if isinstance(column, Length):
                    declared = proposal.fixed("width", column, "fixed column")
                elif (
                    isinstance(column, ColumnWidth)
                    and column.ideal is not None
                    and not cell.plain_text
                ):
                    # Explicit sizes also support proposal-dependent drawings.
                    declared = proposal.fixed("width", column.ideal, "ideal column")
                else:
                    requirements.append(
                        TrackRequirement.for_cell(
                            child,
                            i,
                            i + 1,
                            padding=horizontal,
                            keep_together=cell.keep_together,
                        )
                    )
                    continue
                padding = proposal.fixed("width", horizontal, "padding")
                requirements.append(TrackRequirement(i, i + 1, padding, declared))
            return LayoutPlan.box(
                LayoutDimension.total("width", [d.ideal for d in requirements]),
                pt(0),
                values=LayoutValues().with_value(
                    _REQUIREMENTS, RowMetrics(tuple(requirements))
                ),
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
    def dependencies(children: Sequence[LayoutChildInfo]) -> LayoutDependencies:
        keys = LayoutDependencies.combining(children).inputs
        return LayoutDependencies(None if keys is None else keys - {_COLUMNS})

    columns: tuple[ColumnSpec, ...]

    def measure(
        self,
        proposal: ProposedSize,
        children: Sequence[LayoutChild],
        context: LayoutContext,
    ) -> LayoutPlan:
        ideal_rows = [
            child.measure(ProposedSize()).values.require(_REQUIREMENTS)
            for child in children
        ]
        requirements = [r for row in ideal_rows for r in row.requirements]
        resolved = resolve_tracks(self.columns, requirements, proposal)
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
            LayoutSize(resolved.extent, height),
            placements,
            values=LayoutValues().with_value(ResolvedTracks, resolved),
        )

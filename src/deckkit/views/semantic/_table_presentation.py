"""Paint a measured table and preserve its native PowerPoint metadata."""

from __future__ import annotations

from dataclasses import dataclass, replace

from ...canvas import Stroke
from ...drawables import (
    Bounds,
    Drawable,
    DrawableGroup,
    DrawableLine,
    DrawableMetadata,
    DrawableRectangle,
)
from ...drawables.rich_text import has_inline_links
from ...drawables.table import (
    DrawableTable,
    DrawableTableRow,
    TableGeometry,
    TableRowGeometry,
)
from ...geometry import Point
from ...layout import Placement
from ...layout.policies import ResolvedTracks
from ...theme import Color


@dataclass(frozen=True)
class TablePresentation:
    rows: tuple[TableRowGeometry, ...]
    horizontal_rules: tuple[Stroke | None, ...]
    vertical_rules: tuple[Stroke | None, ...]
    native: bool
    column_labels: tuple[str, ...]

    def make_drawable(
        self,
        placement: Placement,
        bounds: Bounds,
        metadata: DrawableMetadata,
        children: tuple[Drawable, ...],
    ) -> Drawable:
        tracks = placement.result.values.require(ResolvedTracks)
        widths = tuple(d.value for d in tracks.dimensions)
        paint = metadata.for_part()
        if self.native and paint.link and any(map(has_inline_links, children)):
            # Native mixed-link tables use run actions. Keep the SVG fills
            # and rules inert too, including behind optional destinations.
            paint = replace(paint, link=None)

        def rule(
            suffix: str, start: Point, end: Point, stroke: Stroke | None
        ) -> DrawableLine | None:
            if stroke is None:
                return None
            assert isinstance(stroke.style, Color)
            return DrawableLine(
                suffix,
                Bounds(start.x, start.y, end.x - start.x, end.y - start.y),
                paint,
                start,
                end,
                stroke.style.hex,
                stroke.width,
                stroke.dash,
                stroke.opacity,
                stroke.line_cap,
                stroke.line_join,
            )

        rows = []
        for row, geometry in zip(children, self.rows):
            assert isinstance(row, DrawableGroup)
            fills = []
            if geometry.background is not None:
                fills.append(
                    DrawableRectangle(
                        f"{row.identity}/fill",
                        row.bounds,
                        paint,
                        row.bounds,
                        geometry.background,
                    )
                )
            x = row.bounds.x
            for cell, style, width in zip(row.children, geometry.cells, widths):
                if style.background is not None:
                    area = Bounds(x, row.bounds.y, width, row.bounds.height)
                    fills.append(
                        DrawableRectangle(
                            f"{cell.identity}/fill", area, paint, area, style.background
                        )
                    )
                x += width
            rows.append(
                DrawableTableRow(
                    row.identity,
                    row.bounds,
                    row.metadata,
                    (*fills, *row.children),
                    len(fills),
                )
            )

        right = bounds.x + bounds.width
        bottom = bounds.y + bounds.height
        horizontal = tuple(
            rule(
                f"{row.identity}/leading-rule",
                Point(bounds.x, row.bounds.y),
                Point(right, row.bounds.y),
                stroke,
            )
            for row, stroke in zip(rows, self.horizontal_rules)
        ) + (
            rule(
                f"{placement.child.identity}/bottom-rule",
                Point(bounds.x, bottom),
                Point(right, bottom),
                self.horizontal_rules[-1],
            ),
        )

        x = bounds.x
        vertical = []
        for cell, width, stroke in zip(rows[0].cells, widths, self.vertical_rules):
            x += width
            vertical.append(
                rule(
                    f"{cell.identity}/trailing-rule",
                    Point(x, bounds.y),
                    Point(x, bottom),
                    stroke,
                )
            )
        layers = (
            *rows,
            *(line for line in (*horizontal, *vertical) if line is not None),
        )
        if self.native:
            return DrawableTable(
                placement.child.identity,
                bounds,
                metadata,
                layers,
                TableGeometry(
                    widths, self.rows, horizontal, tuple(vertical), self.column_labels
                ),
            )
        return DrawableGroup(placement.child.identity, bounds, metadata, layers)

"""Lower explicitly requested, compatible tables to native PowerPoint cells."""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, Any

from .._diagnostics import SlideLocation
from ..drawables import (
    Drawable,
    DrawableGroup,
    DrawableLine,
    DrawableRichText,
    DrawableText,
)
from ..drawables.table import DrawableTable, DrawableTableRow
from ._pptx_drawing import apply_font, apply_indent, apply_stroke, rgb_color

if TYPE_CHECKING:
    from ..compiler import CompiledSlide


@dataclass(frozen=True)
class NativeTable(Drawable):
    """A single export item replacing the table's vector layers."""

    table: DrawableTable


def _incompatible(table: DrawableTable, reason: str) -> ValueError:
    return ValueError(
        f"Native PowerPoint table {table.identity} {reason}. Use pptx='shapes' for this table."
    )


def lower_native_tables(slide: CompiledSlide, location: SlideLocation) -> CompiledSlide:
    """Keep static native tables atomic while the rest of the slide can build."""
    snapshots = [
        {
            node.identity: node
            for node in state.drawable.walk()
            if isinstance(node, DrawableTable)
        }
        for state in slide.states
    ]
    all_tables = {
        identity: table for state in snapshots for identity, table in state.items()
    }
    if not all_tables:
        return slide
    for identity, table in all_tables.items():
        first = snapshots[0].get(identity)
        for step, snapshot in enumerate(snapshots):
            current = snapshot.get(identity)
            with location.context(step):
                if current is not None:
                    if current.native_error is not None:
                        raise _incompatible(current, current.native_error)
                    if (
                        current.metadata.opacity != 1
                        or current.metadata.shadow is not None
                    ):
                        raise _incompatible(current, "uses opacity or a shadow")
                if current != first:
                    raise _incompatible(table, "changes across slide builds")
    targets: dict[str, int] = {}
    for step, build in enumerate(slide.animation.builds, start=1):
        for effect in build.effects:
            targets.setdefault(effect.identity, step)
    for table in all_tables.values():
        first_step = min(
            (
                targets[node.identity]
                for node in table.walk()
                if node.identity in targets
            ),
            default=None,
        )
        if first_step is not None:
            with location.context(first_step):
                raise _incompatible(table, "contains animated content")

    def lower(node: Drawable) -> Drawable:
        if isinstance(node, DrawableTable):
            return NativeTable(node.identity, node.bounds, node.metadata, node)
        if isinstance(node, DrawableGroup):
            children = tuple(lower(child) for child in node.children)
            if any(
                before is not after for before, after in zip(node.children, children)
            ):
                return replace(node, children=children)
        return node

    return replace(
        slide,
        states=tuple(
            replace(state, drawable=lower(state.drawable)) for state in slide.states
        ),
    )


def _border(properties: Any, edge: str, rule: DrawableLine | None) -> None:
    from pptx.dml.line import LineFormat
    from pptx.oxml.ns import qn
    from pptx.oxml.xmlchemy import OxmlElement

    # python-pptx exposes LineFormat for shapes, so build a line through it
    # before inserting the same properties under the table cell's edge tag.
    line = OxmlElement("a:ln")

    class LineParent:
        def get_or_add_ln(self) -> Any:
            return line

    if rule is None:
        line.append(OxmlElement("a:noFill"))
    else:
        apply_stroke(
            LineFormat(LineParent()),  # type: ignore[no-untyped-call]
            rule.color,
            rule.width,
            rule.dash,
            rule.opacity,
            rule.line_cap,
            rule.line_join,
        )
    line.tag = qn(f"a:ln{edge}")
    properties.insert(0, line)


def _write_cell_text(
    cell: Any, node: DrawableText | DrawableRichText, alignment: Any
) -> None:
    from pptx.enum.text import MSO_AUTO_SIZE
    from pptx.util import Pt

    frame = cell.text_frame
    frame.clear()
    frame.auto_size = MSO_AUTO_SIZE.NONE
    frame.word_wrap = True

    if isinstance(node, DrawableText):
        for i, content in enumerate(node.text.split("\n")):
            paragraph = frame.paragraphs[0] if i == 0 else frame.add_paragraph()
            paragraph.alignment = alignment
            paragraph.space_before = paragraph.space_after = Pt(0)
            paragraph.line_spacing = Pt(node.metrics.line_height.points)
            paragraph.text = content
            apply_font(
                paragraph.font,
                node.font,
                node.font_size,
                node.color,
                1,
                None,
                explicit_typeface=node.explicit_typeface,
            )
    else:
        # Preserve the resolved typefaces in mixed-script cells.
        for i, line in enumerate(node.metrics.lines):
            paragraph = frame.paragraphs[0] if i == 0 else frame.add_paragraph()
            paragraph.alignment = alignment
            paragraph.space_before = paragraph.space_after = Pt(0)
            paragraph.line_spacing = Pt(line.height.points)
            apply_indent(paragraph, line.indent)
            for measured in line.glyph_runs():
                run = paragraph.add_run()
                run.text = measured.text
                apply_font(
                    run.font,
                    measured.font,
                    measured.font_size,
                    measured.color,
                    1,
                    None,
                    explicit_typeface=measured.explicit_typeface,
                )


def add_native_table(shapes: Any, node: NativeTable, name: str | None) -> Any:
    from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
    from pptx.util import Pt

    if not hasattr(shapes, "add_table"):
        raise _incompatible(node.table, "is inside a PowerPoint shape group")
    geometry = node.table.geometry
    assert geometry is not None
    x, y, width, height = (
        node.bounds.x,
        node.bounds.y,
        node.bounds.width,
        node.bounds.height,
    )
    shape = shapes.add_table(
        len(geometry.rows),
        len(geometry.widths),
        Pt(x.points),
        Pt(y.points),
        Pt(width.points),
        Pt(height.points),
    )
    shape.name = name or node.identity
    table = shape.table
    table.first_row = True
    table.first_col = table.last_row = table.last_col = False
    table.horz_banding = table.vert_banding = False
    for column, size in zip(table.columns, geometry.widths):
        column.width = Pt(size.points)

    horizontal = {0.0: PP_ALIGN.LEFT, 0.5: PP_ALIGN.CENTER, 1.0: PP_ALIGN.RIGHT}
    vertical = {0.0: MSO_ANCHOR.TOP, 0.5: MSO_ANCHOR.MIDDLE, 1.0: MSO_ANCHOR.BOTTOM}
    for i, row_geometry in enumerate(geometry.rows):
        row = node.table.children[i]
        table.rows[i].height = Pt(row.bounds.height.points)
        assert isinstance(row, DrawableTableRow)
        for j, (spec, cell_view) in enumerate(zip(row_geometry.cells, row.cells)):
            cell = table.cell(i, j)
            if spec.alignment.x not in horizontal or spec.alignment.y not in vertical:
                raise _incompatible(
                    node.table, f"uses fractional alignment in column {j + 1}"
                )
            (content,) = cell_view.children
            if not isinstance(content, (DrawableText, DrawableRichText)):
                raise _incompatible(node.table, f"uses a custom view in column {j + 1}")
            fill = spec.background or row_geometry.background
            if fill is None:
                cell.fill.background()
            else:
                cell.fill.solid()
                cell.fill.fore_color.rgb = rgb_color(fill)
            cell.vertical_anchor = vertical[spec.alignment.y]
            cell.margin_left = Pt(spec.padding.leading.points)
            cell.margin_right = Pt(spec.padding.trailing.points)
            cell.margin_top = Pt(spec.padding.top.points)
            cell.margin_bottom = Pt(spec.padding.bottom.points)
            _write_cell_text(cell, content, horizontal[spec.alignment.x])
            properties = cell._tc.get_or_add_tcPr()
            for edge, line in (
                ("B", geometry.horizontal_rules[i + 1]),
                ("T", geometry.horizontal_rules[i]),
                ("R", geometry.vertical_rules[j]),
                ("L", geometry.vertical_rules[j - 1] if j else None),
            ):
                _border(properties, edge, line)
    return shape

"""Lower explicitly requested, compatible tables to native PowerPoint cells."""

from __future__ import annotations

from typing import Any

from ..drawables import Drawable, DrawableLine, DrawableRichText, DrawableText
from ..drawables.table import DrawableTable, DrawableTableRow
from ._pptx_drawing import apply_font, apply_indent, apply_stroke, rgb_color
from ._pptx_native import incompatible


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


def _cell_text(
    table: DrawableTable, cell: Drawable, row: int, column: str
) -> DrawableText | DrawableRichText:
    """Require one directly representable text block per native cell."""

    def reject(reason: str) -> ValueError:
        return incompatible(table, f"column {column!r}, row {row} {reason}")

    if len(cell.children) != 1 or not isinstance(
        cell.children[0], (DrawableText, DrawableRichText)
    ):
        raise reject("uses a custom view")
    node = cell.children[0]
    if (
        node.metadata.shadow is not None
        or node.metadata.opacity != 1
        or node.gradient is not None
    ):
        raise reject("uses a shadow, opacity or a gradient")
    if isinstance(node, DrawableText) and node.is_slide_number:
        raise reject("uses a slide-number field")
    if (
        node.metadata.link != table.metadata.link
        or node.metadata.grouped
        or node.rotation
    ):
        raise reject("uses a link, group or rotation")
    if isinstance(node, DrawableRichText) and any(
        line.background is not None
        or any(
            run.background is not None
            or run.underline is not None
            or run.strikethrough is not None
            for run in line.runs
        )
        for line in node.metrics.lines
    ):
        raise reject("uses highlights or text decorations")
    return node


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
        # Keep each shaped line editable, including inline styles and fallback.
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


def add_native_table(shapes: Any, node: DrawableTable, name: str | None) -> Any:
    from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
    from pptx.util import Pt

    if not hasattr(shapes, "add_table"):
        raise incompatible(node, "is inside a PowerPoint shape group")
    geometry = node.geometry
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
        row = node.children[i]
        table.rows[i].height = Pt(row.bounds.height.points)
        assert isinstance(row, DrawableTableRow)
        for j, (spec, cell_view) in enumerate(zip(row_geometry.cells, row.cells)):
            cell = table.cell(i, j)
            if spec.alignment.x not in horizontal or spec.alignment.y not in vertical:
                raise incompatible(node, f"uses fractional alignment in column {j + 1}")
            content = _cell_text(node, cell_view, i + 1, geometry.column_labels[j])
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

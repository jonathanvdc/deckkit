"""Lower explicitly requested, compatible tables to native PowerPoint cells."""

from __future__ import annotations

from itertools import groupby
from typing import Any

from ..drawables import Drawable, DrawableLine, DrawableRichText, DrawableText
from ..drawables.table import DrawableTable, DrawableTableRow
from ..fonts import ResolvedFont
from ..measurement import MeasuredTextRun
from ..structure import SlideLink
from ..units import Length
from ._pptx_drawing import RunLink, apply_font, apply_stroke, rgb_color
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
    source = node.metadata.text_source
    if source is None:
        raise reject("uses text without source geometry")
    if any(
        line.background is not None
        or any(
            run.background is not None
            or run.underline is not None
            or run.strikethrough is not None
            for run in line.reflow_runs()
        )
        for line in source.measured.lines
    ):
        raise reject("uses highlights or text decorations")
    if node.text_placement == "rows":
        raise reject("requires fixed text row positions")
    return node


def _run_style(
    run: MeasuredTextRun,
) -> tuple[ResolvedFont, Length, str, SlideLink | None, float]:
    return run.font, run.nominal_size, run.color, run.link, run.baseline_shift


def _write_cell_text(
    cell: Any, node: DrawableText | DrawableRichText, alignment: Any, link_run: RunLink
) -> None:
    from pptx.enum.text import MSO_AUTO_SIZE
    from pptx.util import Pt

    frame = cell.text_frame
    frame.clear()
    frame.auto_size = MSO_AUTO_SIZE.NONE
    frame.word_wrap = True

    source = node.metadata.text_source
    assert source is not None
    measured = source.measured
    starts = measured.logical_line_starts
    # Native paragraphs reflow. Preserve the font of every word separator,
    # even if the current wrap omitted it from both painted lines.
    for i, (a, b) in enumerate(zip(starts, starts[1:])):
        paragraph = frame.paragraphs[0] if i == 0 else frame.add_paragraph()
        paragraph.alignment = alignment
        paragraph.space_before = paragraph.space_after = Pt(0)
        lines = measured.lines[a:b]
        heights = {line.height for line in lines}
        # A fixed line height applies to the entire paragraph. Let PowerPoint
        # follow the run sizes when the measured lines have different heights.
        paragraph.line_spacing = (
            Pt(lines[0].height.points) if len(heights) == 1 else 1.0
        )
        # The editor can rewrap after a resize. Merge adjacent equivalent
        # formatting regardless of where the measured line ended.
        parts = (part for line in lines for part in line.reflow_runs())
        for (face, size, color, link, shift), group in groupby(parts, _run_style):
            spans = tuple(group)
            run = paragraph.add_run()
            run.text = "".join(part.text for part in spans)
            link_run(run, link)
            apply_font(
                run.font,
                face,
                size,
                color,
                1,
                None,
                baseline_shift=shift,
                explicit_typeface=any(part.explicit_typeface for part in spans),
            )


def add_native_table(
    shapes: Any, node: DrawableTable, name: str | None, link_run: RunLink
) -> Any:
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
            _write_cell_text(cell, content, horizontal[spec.alignment.x], link_run)
            properties = cell._tc.get_or_add_tcPr()
            for edge, line in (
                ("B", geometry.horizontal_rules[i + 1]),
                ("T", geometry.horizontal_rules[i]),
                ("R", geometry.vertical_rules[j]),
                ("L", geometry.vertical_rules[j - 1] if j else None),
            ):
                _border(properties, edge, line)
    return shape

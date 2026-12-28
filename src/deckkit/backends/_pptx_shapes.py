"""Translate leaf drawables into editable PowerPoint shapes."""

from __future__ import annotations

from collections.abc import Iterator, Sequence
from dataclasses import replace
from io import BytesIO
from math import cos, radians, sin
from typing import Any
from uuid import uuid4

from ..drawables import (
    Bounds,
    Drawable,
    DrawableConnector,
    DrawableEllipse,
    DrawableGroup,
    DrawableImage,
    DrawableLine,
    DrawablePath,
    DrawableRectangle,
    DrawableRichText,
    DrawableText,
    PathClose,
    PathCubic,
    PathLine,
    PathMove,
    PathQuadratic,
)
from ..drawables.chart import DrawableChart
from ..drawables.math import DrawableMath
from ..geometry import Point
from ..units import pt
from ._pptx_charts import add_native_chart
from ._pptx_drawing import (
    RunLink,
    apply_fill,
    apply_font,
    apply_indent,
    apply_shadow,
    apply_stroke,
    emu,
    xml_element,
)
from ._pptx_math import add_math
from ._pptx_native import NativeGraphic
from ._pptx_tables import add_native_table


def _path_points(node: DrawablePath) -> list[Point]:
    return [point for command in node.commands for point in command.points]


def _replace_freeform_path(shape: Any, node: DrawablePath) -> None:
    from pptx.oxml.ns import qn
    from pptx.oxml.xmlchemy import OxmlElement

    path = shape.element.find(".//" + qn("a:path"))
    if path is None:
        raise ValueError("PowerPoint freeform shape did not contain a path")
    for command in tuple(path):
        path.remove(command)
    points = _path_points(node)
    min_x = min(emu(point.x) for point in points)
    min_y = min(emu(point.y) for point in points)

    def point(parent: Any, value: Point) -> None:
        item = OxmlElement("a:pt")
        item.set("x", str(emu(value.x) - min_x))
        item.set("y", str(emu(value.y) - min_y))
        parent.append(item)

    for command in node.commands:
        if isinstance(command, PathMove):
            item = OxmlElement("a:moveTo")
            point(item, command.point)
        elif isinstance(command, PathLine):
            item = OxmlElement("a:lnTo")
            point(item, command.point)
        elif isinstance(command, PathQuadratic):
            item = OxmlElement("a:quadBezTo")
            point(item, command.control)
            point(item, command.end)
        elif isinstance(command, PathCubic):
            item = OxmlElement("a:cubicBezTo")
            point(item, command.control1)
            point(item, command.control2)
            point(item, command.end)
        else:
            item = OxmlElement("a:close")
        path.append(item)


def _text_frame_bounds(node: DrawableText | DrawableRichText) -> Bounds:
    bounds = node.content_bounds
    # Some importers reflow premeasured text despite wrap="none". Allow room
    # for their text insets and for small differences in measured font width.
    extra = pt(16) + bounds.width * 0.08
    x, y = bounds.x, bounds.y
    if isinstance(node, DrawableText) and node.is_slide_number:
        x -= extra
    elif node.rotation:
        # Widen from the left text edge in the rotated coordinate system.
        angle = radians(node.rotation)
        x += extra * ((cos(angle) - 1) / 2)
        y += extra * (sin(angle) / 2)
    return Bounds(x, y, bounds.width + extra, bounds.height)


def _text_frame(shape: Any, node: DrawableText | DrawableRichText) -> Any:
    from pptx.enum.text import MSO_ANCHOR, MSO_AUTO_SIZE

    shape.rotation = node.rotation
    frame = shape.text_frame
    frame.margin_left = frame.margin_right = frame.margin_top = frame.margin_bottom = 0
    frame.word_wrap = False
    frame.auto_size = MSO_AUTO_SIZE.NONE
    if node.text_placement == "rows":
        frame.vertical_anchor = MSO_ANCHOR.MIDDLE
    return frame


def _solid_rule_bounds(node: DrawableLine) -> Bounds | None:
    """Represent a flat, axis-aligned stroke as an equivalent filled rule."""
    if node.dash or node.line_cap != "butt":
        return None
    start, end = node.start, node.end
    if start.y == end.y and start.x != end.x:
        return Bounds(
            min(start.x, end.x),
            start.y - node.width / 2,
            max(start.x, end.x) - min(start.x, end.x),
            node.width,
        )
    if start.x == end.x and start.y != end.y:
        return Bounds(
            start.x - node.width / 2,
            min(start.y, end.y),
            node.width,
            max(start.y, end.y) - min(start.y, end.y),
        )
    return None


def _add_text(
    shapes: Any,
    node: DrawableText | DrawableRichText,
    slide_number: int,
    link_run: RunLink,
) -> Any:
    from pptx.enum.text import PP_ALIGN
    from pptx.util import Pt

    opacity = node.metadata.opacity
    shadow = node.metadata.shadow
    b = _text_frame_bounds(node)
    shape = shapes.add_textbox(
        Pt(b.x.points), Pt(b.y.points), Pt(b.width.points), Pt(b.height.points)
    )
    tf = _text_frame(shape, node)
    if isinstance(node, DrawableRichText):
        tf.clear()
        for line_index, visual_line in enumerate(node.metrics.lines):
            paragraph = tf.paragraphs[0] if line_index == 0 else tf.add_paragraph()
            paragraph.space_before = paragraph.space_after = Pt(0)
            paragraph.line_spacing = (
                1.0 if node.text_placement == "rows" else Pt(visual_line.height.points)
            )
            apply_indent(paragraph, visual_line.indent)
            for measured_run in visual_line.glyph_runs():
                run = paragraph.add_run()
                run.text = measured_run.text
                if opacity:
                    link_run(run, measured_run.link)
                apply_font(
                    run.font,
                    measured_run.font,
                    measured_run.nominal_size,
                    measured_run.color,
                    opacity,
                    node.gradient,
                    explicit_typeface=measured_run.explicit_typeface,
                    baseline_shift=measured_run.baseline_shift,
                    shadow=shadow,
                )
    else:
        m = node.metrics
        for i, line in enumerate(m.lines):
            paragraph = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
            paragraph.text = str(slide_number) if node.is_slide_number else line
            paragraph.space_before = paragraph.space_after = Pt(0)
            paragraph.line_spacing = (
                1.0 if node.text_placement == "rows" else Pt(m.line_height.points)
            )
            apply_font(
                paragraph.font,
                node.font,
                node.font_size,
                node.color,
                opacity,
                node.gradient,
                explicit_typeface=node.explicit_typeface,
            )
            for run in paragraph.runs:
                apply_font(
                    run.font,
                    node.font,
                    node.font_size,
                    node.color,
                    opacity,
                    node.gradient,
                    explicit_typeface=node.explicit_typeface,
                    shadow=shadow,
                )
            if node.is_slide_number:
                paragraph.alignment = PP_ALIGN.RIGHT
                (run,) = paragraph.runs
                field = xml_element(
                    "a:fld", id="{" + str(uuid4()).upper() + "}", type="slidenum"
                )
                field.extend(list(run._r))
                paragraph._p.replace(run._r, field)
    return shape


def _add_picture(shapes: Any, node: DrawableImage) -> Any:
    from pptx.oxml.ns import qn
    from pptx.util import Pt

    opacity = node.metadata.opacity
    b = node.content_bounds
    x, y, w, h = b.x.points, b.y.points, b.width.points, b.height.points
    iw, ih = node.intrinsic_pixels
    if node.fit == "contain":
        scale = min(w / iw, h / ih)
        rw, rh = iw * scale, ih * scale
        shape = shapes.add_picture(
            BytesIO(node.data),
            Pt(x + (w - rw) / 2),
            Pt(y + (h - rh) / 2),
            Pt(rw),
            Pt(rh),
        )
    else:
        shape = shapes.add_picture(BytesIO(node.data), Pt(x), Pt(y), Pt(w), Pt(h))
        scale = max(w / iw, h / ih)
        shape.crop_left = shape.crop_right = (1 - w / (iw * scale)) / 2
        shape.crop_top = shape.crop_bottom = (1 - h / (ih * scale)) / 2
    if opacity < 1:
        blip = shape.element.find(".//" + qn("a:blip"))
        blip.append(xml_element("a:alphaModFix", amt=round(opacity * 100000)))
    return shape


def _freeform(shapes: Any, points: Sequence[Point], *, close: bool) -> Any:
    builder = shapes.build_freeform(emu(points[0].x), emu(points[0].y), scale=1)
    builder.add_line_segments(
        [(emu(point.x), emu(point.y)) for point in points[1:]], close=close
    )
    return builder.convert_to_shape()


def _add_line(shapes: Any, node: DrawableLine | DrawableConnector) -> Any:
    from pptx.enum.shapes import MSO_CONNECTOR, MSO_SHAPE
    from pptx.util import Pt

    opacity = node.metadata.opacity
    rule = _solid_rule_bounds(node) if isinstance(node, DrawableLine) else None
    if rule is not None:
        # Quick Look can render filled rules directly in its slide
        # preview instead of caching a separate drawing for each line.
        shape = shapes.add_shape(
            MSO_SHAPE.RECTANGLE,
            Pt(rule.x.points),
            Pt(rule.y.points),
            Pt(rule.width.points),
            Pt(rule.height.points),
        )
        apply_fill(shape.fill, node.color, node.opacity * opacity)
        shape.line.fill.background()
    else:
        if isinstance(node, DrawableConnector) and len(node.points) > 2:
            shape = _freeform(shapes, node.points, close=False)
            shape.fill.background()
        else:
            shape = shapes.add_connector(
                MSO_CONNECTOR.STRAIGHT,
                Pt(node.start.x.points),
                Pt(node.start.y.points),
                Pt(node.end.x.points),
                Pt(node.end.y.points),
            )
        apply_stroke(
            shape.line,
            node.color,
            node.width,
            node.dash,
            node.opacity * opacity,
            node.line_cap,
            node.line_join,
        )
    if isinstance(node, DrawableConnector):
        line = shape.line._get_or_add_ln()
        if node.start_marker == "arrow":
            line.append(xml_element("a:headEnd", type="triangle"))
        if node.end_marker == "arrow":
            line.append(xml_element("a:tailEnd", type="triangle"))
    return shape


def _add_geometry(
    shapes: Any, node: DrawableRectangle | DrawableEllipse | DrawablePath
) -> Any:
    from pptx.enum.shapes import MSO_SHAPE
    from pptx.util import Pt

    opacity = node.metadata.opacity
    if isinstance(node, DrawablePath):
        points = _path_points(node)
        if not points:
            return None
        shape = _freeform(
            shapes,
            points,
            close=any(isinstance(command, PathClose) for command in node.commands),
        )
        _replace_freeform_path(shape, node)
    else:
        b = node.content_bounds
        w, h = b.width.points, b.height.points
        if isinstance(node, DrawableEllipse):
            kind = MSO_SHAPE.OVAL
        elif node.corner_radius.points > 0:
            kind = MSO_SHAPE.ROUNDED_RECTANGLE
        else:
            kind = MSO_SHAPE.RECTANGLE
        shape = shapes.add_shape(kind, Pt(b.x.points), Pt(b.y.points), Pt(w), Pt(h))
        if isinstance(node, DrawableRectangle) and node.corner_radius.points > 0:
            # DrawingML stores a fraction of the shorter side.
            shape.adjustments[0] = node.corner_radius.points / min(w, h)

    if isinstance(node, DrawableRectangle):
        apply_fill(shape.fill, node.color, node.fill_opacity * opacity, node.gradient)
    elif node.fill is None:
        shape.fill.background()
    else:
        apply_fill(shape.fill, node.fill, node.fill_opacity * opacity)
    if node.stroke is None or isinstance(node, DrawableRectangle):
        shape.line.fill.background()
    if node.stroke is not None:
        apply_stroke(
            shape.line,
            node.stroke,
            node.stroke_width,
            node.dash,
            node.stroke_opacity * opacity,
            node.line_cap,
            node.line_join,
        )
    return shape


def _add_node(
    shapes: Any,
    node: Drawable,
    slide_number: int,
    *,
    name: str | None = None,
    link_run: RunLink,
) -> Any:
    from pptx.oxml.ns import qn

    if isinstance(node, (DrawableText, DrawableRichText)):
        shape = _add_text(shapes, node, slide_number, link_run)
    elif isinstance(node, DrawableMath):
        shape = add_math(shapes, node)
    elif isinstance(node, DrawableImage):
        shape = _add_picture(shapes, node)
    elif isinstance(node, (DrawableConnector, DrawableLine)):
        shape = _add_line(shapes, node)
    elif isinstance(node, (DrawableRectangle, DrawableEllipse, DrawablePath)):
        shape = _add_geometry(shapes, node)
        if shape is None:
            return None
    elif isinstance(node, DrawableGroup):
        return None
    else:
        raise TypeError(f"PPTX cannot render {type(node).__name__}")
    # Generated geometry takes its appearance from the scene, including the
    # absence of effects. The default shape style can add a theme shadow.
    style = shape.element.find(qn("p:style"))
    if style is not None:
        effect = style.find(qn("a:effectRef"))
        if effect is not None:
            effect.set("idx", "0")
    shadow = node.metadata.shadow
    if shadow is not None and not isinstance(node, (DrawableText, DrawableRichText)):
        apply_shadow(
            shape.element.find(qn("p:spPr")), shadow, "a:scene3d", "a:sp3d", "a:extLst"
        )
    shape.name = name or node.identity
    return shape


def _text_rows(
    node: DrawableText | DrawableRichText,
) -> Iterator[DrawableText | DrawableRichText]:
    rows: Iterator[DrawableText | DrawableRichText]
    if isinstance(node, DrawableText):
        metrics = node.metrics
        rows = (
            replace(
                node,
                metrics=replace(metrics, lines=(line,), height=metrics.line_height),
            )
            for line in metrics.lines
        )
    else:
        rich_metrics = node.metrics
        rows = (
            replace(
                node, metrics=replace(rich_metrics, lines=(line,), height=line.height)
            )
            for line in rich_metrics.lines
        )
    bounds = node.content_bounds
    y = bounds.y
    for row in rows:
        height = row.metrics.height
        yield replace(row, content_bounds=replace(bounds, y=y, height=height))
        y += height


def add_shapes(
    shapes: Any,
    node: Drawable,
    slide_number: int,
    *,
    name: str | None = None,
    link_run: RunLink,
) -> tuple[Any, ...]:
    if isinstance(node, DrawableConnector) and node.geometry.interrupted:
        group = shapes.add_group_shape()
        group.name = name or node.identity
        for i, piece in enumerate(node.fragments()):
            _add_node(
                group.shapes,
                piece,
                slide_number,
                link_run=link_run,
                name=f"{group.name}/part:{i}",
            )
        group.shapes._recalculate_extents()
        return (group,)
    if isinstance(node, NativeGraphic):
        if isinstance(node.source, DrawableChart):
            return (add_native_chart(shapes, node.source, name),)
        return (add_native_table(shapes, node.source, name, link_run),)
    shadow = node.metadata.shadow
    highlighted = isinstance(node, DrawableRichText) and any(
        isinstance(child, DrawableRectangle) for child in node.children
    )
    rows = (
        isinstance(node, (DrawableText, DrawableRichText))
        and node.text_placement == "rows"
        and len(node.metrics.lines) > 1
    )
    if (highlighted and shadow is not None) or (
        node.metadata.grouped and (highlighted or rows)
    ):
        # Text split into runs and highlights still represents one object.
        group = shapes.add_group_shape()
        group.name = name or node.identity
        if shadow is not None:
            apply_shadow(group.element.grpSpPr, shadow, "a:scene3d", "a:extLst")
        plain = replace(
            node, metadata=replace(node.metadata, shadow=None, grouped=False)
        )
        add_shapes(
            group.shapes,
            plain,
            slide_number,
            link_run=link_run,
            name=f"{group.name}/text",
        )
        return (group,)
    backgrounds = (
        tuple(
            _add_node(
                shapes,
                child,
                slide_number,
                link_run=link_run,
                name=(name or node.identity)
                + child.identity.removeprefix(node.identity),
            )
            for child in node.children
            if isinstance(child, DrawableRectangle)
        )
        if isinstance(node, DrawableRichText)
        else ()
    )
    if (
        isinstance(node, (DrawableText, DrawableRichText))
        and node.text_placement == "rows"
    ):
        row_name = name or node.identity
        if len(node.metrics.lines) == 1:
            return (
                *backgrounds,
                _add_node(shapes, node, slide_number, link_run=link_run, name=row_name),
            )
        textboxes = tuple(
            _add_node(
                shapes,
                row,
                slide_number,
                link_run=link_run,
                name=f"{row_name}/row:{index}",
            )
            for index, row in enumerate(_text_rows(node))
        )
        return (*backgrounds, *textboxes)
    return (
        *backgrounds,
        _add_node(shapes, node, slide_number, link_run=link_run, name=name),
    )

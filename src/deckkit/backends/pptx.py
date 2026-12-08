"""Static slides and native PowerPoint presentation builds."""

from __future__ import annotations

from collections.abc import Iterator, Sequence
from dataclasses import dataclass, replace
from io import BytesIO
from itertools import chain
from math import atan2, cos, degrees, hypot, radians, sin
from os import PathLike
from typing import Any
from uuid import uuid4

from .._diagnostics import SlideLocation
from ..animation import (
    BuildProgram,
    EffectInstance,
    EffectKind,
    VisualState,
)
from ..compiler import CompiledDeck, CompiledSlide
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
from ..effects import ResolvedShadow, ShadowFallback
from ..fonts import EmbeddedFont, ResolvedFont
from ..geometry import Point
from ..paint import ResolvedLinearGradient
from ..units import Length, pt
from ._pptx_fonts import collect_embedded_fonts, embed_font_parts
from ._pptx_shadows import prepare as prepare_shadows
from ._pptx_tables import NativeTable, add_native_table, lower_native_tables
from .pptx_animation import PptxBehaviorKind, PptxTrigger, _same_size, plan_slide


def _color(value: str) -> Any:
    from pptx.dml.color import RGBColor

    return RGBColor.from_string(value[1:])  # type: ignore[no-untyped-call]


def _apply_font(
    target: Any,
    face: ResolvedFont,
    size: Length,
    color: str,
    opacity: float,
    gradient: ResolvedLinearGradient | None,
    *,
    explicit_typeface: bool = False,
    shadow: ResolvedShadow | None = None,
) -> None:
    from pptx.util import Pt

    typeface = face.powerpoint_typeface
    target.name = typeface.name
    if explicit_typeface:
        # DrawingML chooses a font slot according to the script in the run.
        latin = target._element.latin
        for tag in ("a:sym", "a:cs", "a:ea"):
            latin.addnext(_element(tag, typeface=typeface.name))
    target.size = Pt(size.points)
    target.bold = typeface.bold
    target.italic = typeface.italic
    _apply_fill(target.fill, color, opacity, gradient)
    if shadow is not None:
        _apply_shadow(target._element, shadow, "a:latin")


def _apply_shadow(properties: Any, shadow: ResolvedShadow, *successors: str) -> None:
    from pptx.oxml.ns import qn

    effects = properties.find(qn("a:effectLst"))
    if effects is None:
        effects = _element("a:effectLst")
        properties.insert_element_before(effects, *successors)
    angle = degrees(atan2(shadow.y.points, shadow.x.points)) % 360
    native = _element(
        "a:outerShdw",
        blurRad=_path_coordinate(shadow.radius),
        dist=round(hypot(shadow.x.points, shadow.y.points) * 12700),
        dir=round(angle * 60000) % 21600000,
        algn="ctr",
        rotWithShape=0,
    )
    color = _element("a:srgbClr", val=shadow.color[1:])
    color.append(_element("a:alpha", val=round(shadow.opacity * 100000)))
    native.append(color)
    effects.append(native)


def _apply_fill(
    fill: Any,
    color: str,
    opacity: float,
    gradient: ResolvedLinearGradient | None = None,
) -> None:
    if gradient is None:
        fill.solid()
        fill.fore_color.rgb = _color(color)
        _apply_alpha(fill._xPr, opacity)
        return
    fill.gradient()
    element = fill._xPr.get_or_change_to_gradFill()
    element.set("rotWithShape", "1")
    stops = _element("a:gsLst")
    for stop in gradient.stops:
        item = _element("a:gs", pos=round(stop.offset * 100000))
        item.append(_element("a:srgbClr", val=stop.color[1:]))
        _apply_alpha(item, stop.opacity * opacity)
        stops.append(item)
    element[:] = [
        stops,
        _element("a:lin", ang=round(gradient.angle * 60000) % 21600000, scaled="0"),
    ]


def _apply_stroke(
    line: Any,
    color: str,
    width: Any,
    dash: tuple[Any, ...] = (),
    opacity: float = 1.0,
    line_cap: str = "butt",
    line_join: str = "miter",
) -> None:
    from pptx.oxml.ns import qn
    from pptx.oxml.xmlchemy import OxmlElement
    from pptx.util import Pt

    line.color.rgb = _color(color)
    line.width = Pt(width.points)
    element = line._get_or_add_ln()
    _apply_alpha(element, opacity)
    element.set("cap", {"butt": "flat", "round": "rnd", "square": "sq"}[line_cap])
    for existing in tuple(element):
        if existing.tag in (qn("a:round"), qn("a:bevel"), qn("a:miter")):
            element.remove(existing)
    for existing in tuple(element):
        if existing.tag in (qn("a:prstDash"), qn("a:custDash")):
            element.remove(existing)
    if dash:
        values = dash if len(dash) % 2 == 0 else dash + dash
        custom = OxmlElement("a:custDash")
        for index in range(0, len(values), 2):
            item = OxmlElement("a:ds")
            item.set(
                "d", str(max(1, round(values[index].points / width.points * 100000)))
            )
            item.set(
                "sp",
                str(max(1, round(values[index + 1].points / width.points * 100000))),
            )
            custom.append(item)
        element.append(custom)
    join = OxmlElement(
        {"miter": "a:miter", "round": "a:round", "bevel": "a:bevel"}[line_join]
    )
    if line_join == "miter":
        join.set("lim", "800000")
    element.append(join)


def _apply_alpha(element: Any, opacity: float) -> None:
    from pptx.oxml.ns import qn
    from pptx.oxml.xmlchemy import OxmlElement

    color = element.find(".//" + qn("a:srgbClr"))
    if color is None:
        return
    for existing in tuple(color):
        if existing.tag == qn("a:alpha"):
            color.remove(existing)
    if opacity < 1:
        alpha = OxmlElement("a:alpha")
        alpha.set("val", str(round(opacity * 100000)))
        color.append(alpha)


def _path_points(node: DrawablePath) -> list[Point]:
    return [point for command in node.commands for point in command.points]


def _path_coordinate(value: Length) -> int:
    return round(value.points * 12700)


def _replace_freeform_path(shape: Any, node: DrawablePath) -> None:
    from pptx.oxml.ns import qn
    from pptx.oxml.xmlchemy import OxmlElement

    path = shape.element.find(".//" + qn("a:path"))
    if path is None:
        raise ValueError("PowerPoint freeform shape did not contain a path")
    for command in tuple(path):
        path.remove(command)
    points = _path_points(node)
    min_x = min(_path_coordinate(point.x) for point in points)
    min_y = min(_path_coordinate(point.y) for point in points)

    def point(parent: Any, value: Point) -> None:
        item = OxmlElement("a:pt")
        item.set("x", str(_path_coordinate(value.x) - min_x))
        item.set("y", str(_path_coordinate(value.y) - min_y))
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


def _add_node(
    shapes: Any, node: Drawable, slide_number: int, *, name: str | None = None
) -> Any:
    from pptx.enum.shapes import MSO_CONNECTOR, MSO_SHAPE
    from pptx.enum.text import PP_ALIGN
    from pptx.oxml.ns import qn
    from pptx.oxml.xmlchemy import OxmlElement
    from pptx.util import Pt

    opacity = node.metadata.opacity
    shadow = node.metadata.shadow
    if isinstance(node, (DrawableText, DrawableRichText)):
        b = _text_frame_bounds(node)
        x, y, w, h = b.x.points, b.y.points, b.width.points, b.height.points
    elif isinstance(
        node,
        (
            DrawableRectangle,
            DrawableEllipse,
            DrawableImage,
        ),
    ):
        b = node.content_bounds
        x, y, w, h = b.x.points, b.y.points, b.width.points, b.height.points
    if isinstance(node, DrawableRectangle):
        radius = node.corner_radius.points
        shape = shapes.add_shape(
            MSO_SHAPE.ROUNDED_RECTANGLE if radius > 0 else MSO_SHAPE.RECTANGLE,
            Pt(x),
            Pt(y),
            Pt(w),
            Pt(h),
        )
        if radius > 0:
            # DrawingML expresses this adjustment as a fraction of the shape's
            # shorter side; Deckkit's public value is an absolute length.
            shape.adjustments[0] = radius / min(w, h)
        _apply_fill(shape.fill, node.color, node.fill_opacity * opacity, node.gradient)
        shape.line.fill.background()
        if node.stroke is not None:
            _apply_stroke(
                shape.line,
                node.stroke,
                node.stroke_width,
                node.dash,
                node.stroke_opacity * opacity,
                node.line_cap,
                node.line_join,
            )
    elif isinstance(node, DrawableEllipse):
        shape = shapes.add_shape(MSO_SHAPE.OVAL, Pt(x), Pt(y), Pt(w), Pt(h))
        if node.fill is None:
            shape.fill.background()
        else:
            shape.fill.solid()
            shape.fill.fore_color.rgb = _color(node.fill)
            _apply_alpha(shape.fill._xPr, node.fill_opacity * opacity)
        if node.stroke is None:
            shape.line.fill.background()
        else:
            _apply_stroke(
                shape.line,
                node.stroke,
                node.stroke_width,
                node.dash,
                node.stroke_opacity * opacity,
                node.line_cap,
                node.line_join,
            )
    elif isinstance(node, DrawableRichText):
        shape = shapes.add_textbox(Pt(x), Pt(y), Pt(w), Pt(h))
        tf = _text_frame(shape, node)
        tf.clear()
        for line_index, visual_line in enumerate(node.metrics.lines):
            paragraph = tf.paragraphs[0] if line_index == 0 else tf.add_paragraph()
            paragraph.space_before = paragraph.space_after = Pt(0)
            paragraph.line_spacing = (
                1.0 if node.text_placement == "rows" else Pt(visual_line.height.points)
            )
            for measured_run in visual_line.runs:
                run = paragraph.add_run()
                run.text = measured_run.text
                _apply_font(
                    run.font,
                    measured_run.font,
                    measured_run.font_size,
                    measured_run.color,
                    opacity,
                    node.gradient,
                    explicit_typeface=measured_run.explicit_typeface,
                    shadow=shadow,
                )
    elif isinstance(node, DrawableText):
        m = node.metrics
        shape = shapes.add_textbox(Pt(x), Pt(y), Pt(w), Pt(h))
        tf = _text_frame(shape, node)
        for i, line in enumerate(m.lines):
            paragraph = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
            paragraph.text = str(slide_number) if node.is_slide_number else line
            paragraph.space_before = paragraph.space_after = Pt(0)
            paragraph.line_spacing = (
                1.0 if node.text_placement == "rows" else Pt(m.line_height.points)
            )
            _apply_font(
                paragraph.font,
                node.font,
                node.font_size,
                node.color,
                opacity,
                node.gradient,
                explicit_typeface=node.explicit_typeface,
            )
            for run in paragraph.runs:
                _apply_font(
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
                field = _element(
                    "a:fld", id="{" + str(uuid4()).upper() + "}", type="slidenum"
                )
                field.extend(list(run._r))
                paragraph._p.replace(run._r, field)
    elif isinstance(node, DrawableImage):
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
            blip.append(_element("a:alphaModFix", amt=round(opacity * 100000)))
    elif isinstance(node, (DrawableConnector, DrawableLine)):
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
            _apply_fill(shape.fill, node.color, node.opacity * opacity)
            shape.line.fill.background()
        else:
            shape = shapes.add_connector(
                MSO_CONNECTOR.STRAIGHT,
                Pt(node.start.x.points),
                Pt(node.start.y.points),
                Pt(node.end.x.points),
                Pt(node.end.y.points),
            )
            _apply_stroke(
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
            if node.start_cap == "arrow":
                start = OxmlElement("a:headEnd")
                start.set("type", "triangle")
                line.append(start)
            if node.end_cap == "arrow":
                end = OxmlElement("a:tailEnd")
                end.set("type", "triangle")
                line.append(end)
    elif isinstance(node, DrawablePath):
        points = _path_points(node)
        if not points:
            return None
        builder = shapes.build_freeform(
            _path_coordinate(points[0].x),
            _path_coordinate(points[0].y),
            scale=1,
        )
        builder.add_line_segments(
            [
                (_path_coordinate(point.x), _path_coordinate(point.y))
                for point in points[1:]
            ],
            close=any(isinstance(command, PathClose) for command in node.commands),
        )
        shape = builder.convert_to_shape()
        _replace_freeform_path(shape, node)
        if node.fill is None:
            shape.fill.background()
        else:
            shape.fill.solid()
            shape.fill.fore_color.rgb = _color(node.fill)
            _apply_alpha(shape.fill._xPr, node.fill_opacity * opacity)
        if node.stroke is None:
            shape.line.fill.background()
        else:
            _apply_stroke(
                shape.line,
                node.stroke,
                node.stroke_width,
                node.dash,
                node.stroke_opacity * opacity,
                node.line_cap,
                node.line_join,
            )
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
    if shadow is not None and not isinstance(node, (DrawableText, DrawableRichText)):
        _apply_shadow(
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


def _add_shapes(
    shapes: Any, node: Drawable, slide_number: int, *, name: str | None = None
) -> tuple[Any, ...]:
    if isinstance(node, NativeTable):
        return (add_native_table(shapes, node, name),)
    shadow = node.metadata.shadow
    if (
        shadow is not None
        and isinstance(node, DrawableRichText)
        and any(isinstance(child, DrawableRectangle) for child in node.children)
    ):
        # The text and its highlights paint a single silhouette.
        group = shapes.add_group_shape()
        group.name = name or node.identity
        _apply_shadow(group.element.grpSpPr, shadow, "a:scene3d", "a:extLst")
        plain = replace(node, metadata=replace(node.metadata, shadow=None))
        _add_shapes(group.shapes, plain, slide_number, name=name)
        return (group,)
    backgrounds = (
        tuple(
            _add_node(shapes, child, slide_number)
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
            return (*backgrounds, _add_node(shapes, node, slide_number, name=row_name))
        textboxes = tuple(
            _add_node(shapes, row, slide_number, name=f"{row_name}/row:{index}")
            for index, row in enumerate(_text_rows(node))
        )
        return (*backgrounds, *textboxes)
    return (*backgrounds, _add_node(shapes, node, slide_number, name=name))


def _new_presentation(width: float, height: float) -> Any:
    from pptx import Presentation
    from pptx.util import Pt

    prs = Presentation()
    prs.slide_width, prs.slide_height = Pt(width), Pt(height)
    return prs


def render(
    deck: CompiledDeck,
    path: str | PathLike[str],
    *,
    embed_fonts: bool = False,
    embedded_fonts: Sequence[EmbeddedFont] = (),
    shadow_fallback: ShadowFallback = ShadowFallback.ERROR,
) -> None:
    """Render logical slides, optionally embedding all resolved text faces."""
    if not isinstance(shadow_fallback, ShadowFallback):
        raise TypeError("shadow_fallback must be a ShadowFallback")
    if not deck.slides:
        raise ValueError("At least one slide is required")
    first = deck.slides[0].initial.drawable
    prs = _new_presentation(first.bounds.width.points, first.bounds.height.points)
    locations = [
        SlideLocation(number, slide.label)
        for number, slide in enumerate(deck.slides, start=1)
    ]
    for location, compiled_slide in zip(locations, deck.slides):
        with location.context():
            layout = compiled_slide.initial.drawable
            if (layout.bounds.width, layout.bounds.height) != (
                first.bounds.width,
                first.bounds.height,
            ):
                raise ValueError("PPTX slides must share a canvas size")
            lowered = lower_native_tables(compiled_slide, location)
            _render_slide(
                prs, prepare_shadows(lowered, shadow_fallback, location), location
            )
    endpoints = (
        (location, step, state.drawable)
        for location, slide in zip(locations, deck.slides)
        for step, state in enumerate(slide.states)
    )
    intermediate = (
        (location, step, effect.after.drawable)
        for location, slide in zip(locations, deck.slides)
        for step, build in enumerate(slide.animation.builds, start=1)
        for effect in build.effects
        if effect.local_slot is not None and effect.after is not None
    )
    fonts, uses = collect_embedded_fonts(
        chain(endpoints, intermediate), embedded_fonts, include_custom=embed_fonts
    )
    embed_font_parts(prs, fonts, uses)
    prs.save(str(path))


@dataclass(frozen=True)
class _GroupKey:
    identity: str
    shadow: ResolvedShadow | None


_GroupAddress = tuple[_GroupKey, ...]


@dataclass(frozen=True)
class _ExportItem:
    node: Drawable
    parent: _GroupAddress

    @property
    def group_address(self) -> _GroupAddress:
        return (*self.parent, _GroupKey(self.node.identity, self.node.metadata.shadow))


def _export_items(
    root: Drawable,
    native_groups: set[str],
    slots: set[str],
) -> dict[str, _ExportItem]:
    """Retain authored groups and groups needed to carry a native shadow."""
    items: dict[str, _ExportItem] = {}

    def visit(node: Drawable, parent: tuple[_GroupKey, ...]) -> None:
        if isinstance(node, DrawableGroup):
            if node.metadata.grouped or node.identity in native_groups:
                item = _ExportItem(node, parent)
                items[node.identity] = item
                parent = item.group_address
            elif node.identity in slots:
                items[node.identity] = _ExportItem(node, parent)
            for child in node.children:
                visit(child, parent)
        else:
            items[node.identity] = _ExportItem(node, parent)

    visit(root, ())
    return items


def _drawing_orders(
    states: Sequence[dict[str, _ExportItem]],
) -> dict[_GroupAddress, tuple[str, ...] | None]:
    predecessors: dict[_GroupAddress, dict[str, dict[str, None]]] = {}
    for state in states:
        previous: dict[_GroupAddress, str] = {}
        for identity, item in state.items():
            parent = item.parent
            siblings = predecessors.setdefault(parent, {})
            earlier = siblings.setdefault(identity, {})
            if parent in previous:
                earlier[previous[parent]] = None
            previous[parent] = identity

    return {
        parent: _order_siblings(siblings) for parent, siblings in predecessors.items()
    }


def _order_siblings(predecessors: dict[str, dict[str, None]]) -> tuple[str, ...] | None:
    # Visit siblings in the order they first appear, moving their predecessors
    # forward only when needed. Use a stack so long shape chains can be sorted.
    remaining = set(predecessors)
    active: set[str] = set()
    ordered: list[str] = []
    for identity, dependencies in predecessors.items():
        if identity not in remaining:
            continue
        active.add(identity)
        pending = [(identity, iter(dependencies))]
        while pending:
            current, earlier = pending[-1]
            dependency = next(earlier, None)
            if dependency is None:
                pending.pop()
                active.remove(current)
                remaining.remove(current)
                ordered.append(current)
            elif dependency in active:
                # An authored layer swap needs multiple stacking orders.
                return None
            elif dependency in remaining:
                active.add(dependency)
                pending.append((dependency, iter(predecessors[dependency])))
    return tuple(ordered)


def _order_shape_elements(
    tree: Any, order: tuple[str, ...], elements: dict[str, list[Any]]
) -> None:
    previous = tree.grpSpPr
    # Build-local elements without an authored position stay in emission
    # order after the siblings with authored positions.
    for identity in order:
        for element in elements.get(identity, ()):
            if previous.getnext() is not element:
                previous.addnext(element)
            previous = element


def _walk_shapes(shapes: Any) -> Iterator[Any]:
    for shape in shapes:
        yield shape
        if hasattr(shape, "shapes"):
            yield from _walk_shapes(shape.shapes)


def _element(name: str, **attributes: object) -> Any:
    from pptx.oxml.xmlchemy import OxmlElement

    result = OxmlElement(name)
    for key, value in attributes.items():
        result.set(key.rstrip("_"), str(value))
    return result


def _common_behavior(
    parent: Any,
    node_id: int,
    duration: int,
    shape_id: int,
    *,
    delay: int | None = None,
    hold: bool = True,
) -> int:
    behavior = _element("p:cBhvr")
    parent.append(behavior)
    attributes: dict[str, object] = {"id": node_id, "dur": max(duration, 1)}
    if hold:
        attributes["fill"] = "hold"
    time_node = _element("p:cTn", **attributes)
    if delay is not None:
        conditions = _element("p:stCondLst")
        conditions.append(_element("p:cond", delay=delay))
        time_node.append(conditions)
    behavior.append(time_node)
    target = _element("p:tgtEl")
    target.append(_element("p:spTgt", spid=shape_id))
    behavior.append(target)
    return node_id + 1


def _set_visibility(
    shape_id: int, node_id: int, visible: bool, *, delay: int = 0
) -> tuple[Any, int]:
    result = _element("p:set")
    node_id = _common_behavior(result, node_id, 1, shape_id, delay=delay)
    behavior = result.find(
        "{http://schemas.openxmlformats.org/presentationml/2006/main}cBhvr"
    )
    names = _element("p:attrNameLst")
    name = _element("p:attrName")
    name.text = "style.visibility"
    names.append(name)
    behavior.append(names)
    destination = _element("p:to")
    destination.append(_element("p:strVal", val=("visible" if visible else "hidden")))
    result.append(destination)
    return result, node_id


def _effect_elements(
    kind: PptxBehaviorKind,
    shape_id: int,
    node_id: int,
    duration: int,
    motion_path: str | None = None,
) -> tuple[list[Any], int]:
    if kind is PptxBehaviorKind.MOTION:
        assert motion_path is not None
        result = _element(
            "p:animMotion",
            origin="layout",
            path=motion_path,
            pathEditMode="relative",
            ptsTypes="",
        )
        node_id = _common_behavior(result, node_id, duration, shape_id)
        behavior = result.find(
            "{http://schemas.openxmlformats.org/presentationml/2006/main}cBhvr"
        )
        names = _element("p:attrNameLst")
        for value in ("ppt_x", "ppt_y"):
            item = _element("p:attrName")
            item.text = value
            names.append(item)
        behavior.append(names)
        return [result], node_id
    if kind is PptxBehaviorKind.APPEAR:
        result, node_id = _set_visibility(shape_id, node_id, True)
        return [result], node_id
    if kind is PptxBehaviorKind.DISAPPEAR:
        result, node_id = _set_visibility(shape_id, node_id, False)
        return [result], node_id
    transition = "out" if kind is PptxBehaviorKind.FADE_OUT else "in"
    result = _element("p:animEffect", transition=transition, filter="fade")
    node_id = _common_behavior(result, node_id, duration, shape_id, hold=False)
    if kind is PptxBehaviorKind.FADE_IN:
        visibility, node_id = _set_visibility(shape_id, node_id, True)
        return [visibility, result], node_id
    visibility, node_id = _set_visibility(
        shape_id, node_id, False, delay=max(duration - 1, 0)
    )
    return [result, visibility], node_id


def _preset(kind: PptxBehaviorKind) -> tuple[int | None, str | None]:
    if kind is PptxBehaviorKind.MOTION:
        # PowerPoint classifies native motion effects separately from generic
        # behaviors. Without the path preset metadata, clients can retain the
        # timing row but ignore the animMotion payload during playback.
        return 42, "path"
    if kind in (PptxBehaviorKind.FADE_IN, PptxBehaviorKind.FADE_OUT):
        return 10, "exit" if kind is PptxBehaviorKind.FADE_OUT else "entr"
    if kind in (PptxBehaviorKind.APPEAR, PptxBehaviorKind.DISAPPEAR):
        return 1, "exit" if kind is PptxBehaviorKind.DISAPPEAR else "entr"
    return None, None


def _append_timing(
    slide: Any,
    compiled_slide: CompiledSlide,
    shape_ids: dict[tuple[str, tuple[int, int]], tuple[int, ...]],
    shape_origins: dict[tuple[str, tuple[int, int]], Bounds],
    location: SlideLocation,
) -> None:
    plan = plan_slide(compiled_slide, location=location)
    slide_bounds = compiled_slide.initial.drawable.bounds
    timing = _element("p:timing")
    timing_list = _element("p:tnLst")
    timing.append(timing_list)
    root = _element("p:par")
    timing_list.append(root)
    root_time = _element(
        "p:cTn", id=1, dur="indefinite", restart="never", nodeType="tmRoot"
    )
    root.append(root_time)
    root_children = _element("p:childTnLst")
    root_time.append(root_children)
    sequence_node = _element("p:seq", concurrent=1, nextAc="seek")
    root_children.append(sequence_node)
    sequence_time = _element("p:cTn", id=2, dur="indefinite", nodeType="mainSeq")
    sequence_node.append(sequence_time)
    sequence_children = _element("p:childTnLst")
    sequence_time.append(sequence_children)

    node_id = 3
    initial_version = (0, 0)
    active_version = {
        identity: initial_version
        for identity, version in shape_ids
        if version == initial_version
    }
    effect_counts: dict[int, int] = {}
    click_children: Any = None
    effects_element: Any = None
    group_start = build_start = build_end = 0
    for build_index, (source, lowered) in enumerate(
        zip(compiled_slide.animation.builds, plan.builds), start=1
    ):
        on_click = lowered.trigger is PptxTrigger.ON_CLICK
        if on_click or click_children is None:
            # The main sequence seeks between these groups on Back and Forward.
            click_par = _element("p:par")
            sequence_children.append(click_par)
            click_time = _element("p:cTn", id=node_id, fill="hold")
            node_id += 1
            click_par.append(click_time)
            conditions = _element("p:stCondLst")
            conditions.append(_element("p:cond", delay="indefinite"))
            if not on_click:
                begin = _element("p:cond", evt="onBegin", delay=0)
                begin.append(_element("p:tn", val=sequence_time.get("id")))
                conditions.append(begin)
            click_time.append(conditions)
            click_children = _element("p:childTnLst")
            click_time.append(click_children)
            effects_element = None
            build_start = build_end = 0

        after_previous = lowered.trigger is PptxTrigger.AFTER_PREVIOUS
        build_start = (build_end if after_previous else build_start) + lowered.delay_ms
        build_end = build_start
        # After Previous starts a new parallel group at an offset from the click.
        # With Previous shares the last parallel group and offsets its effects.
        if effects_element is None or after_previous:
            group_start = build_start
            synchronized = _element("p:par")
            click_children.append(synchronized)
            synchronized_time = _element("p:cTn", id=node_id, fill="hold")
            node_id += 1
            synchronized.append(synchronized_time)
            conditions = _element("p:stCondLst")
            conditions.append(_element("p:cond", delay=group_start))
            synchronized_time.append(conditions)
            effects_element = _element("p:childTnLst")
            synchronized_time.append(effects_element)
        effect_number = 0

        for index, (effect, behavior) in enumerate(
            zip(source.effects, lowered.behaviors)
        ):
            version = (build_index, index)
            targets: list[tuple[PptxBehaviorKind, tuple[int, int]]] = []
            current = active_version.get(effect.identity, initial_version)
            if behavior.kind is PptxBehaviorKind.CROSSFADE:
                targets.append((PptxBehaviorKind.FADE_OUT, current))
                targets.append((PptxBehaviorKind.FADE_IN, version))
                active_version[effect.identity] = version
            elif (
                behavior.kind is PptxBehaviorKind.DISCRETE
                and effect.kind is EffectKind.CHANGE
            ):
                targets.append((PptxBehaviorKind.DISAPPEAR, current))
                targets.append((PptxBehaviorKind.APPEAR, version))
                active_version[effect.identity] = version
            elif (
                behavior.kind is PptxBehaviorKind.DISCRETE
                and effect.kind is EffectKind.MOVE
            ):
                assert behavior.before is not None and behavior.after is not None
                if not _same_size(behavior.before, behavior.after):
                    targets.append((PptxBehaviorKind.DISAPPEAR, current))
                    targets.append((PptxBehaviorKind.APPEAR, version))
                    active_version[effect.identity] = version
                else:
                    targets.append((PptxBehaviorKind.MOTION, current))
            else:
                if effect.kind is EffectKind.INSERT:
                    current = version
                    active_version[effect.identity] = current
                targets.append((behavior.kind, current))
            with location.context(build_index):
                target_shapes = [
                    (kind, version, shape_id)
                    for kind, version in targets
                    for shape_id in shape_ids[(effect.identity, version)]
                ]
            for target_kind, target_version, shape_id in target_shapes:
                group_id = effect_counts.get(shape_id, 0)
                effect_counts[shape_id] = group_id + 1
                motion_path = None
                if target_kind is PptxBehaviorKind.MOTION:
                    assert behavior.before is not None and behavior.after is not None
                    # PowerPoint anchors every path to the emitted shape's layout position.
                    with location.context(build_index):
                        origin = shape_origins[(effect.identity, target_version)]
                    width, height = (
                        slide_bounds.width.points,
                        slide_bounds.height.points,
                    )
                    start_x = (behavior.before.x - origin.x).points / width
                    start_y = (behavior.before.y - origin.y).points / height
                    end_x = (behavior.after.x - origin.x).points / width
                    end_y = (behavior.after.y - origin.y).points / height
                    motion_path = f"M {start_x:g} {start_y:g} L {end_x:g} {end_y:g} E"
                preset_id, preset_class = _preset(target_kind)
                effect_attributes: dict[str, object] = {
                    "id": node_id,
                    "fill": "hold",
                    "grpId": group_id,
                    "nodeType": (
                        "clickEffect"
                        if effect_number == 0 and on_click
                        else "afterEffect"
                        if effect_number == 0 and after_previous
                        else "withEffect"
                    ),
                }
                if preset_id is not None:
                    effect_attributes.update(
                        presetID=preset_id,
                        presetClass=preset_class,
                        presetSubtype=0,
                    )
                effect_number += 1
                effect_par = _element("p:par")
                effect_time = _element("p:cTn", **effect_attributes)
                node_id += 1
                effect_par.append(effect_time)
                effect_conditions = _element("p:stCondLst")
                effect_start = build_start + behavior.delay_ms
                effect_conditions.append(
                    _element("p:cond", delay=effect_start - group_start)
                )
                effect_time.append(effect_conditions)
                behavior_list = _element("p:childTnLst")
                effect_time.append(behavior_list)
                # A visibility set takes 1 ms. Other effects run for their
                # emitted duration, including the minimum nonzero duration.
                duration = (
                    1
                    if target_kind
                    in (PptxBehaviorKind.APPEAR, PptxBehaviorKind.DISAPPEAR)
                    else max(behavior.duration_ms, 1)
                )
                build_end = max(build_end, effect_start + duration)
                elements, node_id = _effect_elements(
                    target_kind,
                    shape_id,
                    node_id,
                    duration,
                    motion_path,
                )
                for element in elements:
                    behavior_list.append(element)
                effects_element.append(effect_par)
    for name, event in (("p:prevCondLst", "onPrev"), ("p:nextCondLst", "onNext")):
        navigation = _element(name)
        condition = _element("p:cond", evt=event, delay=0)
        target = _element("p:tgtEl")
        target.append(_element("p:sldTgt"))
        condition.append(target)
        navigation.append(condition)
        sequence_node.append(navigation)
    power_point_builds = _element("p:bldLst")
    # Paragraph builds target shapes with text. Other shapes animate through
    # their timing targets without an entry in the paragraph build list.
    for shape in _walk_shapes(slide.shapes):
        if shape.has_text_frame and shape.text:
            for group_id in range(effect_counts.get(shape.shape_id, 0)):
                power_point_builds.append(
                    _element("p:bldP", spid=shape.shape_id, grpId=group_id)
                )
    if len(power_point_builds):
        timing.append(power_point_builds)
    slide._element.append(timing)


def _add_group_visibility(
    builds: list[BuildProgram],
    states: list[dict[str, _ExportItem]],
    groups: dict[tuple[_GroupKey, ...], Any],
    shape_ids: dict[tuple[str, tuple[int, int]], tuple[int, ...]],
) -> None:
    # Explicitly hide inactive versions so their shadows cannot show through
    # before their children enter or after their children leave.
    styles: dict[str, set[ResolvedShadow | None]] = {}
    for address in groups:
        key = address[-1]
        styles.setdefault(key.identity, set()).add(key.shadow)
    changing = {identity for identity, values in styles.items() if len(values) > 1}
    if not changing:
        return

    active: list[dict[int, Drawable]] = []
    for state in states:
        active_groups: dict[int, Drawable] = {}
        for item in state.values():
            if isinstance(item.node, DrawableGroup):
                continue
            for depth, key in enumerate(item.parent, start=1):
                if key.identity not in changing:
                    continue
                shape_id = groups[item.parent[:depth]].shape_id
                active_groups[shape_id] = state[key.identity].node
        active.append(active_groups)
    for shape_id in active[0]:
        shape_ids[(f"pptx:group:{shape_id}", (0, 0))] = (shape_id,)
    for i, (before, after) in enumerate(zip(active, active[1:]), start=1):
        additional: list[EffectInstance] = []
        for shape_id in sorted(before.keys() ^ after.keys()):
            identity = f"pptx:group:{shape_id}"
            if shape_id in after:
                node = after[shape_id]
                shape_ids[
                    (identity, (i, len(builds[i - 1].effects) + len(additional)))
                ] = (shape_id,)
                additional.append(
                    EffectInstance(
                        identity,
                        EffectKind.INSERT,
                        None,
                        VisualState(node.bounds, node),
                    )
                )
            else:
                node = before[shape_id]
                additional.append(
                    EffectInstance(
                        identity,
                        EffectKind.REMOVE,
                        VisualState(node.bounds, node),
                        None,
                    )
                )
        builds[i - 1] = replace(
            builds[i - 1], effects=(*builds[i - 1].effects, *additional)
        )


def _render_slide(
    prs: Any, compiled_slide: CompiledSlide, location: SlideLocation
) -> None:
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    if compiled_slide.notes:
        notes = compiled_slide.notes.replace("\r\n", "\n").replace("\r", "\n")
        slide.notes_slide.notes_text_frame.text = notes
    spaces = {space.identity: space for space in compiled_slide.animation.motion_spaces}
    native_groups = spaces.keys() | {
        node.identity
        for state in compiled_slide.states
        for node in state.drawable.walk()
        if isinstance(node, DrawableGroup) and node.metadata.shadow is not None
    }
    slots = {
        effect.local_slot
        for build in compiled_slide.animation.builds
        for effect in build.effects
        if effect.local_slot is not None
    }
    states = [
        _export_items(state.drawable, native_groups, slots)
        for state in compiled_slide.states
    ]
    drawing_orders = _drawing_orders(states) if compiled_slide.is_animated else {}
    # Preserve the existing per-build placement for containers with layer swaps.
    legacy_order = {parent for parent, order in drawing_orders.items() if order is None}
    emitted: dict[_GroupAddress, dict[str, list[Any]]] = {}
    shape_ids: dict[tuple[str, tuple[int, int]], tuple[int, ...]] = {}
    shape_origins: dict[tuple[str, tuple[int, int]], Bounds] = {}
    groups: dict[_GroupAddress, Any] = {}
    shape_elements: dict[int, Any] = {}

    def position_in_build(
        shapes: Any,
        added: tuple[Any, ...],
        item: _ExportItem,
        state: dict[str, _ExportItem],
    ) -> None:
        siblings = (
            identity
            for identity, sibling in state.items()
            if sibling.parent == item.parent
        )
        for identity in siblings:
            if identity == item.node.identity:
                break
        following = set(siblings)
        if not following:
            return
        later_ids = {
            shape_id
            for (identity, _), ids in shape_ids.items()
            if identity in following
            for shape_id in ids
        }
        later_ids.update(
            group.shape_id
            for address, group in groups.items()
            if address[:-1] == item.parent and address[-1].identity in following
        )
        if not later_ids:
            return
        # Several versions of a later sibling can coexist. Use the first
        # matching element in this container's actual drawing order.
        later_elements = {shape_elements[shape_id] for shape_id in later_ids}
        for candidate in shapes._spTree.iter_shape_elms():
            if candidate in later_elements:
                for shape in added:
                    candidate.addprevious(shape._element)
                break

    def record_elements(
        parent: _GroupAddress, identity: str, shapes: tuple[Any, ...]
    ) -> None:
        siblings = emitted.setdefault(parent, {})
        siblings.setdefault(identity, []).extend(shape._element for shape in shapes)

    def shape_tree(parent: _GroupAddress, build_index: int) -> Any:
        if not parent:
            return slide.shapes
        if parent not in groups:
            state = states[build_index]
            item = state[parent[-1].identity]
            containers = shape_tree(item.parent, build_index)
            group = containers.add_group_shape()
            group.name = item.node.metadata.group_name or item.node.identity
            if item.node.metadata.shadow is not None:
                _apply_shadow(
                    group.element.grpSpPr,
                    item.node.metadata.shadow,
                    "a:scene3d",
                    "a:extLst",
                )
            groups[parent] = group
            if legacy_order:
                shape_elements[group.shape_id] = group._element
            if item.parent in legacy_order:
                position_in_build(containers, (group,), item, state)
            elif compiled_slide.is_animated:
                record_elements(item.parent, item.node.identity, (group,))
        return groups[parent].shapes

    def add_shape(
        node: Drawable,
        version: tuple[int, int],
        *,
        name: str | None = None,
        local_slot: str | None = None,
        geometry: Bounds | None = None,
    ) -> None:
        build_index, _ = version
        with location.context(build_index):
            reference = node.identity
            intermediate = local_slot is not None and (
                reference not in states[build_index]
                and reference not in states[max(0, build_index - 1)]
            )
            if intermediate:
                assert local_slot is not None
                reference = local_slot
            anchor_step = build_index
            if reference not in states[anchor_step] and build_index:
                anchor_step -= 1
            state = states[anchor_step]
            item = state[reference]
            parent = item.parent
            if intermediate and (
                item.node.metadata.grouped or reference in native_groups
            ):
                parent = item.group_address
            tree = shape_tree(parent, anchor_step)
            shapes = _add_shapes(tree, node, location.number, name=name)
            space = next(
                (
                    spaces[key.identity]
                    for key in reversed(parent)
                    if key.identity in spaces
                ),
                None,
            )
            bounds = node.bounds
            if space is not None:
                bounds = (
                    geometry
                    if geometry is not None
                    else space.local_bounds(bounds, anchor_step)
                )
                origin = space.origins[0]
                dx = _path_coordinate(origin.x + bounds.x - node.bounds.x)
                dy = _path_coordinate(origin.y + bounds.y - node.bounds.y)
                if dx or dy:
                    for shape in shapes:
                        shape.left += dx
                        shape.top += dy
                    tree._recalculate_extents()
            ids = tuple(shape.shape_id for shape in shapes)
            if legacy_order:
                for shape_id, shape in zip(ids, shapes):
                    shape_elements[shape_id] = shape._element
            shape_ids[(node.identity, version)] = ids
            shape_origins[(node.identity, version)] = bounds
            if parent in legacy_order:
                if build_index and parent == item.parent:
                    position_in_build(tree, shapes, item, state)
            elif compiled_slide.is_animated:
                identity = reference if parent == item.parent else node.identity
                record_elements(parent, identity, shapes)

    for item in states[0].values():
        if not isinstance(item.node, DrawableGroup):
            add_shape(item.node, (0, 0))
    if not compiled_slide.is_animated:
        return

    for identity, space in spaces.items():
        endpoints = [
            (i, state[identity]) for i, state in enumerate(states) if identity in state
        ]
        addresses = {item.group_address for _, item in endpoints}
        if len(addresses) != 1:
            raise ValueError(
                f"{identity}: moving views must retain the same PowerPoint group"
            )
        (address,) = addresses
        shape_tree(address, endpoints[0][0])
        shape_ids[(identity, (0, 0))] = (groups[address].shape_id,)
        origin = space.origins[0]
        bounds = Bounds(origin.x, origin.y, pt(0), pt(0))
        if space.parent is not None:
            bounds = spaces[space.parent].local_bounds(bounds, 0)
        shape_origins[(identity, (0, 0))] = bounds

    builds = []
    for index, build in enumerate(compiled_slide.animation.builds):
        before, after = states[index], states[index + 1]
        effects = list(build.effects)
        effect_indices = {effect.identity: i for i, effect in enumerate(effects)}
        for identity in sorted(before.keys() & after.keys()):
            old, new = before[identity], after[identity]
            if old.parent == new.parent or isinstance(new.node, DrawableGroup):
                continue
            if any(key.identity in spaces for key in (*old.parent, *new.parent)):
                with location.context(index + 1):
                    raise ValueError(
                        f"{identity}: cannot change PowerPoint groups within a motion space"
                    )
            # The old shape stays in its group. Materialize a version in the
            # new group even if the underlying drawable has not changed.
            left = VisualState(old.node.bounds, old.node)
            right = VisualState(new.node.bounds, new.node)
            original_index = effect_indices.get(identity)
            original = effects[original_index] if original_index is not None else None
            if original is not None and original.local_slot is not None:
                with location.context(index + 1):
                    raise ValueError(
                        f"Build slot {original.local_slot} changes PowerPoint groups during its animation"
                    )
            # Versions of a group with different shadow settings switch at the
            # build boundary. Descendants start at the new version's geometry.
            same_group_path = tuple(key.identity for key in old.parent) == tuple(
                key.identity for key in new.parent
            )
            replacement = (
                EffectInstance(identity, EffectKind.CHANGE, left, right)
                if original is None or same_group_path
                else replace(original, kind=EffectKind.CHANGE)
            )
            if original_index is None:
                effects.append(replacement)
            else:
                effects[original_index] = replacement
        builds.append(replace(build, effects=tuple(effects)))
    compiled_slide = replace(
        compiled_slide,
        animation=replace(compiled_slide.animation, builds=tuple(builds)),
    )
    lowered = plan_slide(compiled_slide, location=location)
    for build_index, (build, planned) in enumerate(
        zip(compiled_slide.animation.builds, lowered.builds), start=1
    ):
        for index, (effect, behavior) in enumerate(
            zip(build.effects, planned.behaviors)
        ):
            discrete_resize = (
                effect.kind is EffectKind.MOVE
                and behavior.kind is PptxBehaviorKind.DISCRETE
                and behavior.before is not None
                and behavior.after is not None
                and not _same_size(behavior.before, behavior.after)
            )
            if (
                effect.kind in (EffectKind.INSERT, EffectKind.CHANGE)
                or (
                    effect.kind is EffectKind.MOVE
                    and behavior.kind is PptxBehaviorKind.CROSSFADE
                )
                or discrete_resize
            ):
                assert effect.after is not None
                add_shape(
                    effect.after.drawable,
                    (build_index, index),
                    name=f"{effect.identity}#build-{build_index}",
                    local_slot=effect.local_slot,
                    geometry=effect.after.bounds if effect.space is not None else None,
                )

    for parent, elements in emitted.items():
        order = drawing_orders.get(parent)
        if order is not None:
            tree = groups[parent].shapes if parent else slide.shapes
            _order_shape_elements(tree._spTree, order, elements)

    _add_group_visibility(builds, states, groups, shape_ids)
    compiled_slide = replace(
        compiled_slide,
        animation=replace(compiled_slide.animation, builds=tuple(builds)),
    )
    _append_timing(slide, compiled_slide, shape_ids, shape_origins, location)

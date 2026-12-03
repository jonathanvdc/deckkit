from __future__ import annotations

from base64 import b64encode
from io import BytesIO
from math import cos, radians, sin
from xml.etree.ElementTree import Element, SubElement, tostring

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
from ..fonts import ResolvedFont
from ..paint import ResolvedLinearGradient
from ..units import Length
from ._font_embedding import open_embeddable_font


def _font_weight(face: ResolvedFont) -> str:
    weight = face.numeric_weight
    return {400: "normal", 700: "bold"}.get(weight, str(weight))


def _embed_fonts(root: Element, layout: Drawable) -> dict[tuple[str, int], str]:
    aliases: dict[tuple[str, int], str] = {}
    rules = []
    for node in layout.walk():
        if not isinstance(node, DrawableText):
            continue
        face = node.font
        key = (face.path, face.index)
        if key in aliases:
            continue
        alias = f"deckkit-font-{len(aliases) + 1}"
        aliases[key] = alias
        buffer = BytesIO()
        with open_embeddable_font(face.path, face.index) as font:
            font.flavor = "woff"
            font.save(buffer)
        data = b64encode(buffer.getvalue()).decode("ascii")
        style = "italic" if face.italic else "normal"
        rules.append(
            f"@font-face {{ font-family: {alias}; font-weight: {_font_weight(face)}; "
            f"font-style: {style}; src: url(data:font/woff;base64,{data}) format('woff'); }}"
        )
    if rules:
        SubElement(root, "style").text = "\n".join(rules)
    return aliases


def render(layout: Drawable, *, embed_fonts: bool = False) -> str:
    """Render a scene, optionally including the faces used to measure its text."""

    root = Element(
        "svg",
        xmlns="http://www.w3.org/2000/svg",
        width=f"{layout.bounds.width.points:g}pt",
        height=f"{layout.bounds.height.points:g}pt",
        viewBox=f"0 0 {layout.bounds.width.points:g} {layout.bounds.height.points:g}",
    )
    font_aliases = _embed_fonts(root, layout) if embed_fonts else {}
    SubElement(root, "rect", width="100%", height="100%", fill="white")

    marker_count = 0
    gradients: dict[tuple[Bounds, ResolvedLinearGradient], str] = {}
    definitions: Element | None = None

    def gradient_fill(bounds: Bounds, gradient: ResolvedLinearGradient) -> str:
        nonlocal definitions
        key = (bounds, gradient)
        if key not in gradients:
            identifier = f"deckkit-gradient-{len(gradients) + 1}"
            gradients[key] = f"url(#{identifier})"
            angle = radians(gradient.angle)
            dx, dy = cos(angle), sin(angle)
            width, height = bounds.width.points, bounds.height.points
            half = (abs(dx) * width + abs(dy) * height) / 2
            cx = bounds.x.points + width / 2
            cy = bounds.y.points + height / 2
            if definitions is None:
                definitions = SubElement(root, "defs")
            definition = SubElement(
                definitions,
                "linearGradient",
                id=identifier,
                gradientUnits="userSpaceOnUse",
                x1=f"{cx - half * dx:g}",
                y1=f"{cy - half * dy:g}",
                x2=f"{cx + half * dx:g}",
                y2=f"{cy + half * dy:g}",
            )
            for stop in gradient.stops:
                SubElement(
                    definition,
                    "stop",
                    offset=str(stop.offset),
                    attrib={
                        "stop-color": stop.color,
                        "stop-opacity": str(stop.opacity),
                    },
                )
        return gradients[key]

    def visit(node: Drawable, parent: Element, text_fill: str | None = None) -> None:
        nonlocal marker_count
        group = SubElement(parent, "g", id=node.identity)
        opacity = node.metadata.opacity
        if isinstance(
            node, (DrawableText, DrawableRectangle, DrawableEllipse, DrawableImage)
        ):
            b = node.content_bounds
            x, y, w, h = b.x.points, b.y.points, b.width.points, b.height.points
        if isinstance(node, DrawableRectangle):
            attributes = {
                "x": str(x),
                "y": str(y),
                "width": str(w),
                "height": str(h),
                "fill": (
                    gradient_fill(node.content_bounds, node.gradient)
                    if node.gradient is not None
                    else node.color
                ),
            }
            if node.stroke is not None:
                attributes.update(
                    _stroke_attributes(
                        node.stroke,
                        node.stroke_width,
                        node.dash,
                        node.line_cap,
                        node.line_join,
                    )
                )
                attributes["stroke-opacity"] = str(
                    node.stroke_opacity
                    if opacity == 1
                    else node.stroke_opacity * opacity
                )
            attributes["fill-opacity"] = str(
                node.fill_opacity if opacity == 1 else node.fill_opacity * opacity
            )
            if node.corner_radius.points > 0:
                attributes["rx"] = attributes["ry"] = str(node.corner_radius.points)
            SubElement(group, "rect", attributes)
        elif isinstance(node, DrawableEllipse):
            attributes = {
                "cx": str(x + w / 2),
                "cy": str(y + h / 2),
                "rx": str(w / 2),
                "ry": str(h / 2),
                "fill": node.fill or "none",
            }
            if node.stroke is not None:
                attributes.update(
                    _stroke_attributes(
                        node.stroke,
                        node.stroke_width,
                        node.dash,
                        node.line_cap,
                        node.line_join,
                    )
                )
                attributes["stroke-opacity"] = str(
                    node.stroke_opacity
                    if opacity == 1
                    else node.stroke_opacity * opacity
                )
            attributes["fill-opacity"] = str(
                node.fill_opacity if opacity == 1 else node.fill_opacity * opacity
            )
            SubElement(group, "ellipse", attributes)
        elif isinstance(node, DrawableLine):
            attributes = {
                "x1": str(node.start.x.points),
                "y1": str(node.start.y.points),
                "x2": str(node.end.x.points),
                "y2": str(node.end.y.points),
            }
            attributes.update(
                _stroke_attributes(
                    node.color,
                    node.width,
                    node.dash,
                    node.line_cap,
                    node.line_join,
                )
            )
            attributes["stroke-opacity"] = str(
                node.opacity if opacity == 1 else node.opacity * opacity
            )
            SubElement(group, "line", attributes)
        elif isinstance(node, DrawablePath):
            parts = []
            for command in node.commands:
                if isinstance(command, PathMove):
                    parts.append(
                        f"M {command.point.x.points:g} {command.point.y.points:g}"
                    )
                elif isinstance(command, PathLine):
                    parts.append(
                        f"L {command.point.x.points:g} {command.point.y.points:g}"
                    )
                elif isinstance(command, PathQuadratic):
                    parts.append(
                        f"Q {command.control.x.points:g} {command.control.y.points:g} "
                        f"{command.end.x.points:g} {command.end.y.points:g}"
                    )
                elif isinstance(command, PathCubic):
                    parts.append(
                        f"C {command.control1.x.points:g} {command.control1.y.points:g} "
                        f"{command.control2.x.points:g} {command.control2.y.points:g} "
                        f"{command.end.x.points:g} {command.end.y.points:g}"
                    )
                elif isinstance(command, PathClose):
                    parts.append("Z")
            attributes = {"d": " ".join(parts), "fill": node.fill or "none"}
            if node.stroke is not None:
                attributes.update(
                    _stroke_attributes(
                        node.stroke,
                        node.stroke_width,
                        node.dash,
                        node.line_cap,
                        node.line_join,
                    )
                )
                attributes["stroke-opacity"] = str(
                    node.stroke_opacity
                    if opacity == 1
                    else node.stroke_opacity * opacity
                )
            attributes["fill-opacity"] = str(
                node.fill_opacity if opacity == 1 else node.fill_opacity * opacity
            )
            SubElement(group, "path", attributes)
        elif isinstance(node, DrawableText):
            m = node.metrics
            face = node.font
            text_attributes = {
                "{http://www.w3.org/XML/1998/namespace}space": "preserve",
                "font-family": font_aliases.get(
                    (face.path, face.index), face.typographic_family or face.family
                ),
                "font-size": str(node.font_size.points),
                "font-weight": _font_weight(face),
                "font-style": "italic" if face.italic else "normal",
            }
            if opacity < 1:
                text_attributes["fill-opacity"] = str(opacity)
            if node.rotation:
                text_attributes["transform"] = (
                    f"rotate({node.rotation:g} {x + w / 2:g} {y + h / 2:g})"
                )
            if node.gradient is not None:
                text_fill = gradient_fill(node.content_bounds, node.gradient)
            for i, line in enumerate(m.lines):
                SubElement(
                    group,
                    "text",
                    x=str(x),
                    y=str(y + m.baseline.points + i * m.line_height.points),
                    fill=text_fill or node.color,
                    attrib=text_attributes,
                ).text = line
        elif isinstance(node, DrawableImage):
            SubElement(
                group,
                "image",
                x=str(x),
                y=str(y),
                width=str(w),
                height=str(h),
                href=f"data:{node.mime};base64,{b64encode(node.data).decode()}",
                attrib={"opacity": str(opacity)} if opacity < 1 else {},
                preserveAspectRatio="xMidYMid meet"
                if node.fit == "contain"
                else "xMidYMid slice",
            )
        elif isinstance(node, DrawableConnector):
            attributes = {
                "x1": str(node.start.x.points),
                "y1": str(node.start.y.points),
                "x2": str(node.end.x.points),
                "y2": str(node.end.y.points),
                "stroke-opacity": str(
                    node.opacity if opacity == 1 else node.opacity * opacity
                ),
            }
            attributes.update(
                _stroke_attributes(
                    node.color, node.width, node.dash, node.line_cap, node.line_join
                )
            )
            for cap, attribute, orient in (
                (node.start_cap, "marker-start", "auto-start-reverse"),
                (node.end_cap, "marker-end", "auto"),
            ):
                if cap == "arrow":
                    marker_count += 1
                    marker_id = f"deckkit-arrow-{marker_count}"
                    marker = SubElement(
                        group,
                        "marker",
                        id=marker_id,
                        markerWidth="6",
                        markerHeight="6",
                        refX="5",
                        refY="3",
                        orient=orient,
                        markerUnits="strokeWidth",
                    )
                    SubElement(
                        marker,
                        "path",
                        d="M 0 0 L 6 3 L 0 6 z",
                        fill=node.color,
                        attrib={
                            "fill-opacity": str(
                                node.opacity if opacity == 1 else node.opacity * opacity
                            )
                        },
                    )
                    attributes[attribute] = f"url(#{marker_id})"
            SubElement(group, "line", attributes)
        elif isinstance(node, DrawableRichText):
            if node.rotation:
                bounds = node.content_bounds
                cx = (bounds.x + bounds.width / 2).points
                cy = (bounds.y + bounds.height / 2).points
                group.set("transform", f"rotate({node.rotation:g} {cx:g} {cy:g})")
            if node.gradient is not None:
                text_fill = gradient_fill(node.content_bounds, node.gradient)
        elif not isinstance(node, DrawableGroup):
            raise TypeError(f"SVG cannot render {type(node).__name__}")
        for child in node.children:
            visit(child, group, text_fill)

    visit(layout, root)
    return tostring(root, encoding="unicode")


def _stroke_attributes(
    color: str,
    width: Length,
    dash: tuple[Length, ...],
    line_cap: str = "butt",
    line_join: str = "miter",
) -> dict[str, str]:
    result = {
        "stroke": color,
        "stroke-width": str(width.points),
        "stroke-linecap": line_cap,
        "stroke-linejoin": line_join,
    }
    if dash:
        result["stroke-dasharray"] = " ".join(str(value.points) for value in dash)
    return result

from __future__ import annotations

from base64 import b64encode
from collections.abc import Mapping
from dataclasses import dataclass
from hashlib import blake2s
from io import BytesIO
from math import cos, radians, sin
from os import PathLike
from pathlib import Path
from typing import TYPE_CHECKING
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
from ..effects import ResolvedShadow
from ..fonts import ResolvedFont
from ..paint import ResolvedLinearGradient
from ..units import Length, pt
from ._font_embedding import open_embeddable_font
from ._slide_states import state_filename, state_paths

if TYPE_CHECKING:
    from ..animation import StepEnum
    from ..animation._playback import Frame, Placement
    from ..compiler import CompiledDeck
    from ..inspection.overlay import OverlayGroup
    from ..structure import DeckOutline


def _font_weight(face: ResolvedFont) -> str:
    weight = face.numeric_weight
    return {400: "normal", 700: "bold"}.get(weight, str(weight))


def _font_family(face: ResolvedFont, alias: str | None = None) -> str:
    # SVG presentation attributes use CSS syntax. A literal family such as
    # Source Sans 3 cannot be parsed as a sequence of CSS identifiers.
    family = face.typographic_family or face.family
    escaped = family.replace("\\", "\\\\").replace("'", "\\'")
    # An SVG consumer may ignore @font-face, even for a file it can
    # otherwise render. Preserve the measured family after the alias.
    families = [alias] if alias is not None else []
    families.append(f"'{escaped}'")
    if face.fixed_pitch:
        families.append("monospace")
    return ", ".join(families)


@dataclass(frozen=True)
class _WebFont:
    alias: str
    data: str

    @classmethod
    def load(cls, face: ResolvedFont) -> _WebFont:
        buffer = BytesIO()
        with open_embeddable_font(face.path, face.index) as font:
            font.flavor = "woff"
            font.save(buffer)
        raw = buffer.getvalue()
        # Inline SVGs can share one CSS font namespace. Name a face by
        # its contents, independent of the order in which text is drawn.
        alias = "deckkit-font-" + blake2s(raw, digest_size=12).hexdigest()
        return cls(alias, b64encode(raw).decode("ascii"))


_FontCache = dict[tuple[str, int], _WebFont]


def _embed_fonts(
    root: Element, layout: Drawable, payloads: _FontCache
) -> dict[tuple[str, int], str]:
    aliases: dict[tuple[str, int], str] = {}
    rules = []
    for node in layout.walk():
        if not isinstance(node, DrawableText):
            continue
        face = node.font
        key = (face.path, face.index)
        if key in aliases:
            continue
        if key not in payloads:
            payloads[key] = _WebFont.load(face)
        webfont = payloads[key]
        aliases[key] = webfont.alias
        style = "italic" if face.italic else "normal"
        rules.append(
            f"@font-face {{ font-family: {webfont.alias}; font-weight: {_font_weight(face)}; "
            f"font-style: {style}; src: url(data:font/woff;base64,{webfont.data}) format('woff'); }}"
        )
    if rules:
        SubElement(root, "style").text = "\n".join(rules)
    return aliases


def render(
    layout: Drawable,
    *,
    embed_fonts: bool = False,
    overlay: tuple[OverlayGroup, ...] | None = None,
) -> str:
    """Render a scene, optionally including the faces used to measure its text."""
    return _render_scene(layout, {} if embed_fonts else None, overlay=overlay)


def _render_scene(
    layout: Drawable,
    font_payloads: _FontCache | None,
    *,
    overlay: tuple[OverlayGroup, ...] | None = None,
    outline: DeckOutline | None = None,
) -> str:
    viewport = Bounds(pt(0), pt(0), layout.bounds.width, layout.bounds.height)
    return _render(
        layout,
        viewport,
        font_payloads=font_payloads,
        background=True,
        overlay=overlay,
        outline=outline,
    )


def _render_frame(frame: Frame) -> str:
    artwork = frame.drawable
    viewport = Bounds(pt(0), pt(0), artwork.bounds.width, artwork.bounds.height)
    return _render(artwork, viewport, background=True, placements=frame.placements)


def write_svg(
    deck: CompiledDeck,
    path: str | PathLike[str],
    *,
    slide: int | str = 1,
    step: int | StepEnum = 0,
    embed_fonts: bool = False,
) -> Path:
    """Write one state from an already compiled deck."""
    compiled = deck.slide(slide)
    state = compiled.state(step)
    with compiled.location.context(state.step):
        return _write_scene(state.drawable, Path(path), {} if embed_fonts else None)


def write_svgs(
    deck: CompiledDeck,
    directory: str | PathLike[str],
    *,
    all_states: bool = False,
    embed_fonts: bool = False,
) -> tuple[Path, ...]:
    """Write numbered SVGs in slide and step order from a compiled deck."""
    paths = []
    font_payloads: _FontCache | None = {} if embed_fonts else None
    for location, step, state, path in state_paths(
        deck, Path(directory), "svg", all_states
    ):
        with location.context(step):
            paths.append(
                _write_scene(state.drawable, path, font_payloads, outline=deck.outline)
            )
    return tuple(paths)


def _write_scene(
    layout: Drawable,
    path: Path,
    font_payloads: _FontCache | None,
    *,
    outline: DeckOutline | None = None,
) -> Path:
    path.write_text(
        _render_scene(layout, font_payloads, outline=outline), encoding="utf-8"
    )
    return path


def _render(
    layout: Drawable,
    viewport: Bounds,
    *,
    font_payloads: _FontCache | None = None,
    background: bool = False,
    shadow_only: bool = False,
    placements: Mapping[str, Placement] | None = None,
    outline: DeckOutline | None = None,
    overlay: tuple[OverlayGroup, ...] | None = None,
) -> str:
    root = Element(
        "svg",
        xmlns="http://www.w3.org/2000/svg",
        width=f"{viewport.width.points:g}pt",
        height=f"{viewport.height.points:g}pt",
        viewBox=(
            f"{viewport.x.points:g} {viewport.y.points:g} "
            f"{viewport.width.points:g} {viewport.height.points:g}"
        ),
    )
    font_aliases = (
        _embed_fonts(root, layout, font_payloads) if font_payloads is not None else {}
    )
    if background:
        SubElement(root, "rect", width="100%", height="100%", fill="white")

    marker_count = 0
    gradients: dict[tuple[Bounds, ResolvedLinearGradient], str] = {}
    shadows: dict[tuple[ResolvedShadow, bool], str] = {}
    clips: dict[Bounds, str] = {}
    definitions: Element | None = None

    def defs() -> Element:
        nonlocal definitions
        if definitions is None:
            definitions = SubElement(root, "defs")
        return definitions

    def gradient_fill(bounds: Bounds, gradient: ResolvedLinearGradient) -> str:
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
            definition = SubElement(
                defs(),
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

    def shadow_filter(shadow: ResolvedShadow, only: bool) -> str:
        key = (shadow, only)
        if key not in shadows:
            identifier = f"deckkit-shadow-{len(shadows) + 1}"
            shadows[key] = f"url(#{identifier})"
            # Include source pixels just outside the viewport that can cast into it.
            inset_x = shadow.radius.points * 4 + abs(shadow.x.points)
            inset_y = shadow.radius.points * 4 + abs(shadow.y.points)
            effect = SubElement(
                defs(),
                "filter",
                id=identifier,
                filterUnits="userSpaceOnUse",
                x=str(viewport.x.points - inset_x),
                y=str(viewport.y.points - inset_y),
                width=str(viewport.width.points + 2 * inset_x),
                height=str(viewport.height.points + 2 * inset_y),
                attrib={"color-interpolation-filters": "sRGB"},
            )
            SubElement(
                effect,
                "feGaussianBlur",
                stdDeviation=str(shadow.radius.points),
                attrib={"in": "SourceAlpha"},
            )
            SubElement(
                effect,
                "feOffset",
                dx=str(shadow.x.points),
                dy=str(shadow.y.points),
                result="offset",
            )
            SubElement(
                effect,
                "feFlood",
                attrib={
                    "flood-color": shadow.color,
                    "flood-opacity": str(shadow.opacity),
                },
            )
            SubElement(
                effect, "feComposite", in2="offset", operator="in", result="shadow"
            )
            if not only:
                merge = SubElement(effect, "feMerge")
                SubElement(merge, "feMergeNode", attrib={"in": "shadow"})
                SubElement(merge, "feMergeNode", attrib={"in": "SourceGraphic"})
        return shadows[key]

    def clip_path(bounds: Bounds) -> str:
        if bounds not in clips:
            identifier = f"deckkit-shadow-clip-{len(clips) + 1}"
            clips[bounds] = f"url(#{identifier})"
            clip = SubElement(defs(), "clipPath", id=identifier)
            SubElement(
                clip,
                "rect",
                x=str(bounds.x.points),
                y=str(bounds.y.points),
                width=str(bounds.width.points),
                height=str(bounds.height.points),
            )
        return clips[bounds]

    def draw_connector(node: DrawableConnector, group: Element) -> None:
        nonlocal marker_count
        opacity = node.metadata.opacity
        attributes = {
            "stroke-opacity": str(
                node.opacity if opacity == 1 else node.opacity * opacity
            ),
        }
        attributes.update(
            _stroke_attributes(
                node.color, node.width, node.dash, node.line_cap, node.line_join
            )
        )
        for kind, attribute, orient in (
            (node.start_marker, "marker-start", "auto-start-reverse"),
            (node.end_marker, "marker-end", "auto"),
        ):
            if kind == "arrow":
                marker_count += 1
                marker_id = f"deckkit-arrow-{marker_count}"
                marker = SubElement(
                    group,
                    "marker",
                    id=marker_id,
                    markerWidth="6",
                    markerHeight="6",
                    refX="6",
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
        if len(node.points) == 2:
            SubElement(
                group,
                "line",
                attributes,
                x1=str(node.start.x.points),
                y1=str(node.start.y.points),
                x2=str(node.end.x.points),
                y2=str(node.end.y.points),
            )
        else:
            points = " ".join(f"{p.x.points},{p.y.points}" for p in node.points)
            SubElement(group, "polyline", attributes, points=points, fill="none")

    def visit(node: Drawable, parent: Element, text_fill: str | None = None) -> None:
        placement = placements.get(node.identity) if placements else None
        if placement is not None:
            wrapper = SubElement(parent, "g")
            if placement.x or placement.y:
                wrapper.set("transform", f"translate({placement.x:g} {placement.y:g})")
            if placement.opacity != 1:
                wrapper.set("opacity", str(placement.opacity))
            parent = wrapper
        link = node.metadata.link
        if (
            outline
            and link
            and not node.children
            and not isinstance(node, DrawableGroup)
        ):
            target = link.resolve(outline)
            if target is not None:
                parent = SubElement(
                    parent, "a", href=state_filename(target.number, 0, "svg")
                )
                if link.tooltip:
                    SubElement(parent, "title").text = link.tooltip
        group = SubElement(parent, "g", id=node.identity)
        if node.metadata.opacity == 0:
            group.set("pointer-events", "none")
        if node.metadata.name:
            group.set("data-deckkit-name", node.metadata.name)
        if node.metadata.grouped:
            group.set("data-deckkit-group", "true")
            if node.metadata.group_rotation:
                cx = (node.bounds.x + node.bounds.width / 2).points
                cy = (node.bounds.y + node.bounds.height / 2).points
                group.set(
                    "transform",
                    f"rotate({node.metadata.group_rotation:g} {cx:g} {cy:g})",
                )
        if node.metadata.shadow is not None:
            if node.metadata.shadow_clip is not None:
                group.set("clip-path", clip_path(node.metadata.shadow_clip))
                group = SubElement(group, "g")
            group.set(
                "filter",
                shadow_filter(node.metadata.shadow, shadow_only and node is layout),
            )
            group = SubElement(group, "g")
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
                "font-family": _font_family(
                    face, font_aliases.get((face.path, face.index))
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
            for fragment in node.fragments():
                draw_connector(fragment, group)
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
    if overlay is not None:
        from ._svg_overlay import render_overlay

        root.append(render_overlay(overlay))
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

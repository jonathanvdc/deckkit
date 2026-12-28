"""Paint the very glyphs selected by the mathematical layout engine."""

from __future__ import annotations

from functools import lru_cache
from xml.etree.ElementTree import Element, SubElement

from fontTools.pens.svgPathPen import SVGPathPen

from ..drawables.math import DrawableMath
from ..fonts import ResolvedFont
from ..math.geometry import Rule, draw_glyph


@lru_cache(maxsize=2048)
def _outline(face: ResolvedFont, index: int) -> str:
    pen = SVGPathPen(None)
    draw_glyph(face, index, pen)
    return str(pen.getCommands())


def draw_math(parent: Element, node: DrawableMath) -> None:
    b = node.bounds
    group = SubElement(
        parent,
        "g",
        transform=f"translate({b.x.points:g} {b.y.points:g})",
        fill=node.color,
        opacity=str(float(node.metadata.opacity)),
        role="math",
    )
    group.set("aria-label", node.accessible_text)
    SubElement(group, "title").text = node.accessible_text
    for color, mark in node.ink():
        if isinstance(mark, Rule):
            element = SubElement(
                group,
                "rect",
                x=str(mark.x),
                y=str(mark.y),
                width=str(mark.width),
                height=str(mark.height),
            )
        else:
            outline = _outline(node.geometry.font, mark.index)
            if not outline:
                continue
            element = SubElement(
                group,
                "path",
                d=outline,
                transform=f"translate({mark.x:g} {mark.y:g}) scale({mark.scale:g} {-mark.scale:g})",
            )
        if color != node.color:
            element.set("fill", color)

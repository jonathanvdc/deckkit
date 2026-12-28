"""Paint the very glyphs selected by the mathematical layout engine."""

from __future__ import annotations

from functools import lru_cache
from xml.etree.ElementTree import Element, SubElement

from fontTools.pens.svgPathPen import SVGPathPen

from ..drawables.math import DrawableMath
from ..fonts import ResolvedFont
from ..math._font import math_font


@lru_cache(maxsize=2048)
def _outline(face: ResolvedFont, index: int) -> str:
    pen = SVGPathPen(None)
    math_font(face).draw_glyph_with_pen(index, pen)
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
    group.set("aria-label", node.text)
    SubElement(group, "title").text = node.text
    for _, position in node.geometry.root.walk():
        for rule in position.box.rules:
            SubElement(
                group,
                "rect",
                x=str(position.x + rule.x),
                y=str(position.y + rule.y),
                width=str(rule.width),
                height=str(rule.height),
            )
        for glyph in position.box.glyphs:
            outline = _outline(node.geometry.font, glyph.index)
            if outline:
                x = position.x + glyph.x
                y = position.y + glyph.y
                SubElement(
                    group,
                    "path",
                    d=outline,
                    transform=f"translate({x:g} {y:g}) scale({glyph.scale:g} {-glyph.scale:g})",
                )

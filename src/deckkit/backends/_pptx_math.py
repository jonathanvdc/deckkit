"""Carry one editable equation and a readable fallback under one shape ID."""

from __future__ import annotations

from copy import deepcopy
from typing import Any

from ..drawables.math import DrawableMath
from ._omml import A14, equation
from ._pptx_drawing import emu, xml_element
from ._pptx_path import outline_path

_MC = "http://schemas.openxmlformats.org/markup-compatibility/2006"


def add_math(shapes: Any, node: DrawableMath) -> Any:
    from pptx.enum.text import MSO_ANCHOR, MSO_AUTO_SIZE, PP_ALIGN
    from pptx.oxml.ns import qn

    bounds = node.bounds
    shape = shapes.add_textbox(
        emu(bounds.x), emu(bounds.y), emu(bounds.width), emu(bounds.height)
    )
    shape.element.find(".//" + qn("p:cNvPr")).set("descr", node.text)
    frame = shape.text_frame
    frame.margin_left = frame.margin_right = frame.margin_top = frame.margin_bottom = 0
    frame.word_wrap = False
    frame.auto_size = MSO_AUTO_SIZE.NONE
    frame.vertical_anchor = MSO_ANCHOR.MIDDLE
    paragraph = frame.paragraphs[0]
    paragraph.alignment = PP_ALIGN.CENTER
    paragraph.space_before = paragraph.space_after = 0
    paragraph.line_spacing = 1.0
    paragraph._p.append(equation(node))
    return shape


def _fallback(shape: Any, node: DrawableMath) -> Any:
    from pptx.oxml.ns import qn

    copy = deepcopy(shape)
    copy.remove(copy.find(qn("p:txBody")))
    copy.find(".//" + qn("p:cNvSpPr")).set("txBox", "0")
    props = copy.find(qn("p:spPr"))
    props.replace(
        props.find(qn("a:prstGeom")),
        outline_path(node, (mark for _, mark in node.ink())),
    )
    fill = xml_element("a:solidFill")
    color = xml_element("a:srgbClr", val=node.color[1:])
    if node.metadata.opacity != 1:
        color.append(xml_element("a:alpha", val=round(100000 * node.metadata.opacity)))
    fill.append(color)
    props.replace(props.find(qn("a:noFill")), fill)
    return copy


def wrap_equations(equations: list[tuple[Any, DrawableMath]]) -> None:
    """Finalize the native and outline alternatives after timing and hyperlinks."""
    from lxml import etree

    for shape, node in equations:
        fallback = _fallback(shape, node)
        alternate = etree.Element(f"{{{_MC}}}AlternateContent", nsmap={"mc": _MC})
        shape.getparent().replace(shape, alternate)
        choice = etree.SubElement(
            alternate, f"{{{_MC}}}Choice", nsmap={"a14": A14}, Requires="a14"
        )
        choice.append(shape)
        etree.SubElement(alternate, f"{{{_MC}}}Fallback").append(fallback)

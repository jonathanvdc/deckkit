"""Carry one editable equation and a readable fallback under one shape ID."""

from __future__ import annotations

from copy import deepcopy
from typing import Any

from .._font_metrics import _shape
from ..drawables.math import DrawableMath
from ..math._font import math_font
from ..units import pt
from ._omml import A14, equation
from ._pptx_drawing import apply_font, emu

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
    # Keep the linear run available to ordinary shape naming and hyperlink
    # binding. Separate the alternatives after all slide edits are complete.
    fallback = paragraph.add_run()
    fallback.text = node.text
    geometry = node.geometry
    face = math_font(geometry.font)
    width = (
        sum(p.x_advance for p in _shape(node.text, face).glyph_positions)
        / face.face.upem
    )
    size = min(geometry.size.points, bounds.width.points / max(width, 0.001))
    apply_font(
        fallback.font,
        geometry.font,
        pt(max(1.0, size)),
        node.color,
        node.metadata.opacity,
        None,
    )
    paragraph._p.append(equation(node))
    return shape


def wrap_equations(slide: Any) -> None:
    """Finalize compatibility markup once timing, links and groups have IDs."""
    from lxml import etree
    from pptx.oxml.ns import qn

    for shape in list(slide.element.iter(qn("p:sp"))):
        para = shape.find("./" + qn("p:txBody") + "/" + qn("a:p"))
        if para is None:
            continue
        extension = para.find(f"{{{A14}}}m")
        if extension is None:
            continue
        # Move the live shape rather than building a second slide tree.
        # Both choices must retain the same transform and animation address.
        para.remove(extension)
        fallback = deepcopy(shape)
        para.remove(para.find(qn("a:r")))
        para.append(extension)
        alternate = etree.Element(f"{{{_MC}}}AlternateContent", nsmap={"mc": _MC})
        shape.getparent().replace(shape, alternate)
        choice = etree.SubElement(
            alternate, f"{{{_MC}}}Choice", nsmap={"a14": A14}, Requires="a14"
        )
        choice.append(shape)
        etree.SubElement(alternate, f"{{{_MC}}}Fallback").append(fallback)

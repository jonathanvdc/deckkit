"""Carry one editable equation and a readable fallback under one shape ID."""

from __future__ import annotations

from collections.abc import Iterable, Iterator
from copy import deepcopy
from itertools import count, groupby
from typing import Any

from ..drawables.math import DrawableMath
from ..math._boxes import Rule
from ..math._font import Glyph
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


def _layer(
    shape: Any, node: DrawableMath, paint: str, marks: Iterable[Glyph | Rule]
) -> Any:
    from pptx.oxml.ns import qn

    copy = deepcopy(shape)
    copy.remove(copy.find(qn("p:txBody")))
    copy.find(".//" + qn("p:cNvSpPr")).set("txBox", "0")
    props = copy.find(qn("p:spPr"))
    props.replace(
        props.find(qn("a:prstGeom")),
        outline_path(node, marks),
    )
    fill = xml_element("a:solidFill")
    color = xml_element("a:srgbClr", val=paint[1:])
    if node.metadata.opacity != 1:
        color.append(xml_element("a:alpha", val=round(100000 * node.metadata.opacity)))
    fill.append(color)
    props.replace(props.find(qn("a:noFill")), fill)
    return copy


def _fallback(shape: Any, node: DrawableMath, ids: Iterator[int]) -> Any:
    """Keep one public timing target even when outlines need multiple fills."""
    from pptx.oxml.ns import qn

    layers = [
        _layer(shape, node, color, (mark for _, mark in group))
        for color, group in groupby(node.ink(), key=lambda item: item[0])
    ]
    if not layers:
        return _layer(shape, node, node.color, ())
    if len(layers) == 1:
        return layers[0]

    group = xml_element("p:grpSp")
    nv = xml_element("p:nvGrpSpPr")
    nv.append(deepcopy(shape.find(".//" + qn("p:cNvPr"))))
    nv.append(xml_element("p:cNvGrpSpPr"))
    nv.append(xml_element("p:nvPr"))
    group.append(nv)
    props = xml_element("p:grpSpPr")
    transform = deepcopy(shape.find(".//" + qn("a:xfrm")))
    for tag, child in (("a:off", "a:chOff"), ("a:ext", "a:chExt")):
        transform.append(xml_element(child, **transform.find(qn(tag)).attrib))
    props.append(transform)
    group.append(props)
    for i, layer in enumerate(layers):
        properties = layer.find(".//" + qn("p:cNvPr"))
        properties.clear()
        properties.set("name", f"Equation layer {i + 1}")
        properties.set("id", str(next(ids)))
        group.append(layer)
    return group


def _check_depth(shape: Any) -> None:
    """Reject XML that cannot be reopened with the standard lxml reader."""
    from lxml import etree

    # The markup compatibility wrapper adds two ancestors. Office Math
    # nests operands of consecutive large operators even for a flat row.
    depth = 2 + sum(1 for _ in shape.iterancestors())
    for event, _ in etree.iterwalk(shape, events=("start", "end")):
        depth += 1 if event == "start" else -1
        if depth > 256:
            raise ValueError("Equation nested too deeply for PowerPoint XML")


def wrap_equations(equations: list[tuple[Any, DrawableMath]]) -> None:
    """Finalize the native and outline alternatives after timing and hyperlinks."""
    from lxml import etree

    if not equations:
        return
    from pptx.oxml.ns import qn

    root = equations[0][0].getroottree().getroot()
    ids = count(1 + max(int(n.get("id")) for n in root.iter(qn("p:cNvPr"))))
    for shape, node in equations:
        _check_depth(shape)
        fallback = _fallback(shape, node, ids)
        alternate = etree.Element(f"{{{_MC}}}AlternateContent", nsmap={"mc": _MC})
        shape.getparent().replace(shape, alternate)
        choice = etree.SubElement(
            alternate, f"{{{_MC}}}Choice", nsmap={"a14": A14}, Requires="a14"
        )
        choice.append(shape)
        etree.SubElement(alternate, f"{{{_MC}}}Fallback").append(fallback)

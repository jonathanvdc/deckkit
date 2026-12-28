"""DrawingML primitives and styles shared by shapes, groups and table cells."""

from __future__ import annotations

from collections.abc import Callable, Iterable, Iterator
from math import atan2, degrees, hypot
from typing import Any, Optional

from ..effects import ResolvedShadow
from ..fonts import ResolvedFont
from ..paint import ResolvedLinearGradient
from ..structure import SlideLink
from ..units import Length

RunLink = Callable[[Any, Optional[SlideLink]], None]


def walk_shapes(shapes: Iterable[Any]) -> Iterator[Any]:
    for shape in shapes:
        yield shape
        if hasattr(shape, "shapes"):
            yield from walk_shapes(shape.shapes)


def xml_element(name: str, **attributes: object) -> Any:
    from pptx.oxml.xmlchemy import OxmlElement

    result = OxmlElement(name)
    for key, value in attributes.items():
        result.set(key.rstrip("_"), str(value))
    return result


def emu(value: Length) -> int:
    return round(value.points * 12700)


def rgb_color(value: str) -> Any:
    from pptx.dml.color import RGBColor

    return RGBColor.from_string(value[1:])  # type: ignore[no-untyped-call]


def apply_indent(paragraph: Any, indent: Length) -> None:
    """Keep continuation indentation editable, independent of font metrics."""
    if indent.points:
        paragraph._p.get_or_add_pPr().set("marL", str(emu(indent)))


def apply_font(
    target: Any,
    face: ResolvedFont,
    size: Length,
    color: str,
    opacity: float,
    gradient: ResolvedLinearGradient | None,
    *,
    explicit_typeface: bool = False,
    baseline_shift: float = 0.0,
    shadow: ResolvedShadow | None = None,
) -> None:
    from pptx.util import Pt

    typeface = face.powerpoint_typeface
    target.name = typeface.name
    if explicit_typeface:
        # DrawingML chooses a font slot according to the script in the run.
        latin = target._element.latin
        for tag in ("a:sym", "a:cs", "a:ea"):
            latin.addnext(xml_element(tag, typeface=typeface.name))
    target.size = Pt(size.points)
    if baseline_shift:
        target._element.set("baseline", str(round(100_000 * baseline_shift)))
    target.bold = typeface.bold
    target.italic = typeface.italic
    apply_fill(target.fill, color, opacity, gradient)
    if shadow is not None:
        apply_shadow(target._element, shadow, "a:latin")


def apply_shadow(properties: Any, shadow: ResolvedShadow, *successors: str) -> None:
    from pptx.oxml.ns import qn

    effects = properties.find(qn("a:effectLst"))
    if effects is None:
        effects = xml_element("a:effectLst")
        properties.insert_element_before(effects, *successors)
    angle = degrees(atan2(shadow.y.points, shadow.x.points)) % 360
    native = xml_element(
        "a:outerShdw",
        blurRad=emu(shadow.radius),
        dist=round(hypot(shadow.x.points, shadow.y.points) * 12700),
        dir=round(angle * 60000) % 21600000,
        algn="ctr",
        rotWithShape=0,
    )
    color = xml_element("a:srgbClr", val=shadow.color[1:])
    color.append(xml_element("a:alpha", val=round(shadow.opacity * 100000)))
    native.append(color)
    effects.append(native)


def apply_fill(
    fill: Any,
    color: str,
    opacity: float,
    gradient: ResolvedLinearGradient | None = None,
) -> None:
    if gradient is None:
        fill.solid()
        fill.fore_color.rgb = rgb_color(color)
        _apply_alpha(fill._xPr, opacity)
        return
    fill.gradient()
    element = fill._xPr.get_or_change_to_gradFill()
    element.set("rotWithShape", "1")
    stops = xml_element("a:gsLst")
    for stop in gradient.stops:
        item = xml_element("a:gs", pos=round(stop.offset * 100000))
        item.append(xml_element("a:srgbClr", val=stop.color[1:]))
        _apply_alpha(item, stop.opacity * opacity)
        stops.append(item)
    element[:] = [
        stops,
        xml_element("a:lin", ang=round(gradient.angle * 60000) % 21600000, scaled="0"),
    ]


def apply_stroke(
    line: Any,
    color: str,
    width: Length,
    dash: tuple[Length, ...] = (),
    opacity: float = 1.0,
    line_cap: str = "butt",
    line_join: str = "miter",
) -> None:
    from pptx.oxml.ns import qn
    from pptx.oxml.xmlchemy import OxmlElement
    from pptx.util import Pt

    line.color.rgb = rgb_color(color)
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

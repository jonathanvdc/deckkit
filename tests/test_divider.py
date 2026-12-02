from xml.etree import ElementTree as ET

from pptx import Presentation
from pptx.enum.shapes import MSO_SHAPE_TYPE

from deckkit import CompiledDeck
from deckkit.backends import pptx, svg
from deckkit.canvas import Stroke
from deckkit.drawables import Bounds, DrawableLine
from deckkit.geometry import Point
from deckkit.units import pt
from deckkit.views import Divider, HStack, Rectangle, VStack


def test_dividers_match_resolved_stack_size_through_modifiers(compiler):
    row = HStack(
        Rectangle().frame(width=pt(20), height=pt(18)),
        Divider(Stroke(width=pt(2))).padding(pt(3)),
        Rectangle().frame(width=pt(30), height=pt(12)),
        spacing=pt(4),
    )
    column = VStack(
        row,
        Divider(),
        Rectangle().frame(width=pt(75), height=pt(10)),
        spacing=pt(5),
    )
    compiled = compiler.compile_view(column)
    stack = compiled.drawable.children[0]
    vertical, horizontal = (
        node for node in stack.walk() if isinstance(node, DrawableLine)
    )

    assert stack.bounds == Bounds(pt(0), pt(0), pt(75), pt(39))
    assert vertical.bounds == Bounds(pt(27), pt(3), pt(2), pt(12))
    assert vertical.start == Point(pt(28), pt(3))
    assert vertical.end == Point(pt(28), pt(15))
    assert horizontal.bounds == Bounds(pt(0), pt(23), pt(75), pt(1))
    assert horizontal.start == Point(pt(0), pt(23.5))
    assert horizontal.end == Point(pt(75), pt(23.5))


def test_explicit_divider_orientation_and_native_dash_export(compiler, tmp_path):
    view = VStack(
        Divider(
            Stroke(width=pt(2), dash=(pt(3), pt(2))),
            orientation="vertical",
        ).frame(height=pt(24)),
        Divider().frame(width=pt(16)),
        spacing=pt(0),
    )
    compiled = compiler.compile_view(view)
    xml = ET.fromstring(svg.render(compiled.drawable))
    vertical, horizontal = xml.findall(".//{*}line")
    assert (vertical.get("x1"), vertical.get("x2"), vertical.get("y2")) == (
        "1.0",
        "1.0",
        "24.0",
    )
    assert horizontal.get("x2") == "16.0"
    assert vertical.get("stroke-dasharray") == "3.0 2.0"

    output = tmp_path / "dividers.pptx"
    pptx.render(CompiledDeck.from_views(compiled), output)
    rule, _ = Presentation(output).slides[0].shapes
    assert rule.shape_type == MSO_SHAPE_TYPE.LINE
    assert rule.line.width.pt == 2
    assert rule.element.xpath(".//a:custDash/a:ds/@d") == ["150000"]

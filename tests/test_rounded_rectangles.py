from xml.etree import ElementTree as ET

import pytest

from deckkit import CompiledDeck
from deckkit.backends import pptx, svg
from deckkit.canvas import Stroke
from deckkit.drawables import DrawableRectangle
from deckkit.themes import AccentColor, Color
from deckkit.units import pt
from deckkit.views import Rectangle


def _rectangle(compiled):
    return next(
        node for node in compiled.drawable.walk() if isinstance(node, DrawableRectangle)
    )


def test_corner_radius_is_a_non_negative_length():
    with pytest.raises(TypeError, match="Expected Length"):
        Rectangle(corner_radius=12)
    with pytest.raises(ValueError, match="non-negative"):
        Rectangle(corner_radius=pt(-1))


def test_corner_radius_is_clamped_after_layout(compiler):
    normal = compiler.compile_view(
        Rectangle(pt(12)).frame(width=pt(100), height=pt(50))
    )
    capsule = compiler.compile_view(
        Rectangle(pt(999)).frame(width=pt(100), height=pt(30))
    )

    assert _rectangle(normal).corner_radius == pt(12)
    assert _rectangle(capsule).corner_radius == pt(15)


def test_svg_uses_the_effective_physical_radius(compiler):
    rounded = compiler.compile_view(
        Rectangle(pt(12)).frame(width=pt(100), height=pt(50))
    )
    square = compiler.compile_view(Rectangle().frame(width=pt(100), height=pt(50)))

    rounded_rect = ET.fromstring(svg.render(rounded.drawable)).find(
        ".//{http://www.w3.org/2000/svg}g//{http://www.w3.org/2000/svg}rect"
    )
    square_rect = ET.fromstring(svg.render(square.drawable)).find(
        ".//{http://www.w3.org/2000/svg}g//{http://www.w3.org/2000/svg}rect"
    )
    assert rounded_rect is not None
    assert rounded_rect.attrib["rx"] == rounded_rect.attrib["ry"] == "12.0"
    assert square_rect is not None
    assert "rx" not in square_rect.attrib


def test_pptx_converts_physical_radius_to_shape_adjustment(compiler, tmp_path):
    from pptx import Presentation
    from pptx.enum.shapes import MSO_AUTO_SHAPE_TYPE

    compiled = compiler.compile_view(
        Rectangle(pt(12)).frame(width=pt(100), height=pt(50))
    )
    target = tmp_path / "rounded.pptx"
    pptx.render(CompiledDeck.from_views(compiled), target)

    shape = Presentation(target).slides[0].shapes[0]
    assert shape.auto_shape_type == MSO_AUTO_SHAPE_TYPE.ROUNDED_RECTANGLE
    assert shape.adjustments[0] == pytest.approx(12 / 50, abs=1e-5)


def test_rectangle_outline_uses_themed_stroke_in_both_backends(compiler, tmp_path):
    from pptx import Presentation

    node = Rectangle(
        stroke=Stroke(
            style=AccentColor,
            width=pt(3),
            dash=(pt(4), pt(2)),
            opacity=0.5,
            line_join="bevel",
        ),
        fill_opacity=0,
    ).with_token(AccentColor, AccentColor.set(Color("#123456")))
    compiled = compiler.compile_view(node.frame(width=pt(90), height=pt(40)))
    rect = ET.fromstring(svg.render(compiled.drawable)).find(
        ".//{http://www.w3.org/2000/svg}g//{http://www.w3.org/2000/svg}rect"
    )
    assert rect is not None
    assert {
        key: rect.get(key)
        for key in (
            "fill-opacity",
            "stroke",
            "stroke-width",
            "stroke-dasharray",
            "stroke-opacity",
            "stroke-linejoin",
        )
    } == {
        "fill-opacity": "0",
        "stroke": "#123456",
        "stroke-width": "3.0",
        "stroke-dasharray": "4.0 2.0",
        "stroke-opacity": "0.5",
        "stroke-linejoin": "bevel",
    }

    path = tmp_path / "outline.pptx"
    pptx.render(CompiledDeck.from_views(compiled), path)
    shape = Presentation(path).slides[0].shapes[0]
    assert shape.line.width.pt == 3
    assert str(shape.line.color.rgb) == "123456"
    assert shape.element.xpath(".//a:solidFill/a:srgbClr/a:alpha/@val") == [
        "0",
        "50000",
    ]
    assert shape.element.xpath(".//a:ln/a:custDash/a:ds")
    assert shape.element.xpath(".//a:ln/a:bevel")

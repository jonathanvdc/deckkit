from xml.etree import ElementTree as ET

import pytest
from PIL import Image as PILImage
from pptx import Presentation

from deckkit import CompiledDeck
from deckkit.backends import pptx, svg
from deckkit.canvas import Stroke
from deckkit.drawables import DrawableRectangle
from deckkit.paint import GradientStop, LinearGradient
from deckkit.themes import AccentColor, Color, SpanStyle
from deckkit.units import pt
from deckkit.views import Image, Rectangle, Text, TextLine, TextSpan, VStack
from deckkit.views.semantic import Card, Pill, PipelineStage


def test_opacity_multiplies_for_native_text_shapes_and_pictures(compiler, tmp_path):
    asset = tmp_path / "swatch.png"
    PILImage.new("RGBA", (20, 20), "#FF000080").save(asset)
    view = VStack(
        Text("Plain").opacity(0.4),
        Text(TextLine("Rich", TextSpan("X", style=SpanStyle(foreground=AccentColor)))),
        Rectangle(stroke=Stroke(opacity=0.6), fill_opacity=0.8).frame(
            width=pt(20), height=pt(20)
        ),
        Image(str(asset)),
    ).opacity(0.5)
    compiled = compiler.compile_view(view)
    root = ET.fromstring(svg.render(compiled.drawable))
    assert [node.get("fill-opacity") for node in root.findall(".//{*}text")] == [
        "0.2",
        "0.5",
        "0.5",
    ]
    rect = root.find(".//{*}g/{*}rect")
    assert rect is not None
    assert (rect.get("fill-opacity"), rect.get("stroke-opacity")) == ("0.4", "0.3")
    picture = root.find(".//{*}image")
    assert picture is not None and picture.get("opacity") == "0.5"

    output = tmp_path / "opacity.pptx"
    pptx.render(CompiledDeck.from_views(compiled), output)
    plain, rich, shape, picture = Presentation(output).slides[0].shapes
    assert plain.element.xpath(".//a:rPr//a:alpha/@val") == ["20000"]
    assert rich.element.xpath(".//a:rPr//a:alpha/@val") == ["50000", "50000"]
    assert shape.element.xpath(".//a:solidFill//a:alpha/@val") == ["40000", "30000"]
    assert picture.element.xpath(".//a:blip/a:alphaModFix/@amt") == ["50000"]


def test_native_gradient_fills_resolve_stops_and_compose_with_opacity(
    compiler, tmp_path
):
    gradient = LinearGradient(
        (GradientStop(AccentColor, 0.0, 0.5), GradientStop(Color("#FFFFFF"), 1.0)),
        angle=90,
    )
    compiled = compiler.compile_view(
        VStack(
            Rectangle(fill=gradient, fill_opacity=0.5).frame(
                width=pt(80), height=pt(40)
            ),
            Text("123", fill=gradient),
            Text(
                TextLine("Mix", TextSpan("X", style=SpanStyle(background=AccentColor))),
                fill=gradient,
            ),
        ).with_token(AccentColor, AccentColor.set(Color("#123456")))
    )
    root = ET.fromstring(svg.render(compiled.drawable))
    definitions = root.findall(".//{*}linearGradient")
    assert len(definitions) == 3
    shape_def = definitions[0]
    assert [float(shape_def.attrib[key]) for key in ("x1", "y1", "x2", "y2")] == (
        pytest.approx([40, 0, 40, 40])
    )
    assert shape_def[0].get("stop-color") == "#123456"
    assert shape_def[0].get("stop-opacity") == "0.5"
    assert [text.get("fill") for text in root.findall(".//{*}text")] == [
        "url(#deckkit-gradient-2)",
        "url(#deckkit-gradient-3)",
        "url(#deckkit-gradient-3)",
    ]
    output = tmp_path / "gradients.pptx"
    pptx.render(CompiledDeck.from_views(compiled), output)
    shape, plain, highlight, rich = Presentation(output).slides[0].shapes
    assert shape.element.xpath(".//a:gradFill/a:lin/@ang") == ["5400000"]
    assert shape.element.xpath(".//a:gradFill//a:srgbClr/@val") == ["123456", "FFFFFF"]
    assert shape.element.xpath(".//a:gradFill//a:alpha/@val") == ["25000", "50000"]
    assert plain.element.xpath(".//a:rPr/a:gradFill//a:alpha/@val") == ["50000"]
    assert highlight.element.xpath(".//a:solidFill/a:srgbClr/@val") == ["123456"]
    assert rich.element.xpath(".//a:rPr/a:gradFill//a:alpha/@val") == ["50000", "50000"]


@pytest.mark.parametrize("component", [Card, Pill, PipelineStage])
def test_semantic_style_strokes_resolve_through_the_theme(compiler, component):
    source = component(Text("Label")).with_token(
        AccentColor, AccentColor.set(Color("#123456"))
    )
    normal = compiler.compile_view(source)
    outlined = compiler.compile_view(
        source.style(stroke=Stroke(AccentColor, width=pt(2), dash=(pt(4), pt(2))))
    )
    background = next(
        node for node in normal.drawable.walk() if isinstance(node, DrawableRectangle)
    )
    stroked = next(
        node for node in outlined.drawable.walk() if isinstance(node, DrawableRectangle)
    )
    assert background.stroke is None
    assert stroked.bounds == background.bounds
    assert stroked.color == background.color
    assert stroked.corner_radius == background.corner_radius
    assert (stroked.stroke, stroked.stroke_width, stroked.dash) == (
        "#123456",
        pt(2),
        (pt(4), pt(2)),
    )

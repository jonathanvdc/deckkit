from xml.etree import ElementTree as ET

from PIL import Image as PILImage
from pptx import Presentation

from deckkit import CompiledDeck
from deckkit.backends import pptx, svg
from deckkit.canvas import Stroke
from deckkit.themes import AccentColor
from deckkit.units import pt
from deckkit.views import Image, Rectangle, Text, TextLine, TextSpan, VStack


def test_opacity_multiplies_for_native_text_shapes_and_pictures(compiler, tmp_path):
    asset = tmp_path / "swatch.png"
    PILImage.new("RGBA", (20, 20), "#FF000080").save(asset)
    view = VStack(
        Text("Plain").opacity(0.4),
        Text(TextLine("Rich", TextSpan("X", foreground_style=AccentColor))),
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

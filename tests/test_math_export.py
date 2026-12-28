from xml.etree import ElementTree as ET

from deckkit import Deck
from deckkit.views import Math, Slide, Text


def test_svg_math_uses_local_glyph_paths_and_accessible_text(tmp_path):
    math = Math(r"\frac{x}{y}").link_to("more")
    deck = Deck(
        [Slide(Text.compose("Ratio ", math, ".")), Slide("Details").key("more")]
    )
    svg = ET.parse(deck.write_svgs(tmp_path / "svg")[0])
    node = svg.find(".//{*}a/{*}g/{*}g[@role='math']")
    assert node.get("aria-label") == "(x)/(y)"
    assert len(node.findall(".//{*}path")) == 2
    assert len(node.findall(".//{*}rect")) == 1
    assert svg.find(".//{*}image") is None
    assert "\ufffc" not in "".join(svg.getroot().itertext())

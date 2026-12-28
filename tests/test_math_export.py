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


def _equation(source, display=True):
    from deckkit.backends._omml import equation
    from deckkit.drawables.math import DrawableMath

    compiled = Deck([Slide(Math(source, display=display))]).compile()
    (node,) = (
        n
        for n in compiled.slides[0].initial.drawable.walk()
        if isinstance(n, DrawableMath)
    )
    return ET.fromstring(ET.tostring(equation(node)))


def test_math_xml_has_semantic_operators_scripts_and_matrix_rows():
    root = _equation(
        r"\sum_{i=0}^n x_i^2 = \frac{\sqrt[3]{a}}{\begin{pmatrix}x&y\\a&b\end{pmatrix}}"
    )
    assert root.find(".//{*}oMathPara/{*}oMath/{*}nary/{*}e/{*}sSubSup") is not None
    assert root.find(".//{*}f/{*}num/{*}rad/{*}deg/{*}r/{*}t").text == "3"
    assert len(root.findall(".//{*}d/{*}e/{*}m/{*}mr")) == 2
    assert not any("wordprocessingml" in n.tag for n in root.iter())


def test_inline_equation_writes_only_o_math_with_drawing_properties():
    root = _equation(r"\text{A \& B}<x^2", False)
    assert root.find("./{*}oMath/{*}r/{*}t").text == "A & B"
    assert root.find(".//{*}oMathPara") is None
    assert (
        root.find(".//{*}sSup/{*}sup/{*}r/{*}rPr/{*}latin").get("typeface")
        == "STIX Two Math"
    )

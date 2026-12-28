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
    from deckkit.drawables import DrawableMath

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


def test_presentation_retains_native_equations_fallbacks_links_and_faces(tmp_path):
    from zipfile import ZipFile

    from deckkit.views import VStack

    body = VStack(
        Math(r"\frac{a}{b}").link_to("target"), Text.compose("Cost ", Math("n^2"), ".")
    )
    deck = Deck([Slide(body), Slide("Result").key("target")])
    path = tmp_path / "math.pptx"
    deck.write_pptx(path)
    with ZipFile(path) as z:
        assert not any(n.startswith("ppt/media/") for n in z.namelist())
        assert b"STIX Two Math" in z.read("ppt/presentation.xml")
        root = ET.fromstring(z.read("ppt/slides/slide1.xml"))
    first, second = root.findall(".//{*}AlternateContent")
    for item in (first, second):
        choice, fallback = item
        assert choice.get("Requires") == "a14"
        assert choice.find(".//{*}cNvPr").attrib == fallback.find(".//{*}cNvPr").attrib
        assert fallback.find(".//{*}oMath") is None
        assert choice.find(".//{*}p/{*}r") is None
    assert first.find(".//{*}Choice//{*}oMathPara//{*}f") is not None
    assert second.find(".//{*}m/{*}oMath/{*}sSup") is not None
    assert first.find(".//{*}Fallback//{*}cNvPr").get("descr") == "(a)/(b)"
    assert first.find(".//{*}Fallback//{*}custGeom//{*}quadBezTo") is not None
    assert len(first.findall(".//{*}hlinkClick")) == 2


def test_equation_motion_and_edits_keep_reachable_animation_ids(tmp_path):
    from zipfile import ZipFile

    from deckkit.animation import Animation, FallbackPolicy, SlideTimeline
    from deckkit.units import pt

    class Move(Slide):
        def timeline(self):
            return SlideTimeline.steps(3)

        def body(self, context):
            step = context.state["step"]
            return (
                Math("x^2" if step < 2 else "x^3")
                .key("power")
                .offset(x=pt(min(1, step) * 90))
                .animation(Animation.smooth(fallback=FallbackPolicy.CROSSFADE))
            )

    path = tmp_path / "moves.pptx"
    Deck([Move()]).write_pptx(path)
    with ZipFile(path) as z:
        root = ET.fromstring(z.read("ppt/slides/slide1.xml"))
    choices = root.findall(".//{*}Choice")
    assert len(choices) == 2
    assert root.find(".//{*}animMotion") is not None
    targets = {target.get("spid") for target in root.findall(".//{*}spTgt")}
    assert targets == {c.find(".//{*}cNvPr").get("id") for c in choices}


def test_nary_operands_respect_grouping_signs_and_products():
    import pytest

    from deckkit.math import Symbol

    with pytest.raises(ValueError, match="one character"):
        Symbol("sum", "large")
    for term in ("(x_i + y_i)", "f(x_i, y_i)", "-x_i", r"a_i \cdot b_i"):
        root = _equation(r"\sum_i " + term + "+1")
        operand = root.find(".//{*}nary/{*}e")
        reference = _equation(term)
        assert "".join(operand.itertext()) == "".join(reference.itertext())


def test_semantic_names_do_not_interrupt_equation_motion(tmp_path):
    from zipfile import ZipFile

    from deckkit.animation import Animation, SlideTimeline
    from deckkit.units import pt

    class Rename(Slide):
        def timeline(self):
            return SlideTimeline.steps(2)

        def body(self, context):
            step = context.state["step"]
            return (
                Math(r"\term{named}{x}+y" if step else "x+y")
                .key("formula")
                .offset(x=pt(step * 40))
                .animation(Animation.smooth())
            )

    file = tmp_path / "rename.pptx"
    Deck([Rename()]).write_pptx(file)
    with ZipFile(file) as z:
        assert (
            ET.fromstring(z.read("ppt/slides/slide1.xml")).find(".//{*}animMotion")
            is not None
        )


def test_term_color_reaches_large_operator_svg_and_fallback_layers(tmp_path):
    from zipfile import ZipFile

    from deckkit.theme import Color
    from deckkit.views import MathSelection, VStack

    formula = Math(r"\term{op}{\sum}_{i=1}^n x_i").style(
        MathSelection.term("op"), foreground=Color("#123456")
    )
    deck = Deck(
        [
            Slide(VStack(formula.link_to("target"), formula)),
            Slide("Result").key("target"),
        ]
    )
    svg = ET.parse(deck.write_svgs(tmp_path / "svg")[0])
    assert len(svg.findall(".//{*}path[@fill='#123456']")) == 2
    file = tmp_path / "term-color.pptx"
    deck.write_pptx(file)
    with ZipFile(file) as z:
        root = ET.fromstring(z.read("ppt/slides/slide1.xml"))
    ids = set()
    for choice, fallback in root.findall(".//{*}AlternateContent"):
        assert choice.find(".//{*}naryPr/{*}ctrlPr//{*}srgbClr").get("val") == "123456"
        assert fallback.find(".//{*}grpSp/{*}sp//{*}srgbClr").get("val") == "123456"
        assert choice.find(".//{*}cNvPr").attrib == fallback.find(".//{*}cNvPr").attrib
        for item in fallback.findall(".//{*}cNvPr"):
            assert item.get("id") not in ids
            ids.add(item.get("id"))
    assert len(ids) == 6
    assert len(root.findall(".//{*}hlinkClick")) == 2


def test_nary_operand_stops_after_paired_bars_and_accepts_spaced_unary_sign():
    from deckkit.math import MathComparison, parse_math

    for term in (r"|x_i|", r"\vert x_i\vert", r"\Vert x_i\Vert", r"\,-x_i", r"|x_i|^2"):
        source = r"\sum_i " + term
        formula = _equation(source + "+z")
        body = formula.find(".//{*}nary/{*}e")
        assert "".join(body.itertext()) == "".join(_equation(term).itertext())
        parts = MathComparison(None, parse_math(source + "+z")).alignment
        assert len(parts) == 3
        assert parts[0].after.expression == parse_math(source)


def test_matrix_declares_all_editable_columns():
    root = _equation(r"\begin{matrix}1&2&3\\4&5&6\end{matrix}")
    count = root.find(".//{*}mPr/{*}mcs/{*}mc/{*}mcPr/{*}count")
    assert list(count.attrib.values()) == ["3"]


def test_extreme_office_operator_depth_fails_before_writing_an_unreadable_file(
    tmp_path,
):
    import pytest

    deck = Deck([Slide(Math(r"\sum " * 130 + "x"))])
    destination = tmp_path / "depth.pptx"
    with pytest.raises(ValueError, match="too deeply"):
        deck.write_pptx(destination)
    assert not destination.exists()


def test_named_signed_terms_on_either_side_of_a_sum_operand_boundary():
    from deckkit.math import MathComparison, parse_math

    source = r"\sum_i \term{input}{-x_i}\term{extra}{+z}"
    body = _equation(source).find(".//{*}nary/{*}e")
    assert "".join(body.itertext()) == "".join(_equation("-x_i").itertext())
    parts = MathComparison(None, parse_math(source)).alignment
    assert [part.after.key for part in parts] == [None, "extra"]

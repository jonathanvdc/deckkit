import pytest

from deckkit._bundled_fonts import STIX_MATH, DefaultFontResolver
from deckkit.math import parse_math
from deckkit.math._font import MathMetrics
from deckkit.math._typeset import Typesetter


@pytest.fixture
def engine():
    return Typesetter(MathMetrics(DefaultFontResolver().resolve(STIX_MATH), 20))


def test_fractions_are_centered_with_clearance(engine):
    frac = engine.layout(parse_math(r"\frac{x_i}{x^2 + y^2}"))
    numerator, denominator = frac.children
    (bar,) = frac.rules
    assert bar.y + bar.height / 2 == pytest.approx(-engine.axis)
    assert (
        numerator.y + numerator.box.descent
        < bar.y
        < bar.y + bar.height
        < denominator.y - denominator.box.ascent
    )
    for part in frac.children:
        assert part.x + part.box.width / 2 == pytest.approx(frac.width / 2)


def test_stacked_and_side_limits(engine):
    term = parse_math(r"\sum_{i=0}^{n}")
    display = engine.layout(term)
    _base, sub, sup = display.children
    assert sub.y > 0 > sup.y
    assert sub.x + sub.box.width / 2 == pytest.approx(display.width / 2)
    small = Typesetter(engine.base, display=False).layout(term)
    assert small.children[1].x >= small.children[0].box.width
    assert small.height < display.height


@pytest.mark.parametrize(
    "term",
    [r"f_i^2", r"\frac{x_i+y_i}{\frac{1}{2}}", r"\term{op}{a+b}=c", r"\int_0^1x^2\,dx"],
)
def test_equation_geometry_is_indexed_by_occurrence(engine, term):
    expr = parse_math(term)
    tree = engine.layout(expr)
    nodes = dict(tree.at().walk())
    assert set(nodes) == dict(expr.walk()).keys()
    for pos in nodes.values():
        assert pos.x >= 0
        assert pos.y - pos.box.ascent >= -tree.ascent - 1e-6
        assert pos.y + pos.box.descent <= tree.descent + 1e-6
        assert pos.x + pos.box.width <= tree.width + 1e-6


def test_radical_bar_and_degree_cover_the_radicand(engine):
    expr = parse_math(r"\sqrt[3]{\frac{x^2}{y}}")
    root = engine.layout(expr)
    (bar,) = root.rules
    radicand, index = root.children
    assert bar.y + bar.height < -radicand.box.ascent
    assert index.x + index.box.width < radicand.x
    assert bar.x <= radicand.x < radicand.x + radicand.box.width <= bar.x + bar.width
    assert root.descent >= radicand.box.descent


def test_matrix_columns_and_delimiters_follow_the_math_axis(engine):
    expr = parse_math(r"\begin{bmatrix}x_1 & 21 \\ 123 & \frac{1}{2}\end{bmatrix}")
    pair = engine.layout(expr)
    (content,) = pair.children
    matrix = content.box
    a, b, c, d = matrix.children
    assert a.y == b.y < c.y == d.y
    assert a.x + a.box.width / 2 == pytest.approx(c.x + c.box.width / 2)
    assert b.x + b.box.width / 2 == pytest.approx(d.x + d.box.width / 2)
    assert (matrix.ascent - matrix.descent) / 2 == pytest.approx(engine.axis)
    assert len(pair.glyphs) == 2
    assert content.x > 0


def test_math_cooperates_with_font_fitting_and_inline_text():
    from deckkit import Deck
    from deckkit.inspection import require_font
    from deckkit.units import pt
    from deckkit.views import Math, Slide, Text

    formula = Math(r"\frac{\term{total}{x+y}}{2}").key("mean")
    content = (
        Text.compose("The mean is ", formula, ".")
        .fit_font([pt(12), pt(30)])
        .frame(width=pt(130), height=pt(35))
    )
    report = Deck([Slide(content)]).inspect()
    node = report.slide(1).state().layout.find(key="mean")
    total = node.anchor("total").bounds
    assert total.width < node.bounds.width and total.height < node.bounds.height
    (sample,) = node.font_samples(text_role="math")
    assert sample.size == pt(12)
    assert not report.check(require_font(text_role="math", family="STIX Two Math"))
    assert report.check(require_font(text_role="math", fixed_pitch=True))


def test_math_rejects_ambiguous_term_keys_and_text_only_faces():
    from deckkit import Deck
    from deckkit.fonts import Font
    from deckkit.themes import MathFont
    from deckkit.views import Math, Slide

    with pytest.raises(ValueError, match="Duplicate math term"):
        Math(r"\term{x}{1}+\term{x}{2}")
    with pytest.raises(ValueError, match="MATH"):
        Deck([Slide(Math("x").with_token(MathFont, Font("Source Sans 3")))]).inspect()


@pytest.mark.parametrize("expression", [r"\sum", "y", r"\lim", "a+b"])
def test_naming_a_script_base_is_transparent(engine, expression):
    from deckkit.math import Script, Symbol
    from deckkit.math.expressions import linear_text

    base = parse_math(expression)
    plain = Script(base, Symbol("i"), Symbol("2"))
    keyed = Script(base.key("base"), Symbol("i"), Symbol("2"))
    assert linear_text(plain) == linear_text(keyed)
    left, right = engine.layout(plain), engine.layout(keyed)
    assert (left.width, left.height, left.children[1:]) == (
        right.width,
        right.height,
        right.children[1:],
    )


@pytest.mark.parametrize(
    "plain, keyed",
    [
        ("a+b+c", r"a\term{b}{+b}+c"),
        ("a+b+c", r"a\term{b}{+\term{inner}{b+}}c"),
        ("a=bc", r"a\term{rhs}{=b}c"),
        ("x+1=2", r"\term{a}{x+}1=2"),
        ("-b+c", r"\term{first}{-b}+c"),
    ],
)
def test_grouping_a_signed_term_preserves_spacing_and_anchor_paths(
    engine, plain, keyed
):
    def positions(source):
        expr = parse_math(source)
        tree = engine.layout(expr)
        boxes = dict(tree.at().walk())
        assert boxes.keys() == dict(expr.walk()).keys()
        return [b.x for b in boxes.values() if b.box.glyphs]

    assert positions(plain) == pytest.approx(positions(keyed))


@pytest.mark.parametrize("display", [True, False])
def test_integral_limits_follow_the_slant_without_extending_the_upper_tip(
    engine, display
):
    style = Typesetter(engine.base, display)
    base, low, high = style.layout(parse_math(r"\int_0^1")).children
    assert high.x == pytest.approx(base.box.width)
    assert 0 < low.x < high.x
    assert high.x - low.x == pytest.approx(base.box.italic)


def test_small_font_check_sees_nested_scripts_within_one_editable_equation():
    from deckkit import Deck
    from deckkit.inspection import distinct_font_sizes, minimum_font_size
    from deckkit.units import pt
    from deckkit.views import Math, Slide

    report = Deck([Slide(Math("x^{a_i}").font(size=pt(20)).key("power"))]).inspect()
    node = report.slide(1).state().layout.find(key="power")
    (sample,) = node.font_samples(text_role="math")
    assert sample.size == pt(20)
    assert sample.glyph_sizes == distinct_font_sizes(node)
    smallest, middle, largest = sample.glyph_sizes
    assert smallest < middle == pt(14) < largest == sample.size
    assert report.check(minimum_font_size(middle, text_role="math"))
    assert report.check(minimum_font_size(middle))
    assert not report.check(minimum_font_size(smallest))


def test_typeset_without_layout_engine():
    from deckkit.math import typeset
    from deckkit.units import pt

    expr = parse_math(r"\frac{a}{b}")
    font = DefaultFontResolver().resolve(STIX_MATH)
    geometry = typeset(expr, font=font, size=pt(24))
    assert pt(0) < geometry.axis < geometry.baseline < geometry.height
    assert geometry.width == geometry.bounds_for([()]).width
    assert geometry.expression is expr
    with pytest.raises(ValueError, match="positive"):
        typeset(expr, font=font, size=pt(0))

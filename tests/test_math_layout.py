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

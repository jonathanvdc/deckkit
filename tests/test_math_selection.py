import pytest

from deckkit import Deck
from deckkit.math import MathSelection, Symbol, parse_math
from deckkit.views import Math, Slide


def test_occurrences_ignore_names_and_disambiguate_in_source_order():
    tree = parse_math(r"\frac{\term{top}{x^2}}{x^2} + x")
    assert MathSelection.term("top").resolve(tree) == (((0, 0),),)
    assert MathSelection.expression("x^2", occurrence="all").resolve(tree) == (
        ((0, 0),),
        ((0, 1),),
    )
    assert MathSelection.expression(Symbol("x"), occurrence=2).resolve(tree) == (
        ((0, 1, 0),),
    )
    with pytest.raises(ValueError, match="Ambiguous"):
        Math(tree).anchor("both", "x^2")
    with pytest.raises(ValueError, match="not found"):
        Math(tree).anchor("z", "z")
    with pytest.raises(ValueError, match="unique"):
        Math(tree).anchor("top", MathSelection.term("top"))
    with pytest.raises(ValueError, match="one-based"):
        MathSelection.expression("x", occurrence=True)


def test_anchors_include_gaps_within_one_occurrence_and_union_across_matches():
    formula = (
        Math(r"\term{lhs}{a} + b = a + b")
        .anchor("second", MathSelection.expression("a+b", occurrence=2))
        .anchor("both", MathSelection.expression("a+b", occurrence="all"))
        .key("test")
    )
    node = Deck([Slide(formula)]).inspect().slide(1).state().layout.find(key="test")
    second = node.anchor("second").bounds
    both = node.anchor("both").bounds
    assert both.x == node.anchor("lhs").bounds.x < second.x
    assert both.width == node.bounds.width
    assert second.x + second.width == both.x + both.width

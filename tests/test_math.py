import pytest

from deckkit.math import Fraction, Matrix, Row, Script, Symbol


def test_expression_paths_distinguish_repeated_subexpressions():
    x = Symbol("x")
    term = Script(x, upper=Symbol("2")).key("square")
    expression = Row(x, Symbol("+"), Fraction(term, x))
    assert [path for path, node in expression.walk() if node == x] == [
        (0,),
        (2, 0, 0, 0),
        (2, 1),
    ]
    assert Symbol("-") == Symbol("−")
    assert Matrix([[x, x]]).children == (x, x)


def test_expression_invariants_at_construction():
    x = Symbol("x")
    with pytest.raises(ValueError, match="equal length"):
        Matrix([[x], [x, x]])
    with pytest.raises(TypeError, match="expression"):
        Fraction(x, "y")
    with pytest.raises(ValueError, match="subscript"):
        Script(x)
    with pytest.raises(ValueError, match="invalid XML"):
        Symbol("a\x00")

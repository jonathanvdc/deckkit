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


def test_notation_produces_the_same_expression_as_python():
    from deckkit.math import Delimited, Radical, parse_math

    x = Symbol("x")
    assert parse_math(r"\frac{x_i^2}{\sqrt[3]{x}}") == Fraction(
        Script(x, Symbol("i"), Symbol("2")), Radical(x, Symbol("3"))
    )
    assert parse_math(r"\left(\alpha \leq \infty\right)") == Delimited(
        Row(Symbol("α"), Symbol("≤"), Symbol("∞"))
    )
    assert parse_math(r"\sum_{i=0}^{n} x_i").children[0].base.kind == "large"
    assert parse_math(r"\term{weight}{x}") == x.key("weight")
    assert parse_math(r"\begin{pmatrix} x & 1\\ 0 & x \end{pmatrix}") == Delimited(
        Matrix([[x, Symbol("1")], [Symbol("0"), x]])
    )
    assert parse_math(r"\text{A \& B}").value == "A & B"


@pytest.mark.parametrize(
    "source",
    [
        "",
        "x & y",
        r"\unknown{x}",
        r"x_a_b",
        "^2",
        r"\frac{x}",
        "x^{",
        "a}",
        r"\left(x",
        r"\sqrt[]2",
        r"\begin{bmatrix}1 & 2 \\ 3\end{bmatrix}",
        r"\begin{matrix}x\end{cases}",
    ],
)
def test_malformed_equation_points_at_input(source):
    from deckkit.math import MathSyntaxError, parse_math

    with pytest.raises(MathSyntaxError, match="character") as error:
        parse_math(source)
    assert error.value.source == source
    assert 0 <= error.value.offset <= len(source)


def test_linear_equations_preserve_grouping_and_named_operators():
    from deckkit.math import parse_math
    from deckkit.math.expressions import linear_text

    assert linear_text(parse_math(r"\frac{x}{y}^2")) == "((x)/(y))^2"
    assert linear_text(parse_math(r"\sin x")) == "sin x"


def test_excessively_nested_math_fails_before_layout():
    from deckkit.math import Radical
    from deckkit.views import Math

    expr = Symbol("x")
    for _ in range(150):
        expr = Radical(expr)
    with pytest.raises(ValueError, match="nest"):
        Math(expr)


def test_numbers_are_whole_atoms_in_rows_but_not_unbraced_arguments():
    from deckkit.math import MathComparison, MathSelection, parse_math

    assert parse_math("16.25") == Symbol("16.25")
    assert parse_math("12^2") == Script(Symbol("12"), upper=Symbol("2"))
    assert parse_math("x^{12}") == Script(Symbol("x"), upper=Symbol("12"))
    assert parse_math("x^12") == Row(
        Script(Symbol("x"), upper=Symbol("1")), Symbol("2")
    )
    assert parse_math(r"\frac12") == Fraction(Symbol("1"), Symbol("2"))
    expr = parse_math(r"x_{10} = .75")
    assert MathSelection.expression(".75").resolve(expr) == (((2,),),)
    assert len(MathComparison(None, expr).alignment) == 3
    with pytest.raises(ValueError, match="not found"):
        MathSelection.expression("7").resolve(expr)

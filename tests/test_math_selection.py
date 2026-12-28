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


def test_repeated_highlights_keep_disjoint_geometry_and_unchanged_metrics():
    from deckkit.drawables import DrawableMath, DrawableRectangle
    from deckkit.theme import Color

    formula = Math(r"x^2 + x^2")
    focus = formula.highlight(
        MathSelection.expression("x^2", occurrence="all"),
        foreground=Color("#226644"),
        key="squares",
    ).style(MathSelection.expression("2", occurrence=2), foreground=Color("#721B32"))
    a, b = Deck([Slide(formula), Slide(focus)]).compile().slides
    old = next(d for d in a.initial.drawable.walk() if isinstance(d, DrawableMath))
    nodes = list(b.initial.drawable.walk())
    new = next(d for d in nodes if isinstance(d, DrawableMath))
    left, right = [d for d in nodes if isinstance(d, DrawableRectangle)]
    assert old.bounds == new.bounds
    assert left.bounds.x + left.bounds.width < right.bounds.x
    assert [color for color, _ in new.ink()] == [
        "#226644",
        "#226644",
        new.color,
        "#226644",
        "#721B32",
    ]


def test_selection_follows_structural_child_order_and_validates_custom_matches():
    tree = parse_math(r"\sqrt[x]{x} + a^x_x")
    assert MathSelection.expression("x", occurrence="all").resolve(tree) == (
        ((0, 0),),
        ((0, 1),),
        ((2, 1),),
        ((2, 2),),
    )
    for bad in [(), ((),), (((3,),),), (((0,), (0, 1)),), (((2,),), ((0,),))]:

        class Broken(MathSelection):
            def select(self, expression, matches=bad):
                return matches

        with pytest.raises(ValueError):
            Math(tree).highlight(Broken())


def test_comparisons_reject_duplicate_term_names_at_any_depth():
    from deckkit.math import MathComparison

    expr = parse_math(r"\term{a}{y} + \sqrt{\term{a}{x}}")
    with pytest.raises(ValueError, match="Duplicate"):
        MathComparison(None, expr)


def test_background_padding_preserves_term_anchor_and_layout():
    from deckkit.drawables import DrawableRectangle
    from deckkit.units import pt

    equation = Math("a+b").highlight("+", key="sign", padding=pt(3)).key("eq")
    report = Deck([Slide(equation)]).inspect()
    bounds = report.slide(1).state().layout.find(key="eq").anchor("sign").bounds
    canvas = report.compiled.slides[0].initial.drawable
    mark = next(d for d in canvas.walk() if isinstance(d, DrawableRectangle))
    assert mark.bounds == bounds.expanded(pt(3))
    with pytest.raises(ValueError, match="nonnegative"):
        Math("x").highlight("x", padding=pt(-1))


def test_invalid_term_colors_fail_when_authoring_a_formula():
    with pytest.raises(TypeError, match="Color"):
        Math("x").style("x", foreground="#cc5533")


def test_inspect_equations_by_linear_text_type_and_authored_scope():
    from deckkit.drawables import DrawableMath
    from deckkit.views import Text, VStack

    body = VStack(
        Math("x^2").key("eq"), Text.compose("Area ", Math("x^2")), Text("x^2")
    )
    scene = Deck([Slide(body)]).inspect().slide(1).state()
    assert len(scene.drawing.find_all(text="x^2")) == 3
    equations = scene.drawing.find_all(drawable_type=DrawableMath, text="x^2")
    assert len(equations) == 2
    equation = scene.drawing.find(text="x^2", within=scene.layout.find(key="eq"))
    assert equation is equations[0]


def test_measured_math_decorations_follow_each_match():
    from deckkit.drawables import DrawableRectangle
    from deckkit.units import pt
    from deckkit.views import Outline, Rectangle

    terms = MathSelection.expression("x", occurrence="all")
    formula = (
        Math("x+x")
        .decorate(terms, Outline(padding=pt(2)), key="both")
        .decorate("+", Rectangle())
    )
    scene = Deck([Slide(formula)]).inspect().slide(1).state()
    left, right = scene.layout.math().select(terms)
    first, second, custom = scene.drawing.find_all(drawable_type=DrawableRectangle)
    assert first.bounds == left.bounds.expanded(pt(2))
    assert second.bounds == right.bounds.expanded(pt(2))
    assert custom.bounds == scene.layout.math().select("+")[0].bounds
    assert scene.layout.math().root.anchor("both").bounds.x == left.bounds.x

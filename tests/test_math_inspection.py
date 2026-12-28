import pytest

from deckkit import Deck
from deckkit.math import MathSelection
from deckkit.units import pt
from deckkit.views import Math, MathEvolution, Slide, Text, VStack


def test_unsplit_semantics_survive_motion_reservation_and_rotation():
    source = Math(r"\term{square}{x^2}+1")
    versions = MathEvolution({"start": source, "end": r"\frac{1}{2}+x"})
    slides = [
        Slide(formula.key("eq").rotation(13))
        for formula in (source, versions.at("start", reserve="both"))
    ]
    for scene in Deck(slides).inspect().scenes():
        eq = scene.layout.math("eq")
        assert eq.text == "x^2+1"
        assert eq.expression == source.expression
        square = eq.term("square")
        assert square.visible and len(square.font_sizes) == 2
        assert square.bounds == eq.root.anchor("square").bounds
        assert eq.select("x^2") == (square,)
        assert eq.select("2")[0].font_sizes == square.font_sizes[:1]
        assert eq.baseline.y > pt(0)


def test_inline_equations_preserve_scope_repetition_and_visibility():
    body = Text.compose("Twice ", Math("x+x")).key("sentence")
    layout = (
        Deck([Slide(VStack(body, Math(r"\term{v}{a}").hidden().key("hidden")))])
        .inspect()
        .slide(1)
        .state()
        .layout
    )
    assert len(layout.equations()) == 2
    with pytest.raises(LookupError):
        layout.math()
    assert not layout.math("hidden").term("v").visible
    eq = layout.find(key="sentence").math()
    first, second = eq.select(MathSelection.expression("x", occurrence="all"))
    assert first.bounds.x < second.bounds.x
    assert eq.select("x+")[0].text == "x+"

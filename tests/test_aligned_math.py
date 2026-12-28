import pytest

from deckkit import Deck
from deckkit.drawables.math import DrawableMath
from deckkit.math import Symbol
from deckkit.units import pt
from deckkit.views import AlignedMath, Math, Slide


def test_alignment_points_preserve_rows_and_baselines():
    aligned = AlignedMath(
        r"f(x)&=\frac{a}{b}",
        "&=2",
        (Symbol("z"), Math("=3").font(size=pt(23))),
        horizontal_spacing=pt(7),
        vertical_spacing=pt(10),
    )
    nodes = [
        d
        for d in Deck([Slide(aligned)]).compile().slides[0].initial.drawable.walk()
        if isinstance(d, DrawableMath)
    ]
    first, rhs, continued, last, value = nodes
    assert rhs.bounds.x == continued.bounds.x == value.bounds.x
    for left, right in ((first, rhs), (last, value)):
        assert left.bounds.x + left.bounds.width + pt(7) == right.bounds.x
        assert (left.bounds.y.points + left.geometry.root.y) == pytest.approx(
            right.bounds.y.points + right.geometry.root.y
        )
    assert continued.bounds.y >= rhs.bounds.y + rhs.bounds.height + pt(10)


def test_alignment_skips_matrix_stops_and_escaped_characters():
    aligned = AlignedMath(
        r"A &= \begin{bmatrix}a&b\\c&d\end{bmatrix} & B &= \text{A \& B}"
    )
    assert len(aligned.children) == 4
    assert aligned.children[1] == Math(r"= \begin{bmatrix}a&b\\c&d\end{bmatrix}")
    with pytest.raises(ValueError, match="at least one"):
        AlignedMath("&")


def test_alignment_consumes_each_row_exactly_once():
    line = (None, "x", "=1")
    assert AlignedMath(iter(line)).children == AlignedMath(line).children

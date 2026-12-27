import pytest

from deckkit.annotations import Anchor, Annotated, Beside, Label
from deckkit.geometry import RelativePoint
from deckkit.units import pt
from deckkit.views import HStack, Rectangle


def rect(w=40, h=20):
    return Rectangle().frame(width=pt(w), height=pt(h))


def place(compiler, policy, *, hidden=False):
    return compiler.compile_view(
        Annotated(
            HStack(
                rect(40, 100).key("source"),
                rect().key("blocker").hidden(when=hidden),
                alignment="center",
                spacing=pt(10),
            ),
            Label(Anchor("source"), rect(), placement=policy, key="note"),
        ),
        inspect=True,
    ).layout


@pytest.mark.parametrize("hidden", [True, False])
def test_beside_checks_alternatives_and_reserves_hidden_siblings(compiler, hidden):
    layout = place(compiler, Beside(gap=pt(8)), hidden=hidden)
    note = layout.find(key="note").bounds
    source = layout.find(key="source").bounds
    assert note.x + note.width == source.x - pt(8)
    assert note.center.y == source.center.y


def test_beside_slides_to_keep_its_preferred_side(compiler):
    layout = place(compiler, Beside(gap=pt(4), allow_sliding=True))
    note = layout.find(key="note").bounds
    source = layout.find(key="source").bounds
    assert note.x == source.x + source.width + pt(4)
    assert abs((note.center.y - source.center.y).points) == 24
    assert not note.intersection(layout.find(key="blocker").bounds)


def test_beside_respects_restricted_sides_and_strict_fallback(compiler):
    with pytest.raises(ValueError, match="No clear placement"):
        place(compiler, Beside(alternatives=(), fallback="error"))
    with pytest.raises(ValueError, match="alignment"):
        Label(Anchor("a"), rect(), placement=Beside(), alignment=RelativePoint.top)
    with pytest.raises(ValueError, match="side"):
        Beside("unknown")
    with pytest.raises(ValueError, match="gap"):
        Beside(gap=pt(-1))

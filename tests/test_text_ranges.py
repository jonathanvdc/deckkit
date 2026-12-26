import pytest

from deckkit.annotations import Anchor, Annotated, Label
from deckkit.drawables import DrawableRectangle, DrawableText
from deckkit.geometry import Bounds, RelativePoint
from deckkit.units import pt
from deckkit.views import Rectangle, Text, TextLine, TextRange


def measured_anchor(compiler, content, name="focus"):
    view = Annotated(
        content.key("source"),
        *(
            Label(
                Anchor.descendant("source", name, corner),
                Rectangle().frame(width=pt(1), height=pt(1)),
                alignment=RelativePoint.top_left,
            )
            for corner in (RelativePoint.top_left, RelativePoint.bottom_right)
        ),
    )
    nodes = tuple(compiler.compile_view(view).drawable.walk())
    a, b = [n.bounds for n in nodes if isinstance(n, DrawableRectangle)][-2:]
    return Bounds(a.x, a.y, b.x - a.x, b.y - a.y), nodes


def test_literal_across_spans_wraps_and_modifiers(compiler):
    content = (
        Text(TextLine("one ele", "phant", " end"))
        .font(size=pt(20))
        .range_anchor("focus", "elephant end")
        .frame(width=pt(85))
        .padding(pt(8))
    )
    bounds, nodes = measured_anchor(compiler, content)
    text = next(n for n in nodes if isinstance(n, DrawableText))
    assert text.metrics.lines == ("one", "elephant", "end")
    height = text.metrics.line_height
    assert bounds.x == text.content_bounds.x
    assert bounds.y == text.content_bounds.y + height
    assert bounds.width == text.metrics.width
    assert bounds.height.points == pytest.approx(2 * height.points)


def test_source_slice_in_a_shaped_run_does_not_change_layout(compiler):
    text = Text("v + v", flow="verbatim")
    selected = text.range_anchor("focus", "v", occurrence=2)
    bounds, nodes = measured_anchor(compiler, selected)
    original = next(
        n
        for n in compiler.compile_view(text).drawable.walk()
        if isinstance(n, DrawableText)
    )
    displayed = next(n for n in nodes if isinstance(n, DrawableText))
    assert original.metrics == displayed.metrics
    assert (
        bounds.x + bounds.width == displayed.content_bounds.x + original.metrics.width
    )
    assert 0 < bounds.width.points < original.metrics.width.points / 2
    assert (
        bounds
        == measured_anchor(compiler, text.range_anchor("focus", TextRange(4, 5)))[0]
    )


@pytest.mark.parametrize(
    "selection, occurrence, reason",
    [
        ("", None, "empty"),
        ("a", None, "Ambiguous"),
        ("a", 0, "one-based"),
        ("a", 3, "not found"),
        (TextRange(0, 9), None, "beyond"),
        (TextRange(0, 1), 1, "Only string"),
        ("e", None, "grapheme"),
    ],
)
def test_invalid_selection(selection, occurrence, reason):
    with pytest.raises(ValueError, match=reason):
        Text("aa e\u0301").range_anchor("focus", selection, occurrence=occurrence)


def test_line_and_range_anchors_share_names(compiler):
    text = Text("alpha")
    with pytest.raises(ValueError, match="Duplicate"):
        text.range_anchor("x", "alpha").line_anchor("x", first_line=1)
    with pytest.raises(ValueError, match="Duplicate"):
        text.line_anchor("x", first_line=1).range_anchor("x", "alpha")
    with pytest.raises(ValueError, match="no rendered characters"):
        compiler.compile_view(Text(" alpha").range_anchor("space", " "))

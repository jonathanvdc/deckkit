import pytest

from deckkit.annotations import Anchor, Annotated, Label
from deckkit.drawables import DrawableRectangle, DrawableText
from deckkit.geometry import RelativePoint
from deckkit.units import pt
from deckkit.views import Code, Rectangle, Text, Variants


def _text(compiler, view):
    (text,) = (
        node
        for node in compiler.compile_view(view).drawable.walk()
        if isinstance(node, DrawableText)
    )
    return text


def test_fit_font_uses_largest_size_in_range_and_preserves_overflow(compiler):
    code = Code("some expression")
    width = _text(compiler, code.fit_font(minimum=pt(15), maximum=pt(15))).bounds.width
    fitted = code.fit_font(minimum=pt(10), maximum=pt(20))
    assert _text(compiler, fitted).font_size == pt(20)
    assert _text(compiler, fitted.frame(width=width)).font_size == pt(15)
    small = _text(compiler, fitted.frame(width=pt(1)))
    assert small.font_size == pt(10)
    assert small.bounds.width > pt(1)


def test_fit_font_remeasures_wrapping_and_line_height(compiler):
    text = Text("hello world").font(size=pt(20), line_height=pt(30))
    width = _text(compiler, Text("world").font(size=pt(15))).bounds.width + pt(2)
    fitted = text.fit_font(minimum=pt(10), maximum=pt(20)).frame(
        width=width, height=pt(45)
    )
    actual = _text(compiler, fitted)
    assert actual.font_size == pt(15)
    assert actual.bounds.height == pt(45)


def test_fit_font_measures_all_variants_with_the_same_size(compiler):
    choices = {"short": Code("x"), "long": Code("long_name_here")}

    def font(selected):
        return _text(
            compiler,
            Variants(choices, selected=selected)
            .fit_font(minimum=pt(8), maximum=pt(24))
            .frame(width=pt(120)),
        ).font_size

    assert pt(8) < font("short") == font("long") < pt(24)


def test_fitted_code_forwards_range_geometry(compiler):
    code = Code("return answer").anchor("term", "answer")
    view = Annotated(
        code.fit_font(minimum=pt(8), maximum=pt(22)).key("code").frame(width=pt(100)),
        Label(
            Anchor.descendant("code", "term", RelativePoint.top_right),
            Rectangle().frame(width=pt(1), height=pt(1)),
            alignment=RelativePoint.top_left,
        ),
    )
    nodes = tuple(compiler.compile_view(view).drawable.walk())
    (mark,) = (n for n in nodes if isinstance(n, DrawableRectangle))
    (text,) = (n for n in nodes if isinstance(n, DrawableText))
    assert pt(8) < text.font_size < pt(22)
    assert mark.bounds.x == text.content_bounds.x + text.content_bounds.width
    assert mark.bounds.y == text.content_bounds.y


@pytest.mark.parametrize(("low", "high"), [(0, 10), (-1, 10), (14, 10)])
def test_fit_font_rejects_invalid_bounds(low, high):
    with pytest.raises(ValueError, match="minimum"):
        Text("a").fit_font(minimum=pt(low), maximum=pt(high))
    with pytest.raises(TypeError, match="Length"):
        Text("a").fit_font(minimum=low, maximum=pt(high))

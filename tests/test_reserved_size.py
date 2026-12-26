import pytest

from deckkit.drawables import DrawableRectangle, DrawableText
from deckkit.geometry import RelativePoint
from deckkit.units import pt
from deckkit.variables import Variable
from deckkit.views import HStack, Rectangle, SlideNumber, Text


def box(width, height):
    return Rectangle().frame(width=pt(width), height=pt(height))


@pytest.mark.parametrize(
    "axes, width, height",
    [("both", 60, 70), ("width", 60, 20), ("height", 10, 70)],
)
def test_reservation_uses_independent_maxima_and_places_only_content(
    compiler, axes, width, height
):
    view = box(10, 20).reserve_size(
        box(60, 5), box(5, 70), axes=axes, alignment=RelativePoint.bottom_right
    )
    result = compiler.compile_view(view)
    bounds = result.drawable.children[0].bounds
    assert (bounds.width, bounds.height) == (pt(width), pt(height))
    (rect,) = [d for d in result.drawable.walk() if isinstance(d, DrawableRectangle)]
    assert (rect.bounds.x, rect.bounds.y) == (pt(width - 10), pt(height - 20))
    assert len(result.expanded_tree.children) == 1
    assert (
        compiler.compile_view(box(width, height).reserve_size(box(1, 1)))
        .drawable.children[0]
        .bounds
        == bounds
    )


def test_reference_wraps_with_the_same_proposal_and_typography(compiler):
    reference = "This is a long sentence that will wrap over several lines"

    def measure(view):
        return (
            compiler.compile_view(view.font(size=pt(18)).frame(width=pt(105)))
            .drawable.children[0]
            .bounds
        )

    assert measure(Text("short").reserve_size(reference)) == measure(Text(reference))
    assert measure(Text("short")).height < measure(Text(reference)).height


def test_references_read_deferred_values_without_advancing_variables(compiler):
    value = Variable(initial=10)
    reference = value.set(12, key="other").anchor(SlideNumber().key("number"))
    view = value.view().key("number").reserve_size(reference.font(size=pt(55)))
    result = compiler.compile_view(view, slide_number=1234)
    (text,) = [d for d in result.drawable.walk() if isinstance(d, DrawableText)]
    assert text.text == "10"
    expected = compiler.compile_view(Text("1234").font(size=pt(55)))
    assert (
        result.drawable.children[0].bounds.width
        == expected.drawable.children[0].bounds.width
    )


def test_only_primary_guide_is_forwarded(compiler):
    view = HStack(
        Text("a").reserve_size(
            Text("other").font(size=pt(70)), alignment=RelativePoint.bottom
        ),
        Text("b"),
        alignment="first_baseline",
    )
    a, b = (
        d
        for d in compiler.compile_view(view).drawable.walk()
        if isinstance(d, DrawableText)
    )
    assert a.bounds.y > pt(0)
    assert a.bounds.y.points == pytest.approx(b.bounds.y.points)


def test_invalid_size_reservations():
    with pytest.raises(ValueError, match="reference"):
        Text("x").reserve_size()
    with pytest.raises(ValueError, match="axes"):
        Text("x").reserve_size("a", axes="bogus")
    with pytest.raises(TypeError, match="RelativePoint"):
        Text("x").reserve_size("a", alignment="left")
    with pytest.raises(TypeError, match="string or a View"):
        Text("x").reserve_size(5)


@pytest.mark.parametrize(
    ("axes", "expected"),
    [("width", "ok"), ("height", "fallback"), ("both", "fallback")],
)
def test_only_reserved_axes_contribute_reference_overflow(compiler, axes, expected):
    from deckkit.views import ViewThatFits

    reference = Text("reference").frame(height=pt(1))
    choice = ViewThatFits(Text("ok").reserve_size(reference, axes=axes), "fallback")
    assert [
        d.text
        for d in compiler.compile_view(choice).drawable.walk()
        if isinstance(d, DrawableText)
    ] == [expected]

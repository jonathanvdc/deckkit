import pytest

from deckkit.annotations import (
    Anchor,
    Annotated,
    Connector,
    Label,
    PathAnchor,
    Polyline,
)
from deckkit.drawables import DrawableText
from deckkit.geometry import Point, RelativePoint
from deckkit.units import pt
from deckkit.views import HStack, Rectangle


def point(x, y):
    return Point(pt(x), pt(y))


def boxes():
    return HStack(
        Rectangle().frame(width=pt(40), height=pt(30)).key("a"),
        Rectangle().frame(width=pt(40), height=pt(30)).key("b"),
        spacing=pt(120),
    )


def loop(**kwargs):
    return Connector(
        Anchor("a", RelativePoint.bottom),
        Anchor("b", RelativePoint.bottom),
        route=Polyline(point(20, 90), point(180, 90)),
        key="loop",
        **kwargs,
    )


def label_bounds(compiled, text="Tag"):
    return next(
        d.bounds
        for d in compiled.drawable.walk()
        if isinstance(d, DrawableText) and d.text == text
    )


@pytest.mark.parametrize("visible", [True, False])
def test_path_anchor_uses_the_actual_route_even_when_defined_later(compiler, visible):
    view = Annotated(boxes(), Label(PathAnchor("loop"), "Tag"), loop(visible=visible))
    bounds = label_bounds(compiler.compile_view(view))
    assert bounds.x + bounds.width / 2 == pt(100)
    assert bounds.y + bounds.height / 2 == pt(90)


def test_path_anchor_resolves_nested_coordinates_and_integer_keys(compiler):
    inner = Annotated(boxes(), Connector("a", "b", key=0, gap=pt(10))).padding(pt(12))
    view = Annotated(inner, Label(PathAnchor(0, at=0.25), "Tag"))
    bounds = label_bounds(compiler.compile_view(view))
    assert bounds.x + bounds.width / 2 == pt(87)
    assert bounds.y + bounds.height / 2 == pt(27)


def test_invalid_path_anchor(compiler):
    with pytest.raises(ValueError, match="path geometry"):
        compiler.compile_view(Annotated(boxes(), Label(PathAnchor("a"), "Tag")))
    with pytest.raises(ValueError, match="fraction"):
        PathAnchor("loop", at=1.1)


def test_two_labels_can_follow_different_legs(compiler):
    view = Annotated(
        boxes(),
        loop(),
        Label(PathAnchor("loop", segment="longest", at=pt(40)), "First"),
        Label(PathAnchor("loop", segment=-1, at=pt(-10)), "Last"),
    )
    compiled = compiler.compile_view(view)
    for name, x, y in (("First", 60, 90), ("Last", 180, 40)):
        bounds = label_bounds(compiled, name)
        assert bounds.x + bounds.width / 2 == pt(x)
        assert bounds.y + bounds.height / 2 == pt(y)

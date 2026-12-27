"""Projected comparison brackets share ordinary connector semantics."""

import pytest

from deckkit.annotations import (
    Annotated,
    BesidePath,
    Bracket,
    Connector,
    Endpoint,
    Label,
    PathAnchor,
    RoutingContext,
)
from deckkit.drawables import DrawableConnector, DrawableText
from deckkit.geometry import Bounds, Point, RelativePoint
from deckkit.units import matches, pt
from deckkit.views import HStack, Rectangle


def _point(x, y):
    return Point(pt(x), pt(y))


def _endpoint(x, y, position=None):
    box = Bounds(pt(x - 10), pt(y - 20), pt(20), pt(40))
    return Endpoint(box.center, box, position)


def _measure(a, b, gap=0):
    return RoutingContext(a, b, pt(gap), Bounds(pt(0), pt(0), pt(300), pt(300)))


@pytest.mark.parametrize(
    "side,expected",
    [
        ("top", [(60, 30), (60, 22), (150, 22), (150, 30)]),
        ("bottom", [(60, 150), (60, 158), (150, 158), (150, 150)]),
        ("left", [(50, 50), (42, 50), (42, 130), (50, 130)]),
        ("right", [(160, 50), (168, 50), (168, 130), (160, 130)]),
    ],
)
def test_equal_tips_on_staggered_views_and_reversed_anchors(side, expected):
    a, b = _endpoint(60, 50), _endpoint(150, 130)
    result = Bracket(side).route(_measure(a, b))
    assert result.points == tuple(_point(x, y) for x, y in expected)
    assert Bracket(side).route(_measure(b, a)).points == result.points[::-1]


def test_explicit_bracket_tips_use_selected_coordinates():
    a, b = (
        _endpoint(60, 50, RelativePoint.center),
        _endpoint(150, 130, RelativePoint.center),
    )
    assert Bracket("top", pt(12)).route(_measure(a, b)).points == (
        _point(60, 50),
        _point(60, 38),
        _point(150, 38),
        _point(150, 50),
    )


@pytest.mark.parametrize("reveal", [True, False])
def test_bracket_gap_preserves_tips_and_caption_follows_both_ends(compiler, reveal):
    view = HStack(
        Rectangle().frame(width=pt(60), height=pt(40)).key("left"),
        Rectangle()
        .frame(width=pt(80), height=pt(80))
        .hidden(when=not reveal)
        .key("right"),
        spacing=pt(100),
    )
    diagram = Annotated(
        view,
        Connector(
            "left",
            "right",
            route=Bracket(depth=pt(7)),
            gap=pt(16),
            end_marker="none",
            key="comparison",
        ),
        Label(
            PathAnchor("comparison", segment=1),
            "Times",
            placement=BesidePath("above", gap=pt(5)),
        ),
    )
    scene = compiler.compile_view(diagram, inspect=True)
    paths = [n for n in scene.drawable.walk() if isinstance(n, DrawableConnector)]
    titles = [n for n in scene.drawable.walk() if isinstance(n, DrawableText)]
    assert len(titles) == len(paths) == int(reveal)
    if reveal:
        path = paths[0]
        start, p, q, end = path.points
        assert p.y == q.y == start.y - pt(7) == end.y - pt(7)
        top = min(scene.layout.find(key=k).bounds.y for k in ("left", "right"))
        assert start.y == end.y == top - pt(16)
        comparison = scene.layout.find(key="comparison")
        for part in ("start", "end"):
            assert comparison.anchor(part).bounds.center.y == top
        assert titles[0].bounds.center.x == (p.x + q.x) / 2
        assert matches(titles[0].bounds.y + titles[0].bounds.height, p.y - pt(5))


def test_bracket_validation():
    with pytest.raises(ValueError, match="positive"):
        Bracket(depth=pt(0))
    with pytest.raises(TypeError, match="Length"):
        Bracket(depth=4)
    with pytest.raises(ValueError, match="bracket side"):
        Bracket("above")
    with pytest.raises(ValueError, match="distinct x"):
        Bracket().route(_measure(_endpoint(20, 10), _endpoint(20, 50)))


def test_inline_caption_brackets_one_measured_region_with_a_gap(compiler):
    from deckkit.annotations import Anchor, InlinePath

    panel = Rectangle().frame(width=pt(240), height=pt(120)).key("panel")
    diagram = Annotated(
        panel,
        Connector(
            Anchor("panel", RelativePoint.top_left, offset_x=pt(12), offset_y=pt(40)),
            Anchor("panel", RelativePoint.top_right, offset_x=pt(-12), offset_y=pt(40)),
            route=Bracket("top", depth=pt(10)),
            key="span",
            end_marker="none",
        ),
        Label(
            PathAnchor("span", segment=1), "First", placement=InlinePath(padding=pt(5))
        ),
    )
    scene = compiler.compile_view(diagram, inspect=True)
    (connector,) = [
        n for n in scene.drawable.walk() if isinstance(n, DrawableConnector)
    ]
    (caption,) = [n for n in scene.drawable.walk() if isinstance(n, DrawableText)]
    whole = scene.layout.find(key="span").path
    assert whole.points == (
        _point(12, 40),
        _point(12, 30),
        _point(228, 30),
        _point(228, 40),
    )
    assert caption.bounds.center == whole.sample(0.5, segment=1).point
    left, right = connector.fragments()
    assert len(left.points) == len(right.points) == 3
    assert matches(left.points[-1].x, caption.bounds.x - pt(5))
    assert matches(right.points[0].x, caption.bounds.x + caption.bounds.width + pt(5))

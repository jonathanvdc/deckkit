from xml.etree import ElementTree as ET

import pytest

from deckkit import CompiledDeck
from deckkit.annotations import Anchor, Annotated, Connector, Polyline
from deckkit.backends import pptx, svg
from deckkit.canvas import Stroke
from deckkit.drawables import DrawableConnector
from deckkit.geometry import Point, RelativePoint
from deckkit.units import pt
from deckkit.views import HStack, Rectangle


def point(x, y):
    return Point(pt(x), pt(y))


def boxes(spacing=40):
    return HStack(
        Rectangle().frame(width=pt(40), height=pt(20)).key("a"),
        Rectangle().frame(width=pt(40), height=pt(20)).key("b"),
        spacing=pt(spacing),
    )


def connector(compiled):
    (node,) = (d for d in compiled.drawable.walk() if isinstance(d, DrawableConnector))
    return node


def test_polyline_expands_bounds_and_exports_one_open_path(compiler, tmp_path):
    from pptx import Presentation
    from pptx.util import Pt

    compiled = compiler.compile_view(
        Annotated(
            boxes(),
            Connector(
                Anchor("b", RelativePoint.top),
                Anchor("a", RelativePoint.top),
                route=Polyline(point(100, -15), point(20, -10)),
                start_cap="arrow",
                stroke=Stroke(width=pt(3), line_join="round"),
            ),
        )
    )
    node = connector(compiled)
    assert node.points == (point(100, 15), point(100, 0), point(20, 5), point(20, 15))
    assert node.bounds.width == pt(80)
    assert node.bounds.height == pt(15)
    assert compiled.drawable.children[0].bounds.height == pt(35)
    markup = ET.fromstring(svg.render(compiled.drawable))
    (path,) = markup.findall(".//{*}polyline")
    assert path.get("points") == "100.0,15.0 100.0,0.0 20.0,5.0 20.0,15.0"
    assert path.get("fill") == "none"
    assert path.get("stroke-linejoin") == "round"
    assert path.get("marker-start") and path.get("marker-end")

    target = tmp_path / "route.pptx"
    pptx.render(CompiledDeck.from_views(compiled), target)
    shapes = Presentation(target).slides[0].shapes
    assert len(shapes) == 3
    shape = shapes[-1]
    assert shape.left == Pt(20)
    assert shape.line.width == Pt(3)
    assert shape.element.xpath(".//a:path/a:lnTo/a:pt/@y") == [
        str(Pt(y)) for y in (0, 5, 15)
    ]
    assert not shape.element.xpath(".//a:close")
    assert shape.element.xpath(".//a:headEnd/@type") == ["triangle"]
    assert shape.element.xpath(".//a:tailEnd/@type") == ["triangle"]


def test_invalid_routes():
    with pytest.raises(ValueError, match="waypoint"):
        Polyline()
    with pytest.raises(TypeError, match="Point"):
        Polyline((0, 0))
    with pytest.raises(ValueError, match="route"):
        Connector(Anchor("a"), Anchor("b"), route="curved")


def test_keys_attach_to_facing_boundaries_and_explicit_centers_stay_fixed(compiler):
    def points(start, end):
        return connector(
            compiler.compile_view(Annotated(boxes(), Connector(start, end, gap=pt(3))))
        ).points

    assert points("b", "a") == (point(77, 10), point(43, 10))
    assert points(Anchor("a"), "b") == (point(23, 10), point(77, 10))
    assert points("a", Anchor("b", RelativePoint.left, offset_x=pt(5))) == (
        point(43, 10),
        point(82, 10),
    )


def test_diagonal_boundary_and_gap_follow_the_adjacent_segments(compiler):
    link = Connector("a", "b", route=Polyline(point(60, 40)), gap=pt(5))
    path = connector(compiler.compile_view(Annotated(boxes(), link)))
    # The diagonal exits through the bottom, not the nearest side's midpoint.
    assert path.start.y == path.end.y == pt(23)
    assert path.start.x.points == pytest.approx(20 + 40 / 3 + 4)
    assert path.end.x.points == pytest.approx(100 - 40 / 3 - 4)


@pytest.mark.parametrize(
    "start,end,spacing,gap",
    [
        ("a", "a", 40, 0),
        ("a", "b", 0, 0),
        ("a", "b", 10, 20),
        ("a", Anchor("a", RelativePoint(0.75, 0.5)), 40, 0),
    ],
)
def test_exhausted_segments_do_not_reverse(compiler, start, end, spacing, gap):
    link = Connector(start, end, gap=pt(gap))
    path = connector(compiler.compile_view(Annotated(boxes(spacing), link)))
    assert path.start == path.end
    assert path.end_cap == "none"


def test_invalid_gap():
    with pytest.raises(ValueError, match="gap"):
        Connector("a", "b", gap=pt(-1))
    with pytest.raises(TypeError, match="Length"):
        Connector("a", "b", gap=1)

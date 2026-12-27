"""Shared routes use only endpoint and container geometry, including hidden slots."""

import pytest

from deckkit.annotations import Channel, Endpoint, OuterChannel, RoutingContext
from deckkit.geometry import Bounds, Point
from deckkit.graphs import Edge, ExplicitLayout, Graph
from deckkit.units import pt
from deckkit.views import Rectangle


def point(x, y):
    return Point(pt(x), pt(y))


def request(a, b, gap=0):
    def endpoint(x, y):
        bounds = Bounds(pt(x - 10), pt(y - 10), pt(20), pt(20))
        return Endpoint(bounds.center, bounds, None)

    return RoutingContext(
        endpoint(*a), endpoint(*b), pt(gap), Bounds(pt(2), pt(3), pt(220), pt(230))
    )


def test_staggered_and_reversed_pairs_take_the_same_open_strip():
    links = (request((30, 20), (130, 170)), request((100, 130), (70, 40), 4))
    first, second = Channel("bus", "horizontal").route_group(links)
    assert first.points == (
        point(30, 30),
        point(30, 85),
        point(130, 85),
        point(130, 160),
    )
    assert second.points == (
        point(100, 120),
        point(100, 85),
        point(70, 85),
        point(70, 50),
    )
    a, b = Channel("bus", "horizontal", pt(8)).route_group(links)
    assert a.points[1].y == pt(81)
    assert b.points[1].y == pt(89)


def test_straight_passage_does_not_add_redundant_vertices():
    link = request((30, 20), (120, 20))
    assert Channel("vertical", "vertical").route(link).points == (
        point(40, 20),
        point(110, 20),
    )


@pytest.mark.parametrize(
    "side,position,outer",
    [("top", -7, -12), ("bottom", 243, 248), ("left", -8, -13), ("right", 232, 237)],
)
def test_outer_lanes_start_at_container_plus_clearance_and_gap(side, position, outer):
    links = (request((40, 40), (110, 120), 2), request((60, 50), (120, 150), 1))
    a, b = OuterChannel("feedback", side, clearance=pt(8), spacing=pt(5)).route_group(
        links
    )
    axis = "y" if side in ("top", "bottom") else "x"
    for path, coordinate in ((a, position), (b, outer)):
        assert len(path.points) == 4
        assert all(getattr(p, axis) == pt(coordinate) for p in path.points[1:-1])


def test_tight_return_avoids_the_whole_group_even_for_different_heights():
    links = (request((40, 40), (110, 120), 2), request((60, 50), (120, 150), 1))
    paths = OuterChannel(
        "feedback", "bottom", clearance=pt(8), around="endpoints"
    ).route_group(links)
    assert [p.points[1].y for p in paths] == [pt(169)] * 2


def test_ports_share_a_vertical_channel_in_a_graph(compiler):
    policy = Channel("inputs", "vertical", spacing=pt(12))
    graph = Graph(
        {key: Rectangle().frame(width=pt(20), height=pt(20)) for key in "abc"},
        [
            Edge("a", "c", key="one", route=policy, visible=False),
            Edge("b", "c", key="two", route=policy, gap=pt(5)),
        ],
        layout=ExplicitLayout(
            {"a": point(20, 20), "b": point(30, 120), "c": point(160, 80)}
        ),
    )
    layout = compiler.compile_view(graph, inspect=True).layout
    first = layout.find(key="one").path
    second = layout.find(key="two").path
    assert second.points[1].x - first.points[1].x == pt(12)
    assert second.points[0].x - layout.find(key="b").bounds.center.x == pt(15)


def test_impossible_channel_does_not_silently_double_back():
    links = (request((20, 20), (120, 60)), request((120, 70), (20, 120)))
    with pytest.raises(ValueError, match="No common horizontal"):
        Channel("row", "horizontal").route_group(links)
    with pytest.raises(ValueError, match="No common vertical"):
        Channel("wide", "vertical", pt(80)).route_group(links)
    with pytest.raises(ValueError, match="distinct entry"):
        OuterChannel("loop", "right").route(request((20, 30), (120, 30)))
    with pytest.raises(ValueError, match="positive"):
        OuterChannel("loop", "top", pt(0))
    with pytest.raises(ValueError, match="nonnegative"):
        Channel("bus", "vertical", pt(-1))

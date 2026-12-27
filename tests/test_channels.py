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
    with pytest.raises(
        ValueError, match="distinct entry and exit y coordinates on connector 1"
    ):
        OuterChannel("loop", "right").route(request((20, 30), (120, 30)))
    with pytest.raises(ValueError, match="positive"):
        OuterChannel("loop", "top", pt(0))
    with pytest.raises(ValueError, match="nonnegative"):
        Channel("bus", "vertical", pt(-1))


def test_channel_does_not_cut_through_either_endpoint():
    from dataclasses import replace

    from deckkit.geometry import RelativePoint

    link = request((10, 10), (130, 15), 2)
    with pytest.raises(ValueError, match="out.*cross an endpoint"):
        OuterChannel("out", "right").route(link)
    # Running along another edge of the box is tangent, not penetration.
    OuterChannel("out", "right").route(request((10, 10), (130, 20), 2))
    channel = Channel("in", "vertical")
    wrong = Endpoint(point(0, 10), link.start.bounds, RelativePoint.left)
    with pytest.raises(ValueError, match="in.*cross an endpoint"):
        channel.route(replace(link, start=wrong))
    fixed = Endpoint(point(8, 8), link.start.bounds, RelativePoint.center)
    assert channel.route(replace(link, start=fixed)).points[0] == fixed.point


@pytest.mark.parametrize("y", [100, 100.2])
def test_channel_degeneracy_is_translation_invariant(y):
    pair = request((10, y), (40, y + 24.1), 2)
    with pytest.raises(ValueError, match="common horizontal"):
        Channel("x", "horizontal", pt(0.1)).route_group((pair, pair))
    near = request((10, y), (120, y + 1e-14))
    with pytest.raises(ValueError, match="distinct entry"):
        OuterChannel("loop", "left").route(near)
    assert len(Channel("v", "vertical").route(near).points) == 2


@pytest.mark.parametrize("reverse", [True, False])
def test_returns_may_connect_an_enclosed_member_to_its_container(reverse):
    from deckkit.geometry import RelativePoint

    outer = Bounds(pt(0), pt(0), pt(50), pt(60))
    inner = Bounds(pt(5), pt(5), pt(40), pt(20))
    ports = [
        Endpoint(b.point_at(RelativePoint.right), b, RelativePoint.right)
        for b in [outer, inner]
    ]
    a, b = reversed(ports) if reverse else ports
    path = OuterChannel("retry", "right").route(RoutingContext(a, b, pt(0), outer))
    assert path.points == (
        a.point,
        Point(pt(62), a.point.y),
        Point(pt(62), b.point.y),
        b.point,
    )


@pytest.mark.parametrize("y", [0, 10, 50])
def test_flush_enclosures_are_insensitive_to_rounding_but_not_protrusion(y):
    from deckkit.geometry import RelativePoint

    def route(bottom):
        outer = Bounds(pt(0), pt(y), pt(50), pt(30.3))
        inner = Bounds(pt(5), pt(y + 10.1), pt(40), pt(bottom))
        a, b = [
            Endpoint(box.point_at(RelativePoint.right), box, RelativePoint.right)
            for box in (outer, inner)
        ]
        return OuterChannel("retry", "right").route(RoutingContext(a, b, pt(0), outer))

    assert route(20.2).length > pt(0)
    with pytest.raises(ValueError, match="cross an endpoint"):
        route(20.3)

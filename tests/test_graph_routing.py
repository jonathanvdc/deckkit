"""Automatic routes on measured endpoint geometry."""

import pytest

from deckkit.drawables import DrawableConnector
from deckkit.geometry import Point
from deckkit.graphs import Edge, ExplicitLayout, Graph, NodeGroup, Port
from deckkit.units import pt
from deckkit.views import Rectangle


def point(x, y):
    return Point(pt(x), pt(y))


def box():
    return Rectangle().frame(width=pt(20), height=pt(20))


def paths(compiler, graph):
    scene = compiler.compile_view(graph)
    return [d.points for d in scene.drawable.walk() if isinstance(d, DrawableConnector)]


@pytest.mark.parametrize("vertical", [False, True])
@pytest.mark.parametrize("reverse", [False, True])
def test_lanes_do_not_extrapolate_past_offset_ports(compiler, vertical, reverse):
    a, b = (
        (
            Port("a", side="bottom", offset_y=pt(11.99999)),
            Port("b", side="top", offset_y=pt(-8)),
        )
        if vertical
        else (
            Port("a", side="right", offset_x=pt(11.99999)),
            Port("b", side="left", offset_x=pt(-8)),
        )
    )
    graph = Graph(
        {"a": box(), "b": box()},
        [Edge(b, a) if reverse else Edge(a, b) for _ in range(2)],
        layout=ExplicitLayout(
            {"a": point(50, 50), "b": point(60, 90) if vertical else point(90, 60)}
        ),
    )
    lanes = paths(compiler, graph)
    assert all(
        pt(0) < p.x < pt(140) and pt(0) < p.y < pt(140) for path in lanes for p in path
    )


@pytest.mark.parametrize("reverse", [False, True])
def test_feedback_clears_a_reserved_member_outside_the_visible_enclosure(
    compiler, reverse
):
    group = NodeGroup(
        {"a": box(), "b": box().hidden()}, padding=pt(5), enclosure="visible"
    )
    start, end = Port("g", "b", side="right"), Port("g", side="top")
    edge = Edge(end, start, visible=True) if reverse else Edge(start, end, visible=True)
    graph = Graph({"g": group}, [edge], layout=ExplicitLayout({"g": point(140, 70)}))
    (path,) = paths(compiler, graph)
    a, b = path[::-1][:2] if reverse else path[:2]
    assert b.x > a.x and b.y == a.y


@pytest.mark.parametrize("horizontal", [True, False])
@pytest.mark.parametrize("gap", [4, 13, 14, 15, 40])
def test_short_facing_lanes_do_not_share_a_stub_or_backtrack(compiler, horizontal, gap):
    a = Port("a", side="right" if horizontal else "bottom")
    b = Port("b", side="left" if horizontal else "top")
    center = point(70 + gap, 50) if horizontal else point(50, 70 + gap)
    graph = Graph(
        {"a": box(), "b": box()},
        [Edge(a, b), Edge(a, b)],
        layout=ExplicitLayout({"a": point(50, 50), "b": center}),
    )
    first, second = paths(compiler, graph)
    assert first != second
    for path in (first, second):
        along = [p.x if horizontal else p.y for p in path]
        assert all(a < b for a, b in zip(along, along[1:]))


def test_equivalent_side_and_offset_ports_receive_distinct_lanes(compiler):
    from deckkit.graphs import Side

    graph = Graph(
        {"a": box(), "b": box()},
        [
            Edge(Port("a", side="right", offset_y=pt(5)), "b"),
            Edge(Port("a", attachment=Side("right", at=0.75)), "b"),
        ],
        layout=ExplicitLayout({"a": point(50, 50), "b": point(150, 50)}),
    )
    first, second = paths(compiler, graph)
    assert first[0] == second[0] == point(60, 55)
    assert first != second


@pytest.mark.parametrize("x", [52, 75])
def test_unusable_self_loop_guides_fall_back_to_an_exterior_route(compiler, x):
    from deckkit.graphs import GraphLayoutResult

    class Guided:
        def layout(self, context):
            return GraphLayoutResult({"a": point(50, 50)}, {"loop": (point(x, 50),)})

    graph = Graph({"a": box()}, [Edge("a", "a", key="loop")], layout=Guided())
    (path,) = paths(compiler, graph)
    assert len(path) >= 4
    assert path[0] != path[-1]


@pytest.mark.parametrize("gap", [1, 7, 12, 16, 18, 24, 30])
@pytest.mark.parametrize("count", [1, 2, 3, 4])
def test_feedback_fits_inside_tight_neighbors(compiler, gap, count):
    centers = {
        "a": point(100, 100),
        "b": point(120 + gap, 100),
        "c": point(100, 80 - gap),
        "d": point(80 - gap, 100),
    }
    graph = Graph(
        {key: box() for key in centers},
        [Edge("a", "a") for _ in range(count)],
        layout=ExplicitLayout(centers),
    )
    loops = paths(compiler, graph)
    radii = [
        max(max(abs(p.x.points - 100), abs(p.y.points - 100)) for p in path)
        for path in loops
    ]
    assert radii == sorted(set(radii))
    assert len(set(loops)) == count
    for path in loops:
        assert len(path) >= 4
        assert all(
            pt(90 - gap) < p.x < pt(110 + gap) and pt(90 - gap) < p.y < pt(110 + gap)
            for p in path
        )


@pytest.mark.parametrize("side", ["top", "bottom", "left", "right"])
@pytest.mark.parametrize("member", [True, False])
def test_coincident_fixed_exits_take_a_local_turn_without_retracing(
    compiler, side, member
):
    group = NodeGroup({"m": box()}, padding=pt(5))
    a, b = Port("g", "m" if member else None, side=side), Port("g", side=side)
    graph = Graph(
        {"g": group}, [Edge(a, b)], layout=ExplicitLayout({"g": point(100, 100)})
    )
    ((start, p, q, end),) = paths(compiler, graph)
    if side in ("left", "right"):
        assert p.x == q.x and p.y < start.y < q.y
    else:
        assert p.y == q.y and p.x < start.x < q.x
    assert (start == end) != member


@pytest.mark.parametrize("gap,clearance", [(12, 6), (0, 18), (8, 10)])
def test_parallel_loops_share_a_planning_envelope_but_trim_individual_gaps(
    compiler, gap, clearance
):
    from deckkit.graphs import Automatic

    graph = Graph(
        {"a": box()},
        [Edge("a", "a", gap=pt(gap), route=Automatic(pt(clearance))), Edge("a", "a")],
        layout=ExplicitLayout({"a": point(50, 50)}),
    )
    first, second = paths(compiler, graph)
    assert max(p.x for p in first) < max(p.x for p in second)
    assert first[0].x == pt(60 + gap)
    assert second[0].x == pt(60)


@pytest.mark.parametrize("dy", [0, 1, 47.2])
def test_roundoff_in_offset_ports_does_not_change_lanes_after_translation(compiler, dy):
    from deckkit.graphs import Side

    graph = Graph(
        {k: Rectangle().frame(width=pt(20), height=pt(18)) for k in "ab"},
        [
            Edge(Port("a", side="right", offset_y=pt(-7.2)), "b"),
            Edge(Port("a", attachment=Side("right", at=0.1)), "b"),
        ],
        layout=ExplicitLayout({"a": point(10, 9 + dy), "b": point(110, 9 + dy)}),
    )
    first, second = paths(compiler, graph)
    assert first[0].y.points == pytest.approx(second[0].y.points)
    assert len(first) > 2 and len(second) > 2
    assert first[2].y < second[2].y

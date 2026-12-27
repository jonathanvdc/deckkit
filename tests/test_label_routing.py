"""Let measured labels reserve space before planning automatic paths."""

import pytest

from deckkit.annotations import (
    Anchor,
    Annotated,
    Beside,
    Connector,
    Label,
    PathAnchor,
)
from deckkit.geometry import Point, RelativePoint
from deckkit.graphs import Automatic, Edge, ExplicitLayout, Graph
from deckkit.inspection import no_overlap
from deckkit.units import pt
from deckkit.views import HStack, Rectangle


def box(size=20):
    return Rectangle().frame(width=pt(size), height=pt(size))


def diagram(avoid, visible=True, *, automatic=False):
    tag = Label(
        Anchor("a", offset_x=pt(80)) if not automatic else Anchor("a"),
        box(26),
        key="tag",
        visible=visible,
        placement=Beside("right", gap=pt(57)) if automatic else None,
    )
    return Graph(
        {"a": box(), "b": box()},
        [Edge("a", "b", key="edge", gap=pt(2), route=Automatic(avoid_labels=avoid))],
        layout=ExplicitLayout({"a": Point(pt(0), pt(0)), "b": Point(pt(160), pt(0))}),
        annotations=[Label(PathAnchor("edge"), box(5), key="on-path"), tag],
    )


@pytest.mark.parametrize("automatic", [False, True])
def test_graph_can_route_around_independent_labels_before_placing_its_own(
    compiler, automatic
):
    def draw(avoid, visible=True):
        return compiler.compile_view(
            diagram(avoid, visible, automatic=automatic), inspect=True
        ).inspect()

    straight = draw(False)
    scene = draw(True)
    link = scene.layout.find(key="edge")
    assert len(straight.layout.find(key="edge").path.points) == 2
    assert len(link.path.points) > 2
    assert not scene.check(no_overlap("edge", "tag"))
    assert scene.layout.find(key="on-path").bounds.center == link.path.sample(0.5).point
    hidden = draw(True, False)
    assert hidden.layout.find(key="edge").path == link.path


def test_ordinary_connector_can_take_a_label_detour_and_ignore_internal_captions(
    compiler,
):
    view = Annotated(
        HStack(box().key("a"), box().key("b"), spacing=pt(120)),
        Connector("a", "b", key="link", route=Automatic(avoid_labels=True)),
        Label(Anchor("a"), box(8)),
        Label(Anchor("b", RelativePoint.left, offset_x=pt(-50)), box(10), key="label"),
    )
    scene = compiler.compile_view(view, inspect=True).inspect()
    assert not scene.check(no_overlap("link", "label"))
    assert len(scene.layout.find(key="link").path.points) > 2
    with pytest.raises(TypeError, match="avoid_labels"):
        Automatic(avoid_labels=1)


@pytest.mark.parametrize("reverse", [True, False])
def test_feedback_must_avoid_labels_between_a_member_and_its_enclosure(
    compiler, reverse
):
    from deckkit.graphs import NodeGroup, Port

    member = Port("g", "m", side="right")
    enclosure = Port("g", side="top")
    endpoints = (member, enclosure) if not reverse else (enclosure, member)
    graph = Graph(
        {"g": NodeGroup({"m": box()}, background=Rectangle(), padding=pt(50))},
        [Edge(*endpoints, key="link", route=Automatic(avoid_labels=True))],
        layout=ExplicitLayout({"g": Point(pt(100), pt(100))}),
        annotations=[Label(Anchor("g", offset_x=pt(30)), box(10), key="tag")],
    )
    scene = compiler.compile_view(graph, inspect=True).inspect()
    assert not scene.check(no_overlap("link", "tag"))


def test_label_in_an_empty_corner_of_a_rotated_node_is_an_obstacle(compiler):
    view = Annotated(
        HStack(
            Rectangle().frame(width=pt(40), height=pt(10)).key("a").rotation(45),
            box().key("b"),
            spacing=pt(120),
        ),
        Connector("a", "b", key="link", route=Automatic(avoid_labels=True)),
        Label(Anchor("a", offset_x=pt(14)), box(4), key="tag"),
    )
    scene = compiler.compile_view(view, inspect=True).inspect()
    assert not scene.check(no_overlap("link", "tag"))


def test_flush_internal_caption_does_not_block_the_route_origin(compiler):
    view = Annotated(
        HStack(box(32), box(24.8).key("a"), box().key("b"), spacing=pt(20)),
        Connector("a", "b", key="link", route=Automatic(avoid_labels=True)),
        Label(Anchor("a"), box(24.8)),
    )
    layout = compiler.compile_view(view, inspect=True).layout
    assert len(layout.find(key="link").path.points) == 2


@pytest.mark.parametrize("offset", [0, 50])
def test_unrelated_labels_leave_connectors_with_explicit_offset_anchors_unchanged(
    compiler, offset
):
    link = Connector(
        Anchor("a", RelativePoint.right, offset_x=pt(-6)),
        Anchor("b", RelativePoint.left),
        key="link",
        route=Automatic(avoid_labels=True),
    )
    content = HStack(box().key("a"), box().key("b"), spacing=pt(20))
    tag = Label(Anchor("a", offset_y=pt(offset)), box(4))
    layout = compiler.compile_view(Annotated(content, link, tag), inspect=True).layout
    path = layout.find(key="link").path
    assert len(path.points) == 2 and path.length == pt(26)


@pytest.mark.parametrize("hidden", [False, True])
def test_nested_labels_still_reserve_their_transformed_box(compiler, hidden):
    row = HStack(box().key("a"), box().key("b"), spacing=pt(160))
    tag = Label(Anchor("a", offset_x=pt(90)), box(24), visible=not hidden, key="tag")
    content = Annotated(row, tag).padding(pt(32))
    link = Connector("a", "b", key="link", route=Automatic(avoid_labels=True))
    scene = compiler.compile_view(Annotated(content, link), inspect=True).inspect()
    assert not scene.check(no_overlap("link", "tag", include_hidden=True))
    assert len(scene.layout.find(key="link").path.points) > 2


def test_obstructed_layer_guides_fall_back_to_distinct_parallel_lanes(compiler):
    from deckkit.graphs import LayeredLayout, Port

    graph = Graph(
        {key: box() for key in "abc"},
        [
            Edge("a", "b"),
            Edge("b", "c"),
            *(
                Edge("a", "c", key=k, route=Automatic(avoid_labels=True))
                for k in ("one", "two")
            ),
        ],
        layout=LayeredLayout(),
        annotations=[
            Label(
                Port("b"),
                Rectangle().frame(width=pt(36), height=pt(24)),
                key="tag",
                placement=Beside("right", gap=pt(12)),
            )
        ],
    )
    scene = compiler.compile_view(graph, inspect=True).inspect()
    assert not scene.check(no_overlap("one", "tag"), no_overlap("two", "tag"))
    assert scene.layout.find(key="one").path != scene.layout.find(key="two").path


def test_obstructed_self_loop_guides_fall_back_to_an_outer_track(compiler):
    from deckkit.graphs import GraphLayoutResult

    class GuidedLoop:
        def layout(self, context):
            return GraphLayoutResult(
                {"node": Point(pt(50), pt(50))},
                {
                    "loop": [
                        Point(pt(x), pt(y)) for x, y in ((90, 50), (90, 10), (50, 10))
                    ]
                },
            )

    graph = Graph(
        {"node": box()},
        [Edge("node", "node", key="loop", route=Automatic(avoid_labels=True))],
        layout=GuidedLoop(),
        annotations=[Label(Anchor("node", offset_x=pt(40)), box(10), key="tag")],
    )
    scene = compiler.compile_view(graph, inspect=True).inspect()
    assert not scene.check(no_overlap("loop", "tag"))
    assert scene.layout.find(key="loop").path.length > pt(30)


@pytest.mark.parametrize("offset", [-1, -2, -6])
def test_inset_explicit_anchor_can_leave_its_own_node_before_detouring(
    compiler, offset
):
    view = Annotated(
        HStack(box().key("a"), box().key("b"), spacing=pt(100)),
        Connector(
            Anchor("a", RelativePoint.right, offset_x=pt(offset)),
            Anchor("b", RelativePoint.left),
            key="link",
            route=Automatic(avoid_labels=True),
        ),
        Label(Anchor("a", offset_x=pt(60)), box(10), key="tag"),
    )
    scene = compiler.compile_view(view, inspect=True).inspect()
    assert not scene.check(no_overlap("link", "tag"))
    assert scene.layout.find(key="link").path.points[0].x == pt(20 + offset)


@pytest.mark.parametrize("reverse", [False, True])
@pytest.mark.parametrize("indirect", [False, True])
def test_routes_unlock_independent_labels_regardless_of_declaration_order(
    compiler, reverse, indirect
):
    links = [
        Edge(a, b, key=name, route=Automatic(avoid_labels=True))
        for a, b, name in (("a", "b", "one"), ("c", "d", "two"))
    ]
    labels = [
        Label(
            PathAnchor("two"),
            box(2 if indirect else 30),
            key="middle" if indirect else "tag",
        )
    ]
    if indirect:
        labels.insert(0, Label(Anchor("middle"), box(30), key="tag"))
    graph = Graph(
        {k: box() for k in "abcd"},
        links[::-1] if reverse else links,
        layout=ExplicitLayout(
            {
                k: Point(pt(x), pt(y))
                for k, (x, y) in zip(
                    "abcd", [(0, 100), (200, 100), (100, 0), (100, 200)]
                )
            }
        ),
        annotations=labels,
    )
    scene = compiler.compile_view(graph, inspect=True).inspect()
    assert not scene.check(no_overlap("one", "tag"))
    assert len(scene.layout.find(key="two").path.points) == 2


@pytest.mark.parametrize("size", [12, 12.0001, 22, 37])
@pytest.mark.parametrize("count", [4, 6])
def test_parallel_lane_order_survives_a_blocked_midpoint(compiler, size, count):
    keys = [f"wire{i}" for i in range(count)]
    graph = Graph(
        {"a": box(), "b": box()},
        [Edge("a", "b", key=k, route=Automatic(avoid_labels=True)) for k in keys],
        layout=ExplicitLayout({"a": Point(pt(0), pt(0)), "b": Point(pt(160), pt(0))}),
        annotations=[Label(Anchor("a", offset_x=pt(80)), box(size), key="tag")],
    )
    scene = compiler.compile_view(graph, inspect=True).inspect()
    paths = [scene.layout.find(key=k).path for k in keys]
    guides = [p.sample(0.5).point.y for p in paths]
    assert all(a < b for a, b in zip(guides, guides[1:]))
    assert not scene.check(*(no_overlap(k, "tag") for k in keys))


@pytest.mark.parametrize("gap", [0, 3])
def test_inset_port_can_turn_in_the_gap_just_outside_its_boundary(compiler, gap):
    view = Annotated(
        HStack(box().key("a"), box().key("b"), spacing=pt(100)),
        Connector(
            Anchor("a", RelativePoint.right, offset_x=pt(-6)),
            Anchor("b", RelativePoint.left),
            gap=pt(gap),
            key="link",
            route=Automatic(avoid_labels=True),
        ),
        Label(Anchor("a", offset_x=pt(16 + gap)), box(10), key="tag"),
    )
    scene = compiler.compile_view(view, inspect=True).inspect()
    assert not scene.check(no_overlap("link", "tag"))
    assert scene.layout.find(key="link").path.points[1].x > pt(20)


@pytest.mark.parametrize("nested", [False, True])
@pytest.mark.parametrize("waypoint", [True, False])
@pytest.mark.parametrize("indirect", [True, False])
def test_unavailable_paths_do_not_give_a_route_false_priority(
    compiler, nested, waypoint, indirect
):
    from deckkit.annotations import Polyline
    from deckkit.graphs import NodeGroup, Port

    gone = Port("g", "gone")
    if waypoint:
        # The missing waypoint is known before the endpoint. The router must
        # wait to inherit visibility but can't contribute any label geometry.
        links = [
            Connector(PathAnchor("one"), "b", key="hidden", visible=False),
            Connector(PathAnchor("hidden"), "b", route=Polyline(gone), key="gone"),
        ]
    else:
        links = [Connector(PathAnchor("one"), gone, key="gone")]

    group = NodeGroup({"gone": box().hidden(), "keep": box()}, reserve_hidden=False)
    graph = Graph(
        {**{k: box() for k in "abcd"}, **({} if nested else {"g": group})},
        [
            Edge(a, b, key=k, route=Automatic(avoid_labels=True))
            for a, b, k in (("a", "b", "one"), ("c", "d", "two"))
        ],
        layout=ExplicitLayout(
            {
                k: Point(pt(x), pt(y))
                for k, (x, y) in zip(
                    "abcd" if nested else "abcdg",
                    [(0, 100), (200, 100), (100, 0), (100, 200), (300, 300)],
                )
            }
        ),
        annotations=[
            Label(PathAnchor("two"), box(30), key="tag"),
            *links,
            *(
                [Connector(PathAnchor("one"), PathAnchor("gone"), key="via")]
                if indirect
                else []
            ),
            Label(PathAnchor("via" if indirect else "gone"), box(15), key="missing"),
            *([Label(Anchor("a", offset_x=pt(300)), group, key="g")] if nested else []),
        ],
    )
    scene = compiler.compile_view(graph, inspect=True).inspect()
    assert not scene.layout.find(key="missing").anchors_available
    assert not scene.check(no_overlap("one", "tag"))


@pytest.mark.parametrize("reverse", [True, False])
@pytest.mark.parametrize("blocker", [False, True])
def test_hidden_segment_inside_a_boundary_is_not_blocked_by_partial_label(
    compiler, reverse, blocker
):
    centers = {"a": Point(pt(50), pt(50)), "b": Point(pt(160), pt(50))}
    if blocker:
        centers["c"] = Point(pt(110), pt(50))
    graph = Graph(
        {k: box() for k in centers},
        [
            Edge(
                *(("b", "a") if reverse else ("a", "b")),
                key="link",
                route=Automatic(avoid_labels=True),
            )
        ],
        layout=ExplicitLayout(centers),
        annotations=[Label(Anchor("a", offset_x=pt(-6)), box(16), key="tag")],
    )
    scene = compiler.compile_view(graph, inspect=True).inspect()
    assert not scene.check(no_overlap("link", "tag"))
    path = scene.layout.find(key="link").path
    if blocker:
        assert len(path.points) > 2
        assert not scene.check(no_overlap("link", "c"))
    else:
        assert path.length == pt(90)


def test_deliberate_interior_anchor_still_respects_an_internal_label(compiler):
    view = Annotated(
        HStack(box(60).key("a"), box().key("b"), spacing=pt(120)),
        Connector(
            Anchor("a", RelativePoint.center),
            "b",
            key="link",
            route=Automatic(avoid_labels=True),
        ),
        Label(Anchor("a", offset_x=pt(18)), box(10), key="tag"),
    )
    scene = compiler.compile_view(view, inspect=True).inspect()
    assert not scene.check(no_overlap("link", "tag"))


@pytest.mark.parametrize("distance", [18, 22, 28])
def test_self_loop_detours_at_either_port_even_if_track_itself_is_blocked(
    compiler, distance
):
    from deckkit.graphs import Port

    a, b = Port("a", side="right"), Port("a", side="top")
    paths = []
    for start, end in ((a, b), (b, a)):
        graph = Graph(
            {"a": box()},
            [Edge(start, end, key="loop", route=Automatic(avoid_labels=True))],
            layout=ExplicitLayout({"a": Point(pt(50), pt(50))}),
            annotations=[Label(Anchor("a", offset_y=pt(-distance)), box(6), key="tag")],
        )
        scene = compiler.compile_view(graph, inspect=True).inspect()
        assert not scene.check(no_overlap("loop", "tag"), no_overlap("loop", "a"))
        paths.append(scene.layout.find(key="loop").path)
    assert paths[0].points == paths[1].points[::-1]


@pytest.mark.parametrize("visible", [True, False])
@pytest.mark.parametrize("nested", [True, False])
def test_composite_labels_reserve_the_space_between_children(compiler, visible, nested):
    row = HStack(box().key("a"), box().key("b"), spacing=pt(140))
    tag = Label(
        Anchor("a", offset_x=pt(65)),
        HStack(box(10), box(10), spacing=pt(60)),
        visible=visible,
        key="tag",
    )
    other = Label(
        Anchor("a"),
        box(10),
        placement=Beside("right", gap=pt(50), alternatives=(), fallback="error"),
    )
    view = (
        Annotated(Annotated(row, tag), other) if nested else Annotated(row, tag, other)
    )
    with pytest.raises(ValueError, match="No clear placement"):
        compiler.compile_view(view)


@pytest.mark.parametrize("reserve_hidden", [False, True])
def test_route_ties_keep_declaration_order_when_an_unrelated_anchor_disappears(
    compiler, reserve_hidden
):
    from deckkit.graphs import NodeGroup

    order = []

    class Record:
        avoid_labels = True

        def __init__(self, name):
            self.name = name

        def route(self, context):
            order.append(self.name)
            return context.via()

    content = HStack(box().key("a"), box().key("b"), spacing=pt(120))
    group = NodeGroup(
        {"gone": box().hidden(), "keep": box()}, reserve_hidden=reserve_hidden
    )
    diagram = Annotated(
        content,
        Connector(PathAnchor("D"), "b", route=Record("A"), key="A"),
        *(Connector("a", "b", route=Record(k), key=k) for k in "CDB"),
        Label(PathAnchor("A"), box(6)),
        Label(PathAnchor("C"), group),
        Label(PathAnchor("B"), box(6)),
    )
    compiler.compile_view(diagram)
    assert order and order == list("CDAB") * (len(order) // 4)


def test_linear_route_chains_need_no_label_demand_search(compiler, monkeypatch):
    from deckkit.layout.policies.annotations._schedule import _Schedule

    def unexpected(*args):
        pytest.fail("A single ready route never competes for label priority")

    monkeypatch.setattr(_Schedule, "_label_demand", unexpected)

    class Watch:
        avoid_labels = True

        def route(self, context):
            return context.via()

    links = [
        Connector(
            PathAnchor(f"link{i - 1}", 0) if i else "a",
            "b",
            route=Watch(),
            key=f"link{i}",
        )
        for i in range(100)
    ]
    diagram = Annotated(
        HStack(box().key("a"), box().key("b"), spacing=pt(120)),
        *reversed(links),
        Label(PathAnchor("link99"), box(6)),
    )
    compiler.compile_view(diagram)


@pytest.mark.parametrize("reverse", [False, True])
def test_automatic_feedback_can_turn_before_reaching_its_outer_track(compiler, reverse):
    from deckkit.graphs import NodeGroup, Port

    group = NodeGroup({k: box() for k in "amb"}, padding=pt(30))
    a, b = Port("g", "m"), "g"
    graph = Graph(
        {"g": group},
        [
            Edge(
                *((b, a) if reverse else (a, b)),
                key="feedback",
                route=Automatic(avoid_labels=True),
            )
        ],
        layout=ExplicitLayout({"g": Point(pt(100), pt(100))}),
        annotations=[
            Label(Anchor("g", offset_y=pt(y)), box(8), key=key)
            for y, key in [(-25, "upper"), (25, "lower")]
        ],
    )
    scene = compiler.compile_view(graph, inspect=True).inspect()
    assert not scene.check(
        no_overlap("feedback", "upper"), no_overlap("feedback", "lower")
    )
    assert scene.layout.find(key="feedback").path.length > pt(40)


@pytest.mark.parametrize("reverse", [True, False])
def test_overhanging_label_can_force_departure_from_another_side(compiler, reverse):
    graph = Graph(
        {"a": box(), "b": box()},
        [
            Edge(
                *(("b", "a") if reverse else ("a", "b")),
                key="link",
                route=Automatic(avoid_labels=True),
            )
        ],
        layout=ExplicitLayout(
            {"a": Point(pt(50), pt(50)), "b": Point(pt(150), pt(50))}
        ),
        annotations=[
            Label(
                Anchor("a"), Rectangle().frame(width=pt(24), height=pt(12)), key="tag"
            )
        ],
    )
    scene = compiler.compile_view(graph, inspect=True).inspect()
    assert not scene.check(no_overlap("link", "tag"), no_overlap("link", "a"))
    path = scene.layout.find(key="link").path
    assert len(path.points) >= 3

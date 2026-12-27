from xml.etree import ElementTree

import pytest
from pptx import Presentation

from deckkit import CompiledDeck
from deckkit.annotations import (
    Anchor,
    Annotated,
    BesidePath,
    Connector,
    Label,
    PathAnchor,
)
from deckkit.backends import pptx, svg
from deckkit.drawables import DrawableConnector, DrawableRectangle, DrawableText
from deckkit.geometry import Bounds, Point, RelativePoint
from deckkit.graphs import (
    Align,
    Automatic,
    Boundary,
    Distributed,
    Edge,
    EdgeEndpoint,
    ExplicitLayout,
    Graph,
    GraphLayoutResult,
    LayeredLayout,
    LayerGap,
    LayerOrder,
    LayoutEdge,
    NodeGeometry,
    NodeGroup,
    Port,
    SameLayer,
    Side,
    TreeLayout,
)
from deckkit.layout.policies import StackLayout
from deckkit.units import pt
from deckkit.views import HStack, Rectangle


def point(x, y):
    return Point(pt(x), pt(y))


def box(w=40, h=20):
    return Rectangle().frame(width=pt(w), height=pt(h))


class Row:
    def layout(self, context):
        x = pt(0)
        result = {}
        for key, node in context.nodes.items():
            frame = node.reserved
            result[key] = Point(x + frame.width / 2, pt(30))
            x += frame.width + pt(60)
        return GraphLayoutResult(result)


def nodes(scene, kind):
    return [d for d in scene.drawable.walk() if isinstance(d, kind)]


def test_graph_measures_composite_nodes_and_uses_annotation_renderers(
    compiler, tmp_path
):
    graph = Graph(
        {0: HStack(box(10), box(20), spacing=pt(10)), 1: box(60)},
        [Edge(0, Anchor(1, RelativePoint.left), key="link", gap=pt(2))],
        layout=Row(),
        annotations=[Label(PathAnchor("link"), "Tag", placement=BesidePath("below"))],
    )
    scene = compiler.compile_view(graph)
    (edge,) = nodes(scene, DrawableConnector)
    assert edge.points == (point(42, 30), point(98, 30))
    (text,) = nodes(scene, DrawableText)
    assert text.bounds.center.x == pt(70)
    doc = ElementTree.fromstring(svg.render(scene.drawable))
    assert doc.find(".//{*}line").get("marker-end")
    target = tmp_path / "graph.pptx"
    pptx.render(CompiledDeck.from_views(scene), target, shape_names="identity")
    shapes = Presentation(target).slides[0].shapes
    assert "key:link:" in shapes[0].name
    assert shapes[-1].text == "Tag"


def test_graph_copies_inputs_and_scopes_keys(compiler):
    original = {"a": "first", "b": box()}
    links = [Edge("a", "b")]
    graph = Graph(original, links, layout=Row())
    original.clear()
    links.clear()
    scene = compiler.compile_view(HStack(graph, graph))
    assert [t.text for t in nodes(scene, DrawableText)] == ["first", "first"]
    a, b = nodes(scene, DrawableConnector)
    assert a.identity != b.identity


def test_edge_identity_survives_insertion_and_parallel_edges(compiler):
    def ids(*edges):
        graph = Graph({"a": box(), "b": box(), "c": box()}, edges, layout=Row())
        return [
            e.identity for e in nodes(compiler.compile_view(graph), DrawableConnector)
        ]

    link = Edge("a", "b")
    assert ids(link) == ids(Edge("a", "c"), link)[1:]
    assert len(set(ids(link, link))) == 2


def test_graph_diagnostics():
    with pytest.raises(ValueError, match="at least one"):
        Graph({}, layout=Row())
    with pytest.raises(ValueError, match="Duplicate"):
        Graph({"0": "a", 0: "b"}, layout=Row())
    with pytest.raises(ValueError, match="Unknown graph node 'b'"):
        Graph({"a": "one"}, [Edge("a", "b")], layout=Row())
    with pytest.raises(TypeError, match="PathAnchor"):
        Edge("a", PathAnchor("line"))
    with pytest.raises(TypeError, match="Edge"):
        Graph({"a": "x"}, [("a", "a")], layout=Row())
    with pytest.raises(TypeError, match="Graph node"):
        Graph({"a": None}, layout=Row())


def test_explicit_centers_and_extent_include_negative_coordinates(compiler):
    points = {0: point(-10, 0), 1: point(80, 30)}
    layout = ExplicitLayout(points)
    points.clear()
    graph = Graph({0: box(), 1: box(20, 10)}, [Edge(0, 1)], layout=layout)
    scene = compiler.compile_view(graph)
    first, second = nodes(scene, DrawableRectangle)
    assert first.bounds.center == point(20, 10)
    assert second.bounds.center == point(110, 40)
    bounds = scene.drawable.children[0].bounds
    assert (bounds.width, bounds.height) == (pt(120), pt(45))


def test_explicit_anchor_reserves_leading_space_and_supports_cycles(compiler):
    diagram = Graph(
        {"a": box(), "b": box(30, 40)},
        [Edge("a", "b"), Edge("b", "a")],
        layout=ExplicitLayout(
            {"b": point(100, 10), "a": point(5, 20)}, anchor=RelativePoint.top_left
        ),
    )
    scene = compiler.compile_view(diagram)
    first, second = nodes(scene, DrawableConnector)
    assert first.points == (point(45, 30), point(100, 30))
    assert second.points == first.points[::-1]
    bounds = scene.drawable.children[0].bounds
    assert (bounds.width, bounds.height) == (pt(130), pt(50))


def test_explicit_coordinates_must_match_node_keys(compiler):
    with pytest.raises(TypeError, match="Point"):
        ExplicitLayout({"key": (0, 0)})
    with pytest.raises(TypeError, match="RelativePoint"):
        ExplicitLayout({}, anchor="left")
    with pytest.raises(ValueError, match="Duplicate"):
        ExplicitLayout({0: point(0, 0), "0": point(1, 1)})
    for anchor in (RelativePoint.center, RelativePoint.bottom):
        with pytest.raises(ValueError, match="missing .*a.*unknown .*b"):
            compiler.compile_view(
                Graph(
                    {"a": box()},
                    layout=ExplicitLayout({"b": point(5, 5)}, anchor=anchor),
                )
            )


@pytest.mark.parametrize(
    "direction,expected",
    [
        ("down", [(50, 10), (24, 54), (76, 54)]),
        ("up", [(50, 64), (24, 20), (76, 20)]),
        ("right", [(50, 41), (144, 20), (144, 62)]),
        ("left", [(124, 41), (30, 20), (30, 62)]),
    ],
)
def test_tree_measures_layers_and_orders_children_by_edge(
    compiler, direction, expected
):
    graph = Graph(
        {"b": box(60, 20), "a": box(20, 40), "root": box(100, 20)},
        [Edge("root", "a"), Edge("root", "b")],
        layout=TreeLayout(
            direction=direction, node_spacing=pt(12), layer_spacing=pt(14)
        ),
    )
    leaves = nodes(compiler.compile_view(graph), DrawableRectangle)
    assert [r.bounds.center for r in reversed(leaves)] == [point(*p) for p in expected]


def test_tree_keeps_deep_cousins_clear_across_a_short_middle_subtree(compiler):
    graph = Graph(
        {
            "root": box(),
            "left": box(10),
            "middle": box(10),
            "right": box(10),
            "a": box(90),
            "b": box(110),
        },
        [Edge("root", k) for k in ("left", "middle", "right")]
        + [Edge("left", "a"), Edge("right", "b")],
        layout=TreeLayout(node_spacing=pt(12)),
    )
    root, left, middle, right, a, b = [
        n.bounds for n in nodes(compiler.compile_view(graph), DrawableRectangle)
    ]
    assert a.x + a.width + pt(12) == b.x
    assert a.center.x == left.center.x
    assert b.center.x == right.center.x
    assert root.center.x == (left.center.x + right.center.x) / 2
    assert left.center.x < middle.center.x < right.center.x


def test_tree_forests_and_isolated_nodes_follow_declaration_order(compiler):
    graph = Graph(
        {"leaf": box(100), "a": box(), "b": box(), "c": box(), "other": box(80)},
        [Edge("a", "leaf"), Edge("c", "other")],
        layout=TreeLayout(node_spacing=pt(15)),
    )
    leaf, a, b, c, other = [
        n.bounds for n in nodes(compiler.compile_view(graph), DrawableRectangle)
    ]
    assert a.y == b.y == c.y == pt(0)
    assert a.x + a.width + pt(15) == b.x
    assert b.x + b.width + pt(15) == c.x
    assert leaf.center.x == a.center.x and other.center.x == c.center.x
    assert leaf.x == pt(0)
    single = Graph({0: box()}, layout=TreeLayout())
    assert nodes(compiler.compile_view(single), DrawableRectangle)[
        0
    ].bounds.center == point(20, 10)


def test_hidden_nodes_and_edges_reserve_tree_space(compiler):
    def render(show):
        graph = Graph(
            {"a": box(), "b": box(), "c": box(70).hidden(when=not show)},
            [Edge("a", "b"), Edge("a", "c", visible=show)],
            layout=TreeLayout(),
        )
        return compiler.compile_view(graph)

    before, after = render(False), render(True)
    assert [r.bounds for r in nodes(before, DrawableRectangle)] == [
        r.bounds for r in nodes(after, DrawableRectangle)[:2]
    ]
    assert len(nodes(before, DrawableConnector)) == 1
    assert len(nodes(after, DrawableConnector)) == 2


@pytest.mark.parametrize(
    "edges,reason",
    [
        ([(0, 0)], "cycle"),
        ([(1, 2), (2, 1)], "cycle"),
        ([(0, 2), (1, 2)], "multiple incoming"),
    ],
)
def test_tree_rejects_non_forests(compiler, edges, reason):
    graph = Graph(
        {k: box() for k in range(3)},
        [Edge(a, b) for a, b in edges],
        layout=TreeLayout(),
    )
    with pytest.raises(ValueError, match=reason):
        compiler.compile_view(graph)


def test_tree_validates_direction_and_distances():
    with pytest.raises(ValueError, match="direction"):
        TreeLayout("diagonal")
    with pytest.raises(ValueError, match="spacing"):
        TreeLayout(node_spacing=pt(-1))
    with pytest.raises(TypeError, match="Length"):
        TreeLayout(layer_spacing=5)


@pytest.mark.parametrize("direction", ["down", "up", "left", "right"])
def test_layered_diamond_with_variable_node_sizes(compiler, direction):
    graph = Graph(
        {"end": box(30, 12), "a": box(60, 36), "b": box(20, 16), "root": box()},
        [Edge("a", "end"), Edge("root", "b"), Edge("b", "end"), Edge("root", "a")],
        layout=LayeredLayout(
            direction=direction, node_spacing=pt(12), layer_spacing=pt(17)
        ),
    )
    scene = compiler.compile_view(graph)
    end, a, b, root = [n.bounds for n in nodes(scene, DrawableRectangle)]
    assert len(nodes(scene, DrawableConnector)) == 4
    if direction in ("down", "up"):
        assert a.center.y == b.center.y
        assert b.x - a.x - a.width == pt(12)
        assert root.center.x == end.center.x
        assert root.center.y == pt(10 if direction == "down" else 92)
        assert end.center.y == pt(96 if direction == "down" else 6)
    else:
        assert a.center.x == b.center.x
        assert b.y - a.y - a.height == pt(12)
        assert root.center.y == end.center.y
        assert root.center.x == pt(20 if direction == "right" else 144)
        assert end.center.x == pt(149 if direction == "right" else 15)


def test_layered_longest_path_with_multiple_sources_and_parallel_edges(compiler):
    graph = Graph(
        {i: box() for i in range(6)},
        [
            Edge(0, 1),
            Edge(1, 2),
            Edge(2, 3),
            Edge(4, 3),
            Edge(4, 3),
            Edge(0, 2, visible=False),
        ],
        layout=LayeredLayout(layer_spacing=pt(10)),
    )
    scene = compiler.compile_view(graph)
    assert [n.bounds.y.points for n in nodes(scene, DrawableRectangle)] == [
        0,
        30,
        60,
        90,
        0,
        0,
    ]
    assert len(nodes(scene, DrawableConnector)) == 5


@pytest.mark.parametrize(
    "edges", [[(0, 0)], [(0, 1), (1, 2), (2, 1)], [(1, 2), (2, 1)]]
)
def test_layered_detects_cycles_even_in_disconnected_components(compiler, edges):
    graph = Graph(
        {i: box() for i in range(3)},
        [Edge(a, b) for a, b in edges],
        layout=LayeredLayout(),
    )
    with pytest.raises(ValueError, match="cycle"):
        compiler.compile_view(graph)


def test_layered_single_node_and_validation(compiler):
    scene = compiler.compile_view(Graph({0: box()}, layout=LayeredLayout()))
    assert nodes(scene, DrawableRectangle)[0].bounds.center == point(20, 10)
    with pytest.raises(ValueError, match="direction"):
        LayeredLayout("clockwise")
    with pytest.raises(ValueError, match="spacing"):
        LayeredLayout(layer_spacing=pt(-1))


def test_layered_reorders_crossed_children_without_changing_paint_order(compiler):
    # Different sizes let us distinguish the siblings in the rendered output.
    graph = Graph(
        {"a": box(), "b": box(), "x": box(30), "y": box(50)},
        [Edge("a", "y"), Edge("b", "x")],
        layout=LayeredLayout(),
    )
    scene = compiler.compile_view(graph)
    a, b, x, y = [n.bounds for n in nodes(scene, DrawableRectangle)]
    assert x.width == pt(30) and y.width == pt(50)
    assert a.x < b.x and y.x < x.x
    assert y.x + y.width + pt(20) <= x.x


def test_layered_order_uses_upper_and_lower_neighbors(compiler):
    # A reverse sweep separates the parents of the shared child.
    diagram = Graph(
        {k: box() for k in "abcxy"},
        [Edge("a", "x"), Edge("b", "y"), Edge("c", "x")],
        layout=LayeredLayout(),
    )
    a, b, c, x, y = [
        n.bounds.center
        for n in nodes(compiler.compile_view(diagram), DrawableRectangle)
    ]
    assert a.x < c.x < b.x and x.x < y.x


def test_layered_parallel_edges_and_hidden_nodes_do_not_reorder_diamond(compiler):
    def build(show):
        graph = Graph(
            {"u": box(), "a": box(), "b": box().hidden(when=not show), "v": box()},
            [
                Edge("u", "b", visible=show),
                Edge("u", "a"),
                Edge("a", "v"),
                Edge("b", "v", visible=show),
                Edge("u", "b", visible=False),
            ],
            layout=LayeredLayout(),
        )
        return [
            n.bounds for n in nodes(compiler.compile_view(graph), DrawableRectangle)
        ]

    u, a, b, v = build(True)
    assert a.x < b.x
    assert build(False) == [u, a, v]


def test_layered_aligns_independent_chains_with_unequal_widths(compiler):
    graph = Graph(
        {"a": box(120), "b": box(80), "x": box(30), "y": box(50)},
        [Edge("a", "x"), Edge("b", "y")],
        layout=LayeredLayout(),
    )
    a, b, x, y = [
        n.bounds.center for n in nodes(compiler.compile_view(graph), DrawableRectangle)
    ]
    assert a.x == x.x and b.x == y.x


def test_layered_constrained_alignment_preserves_sibling_spacing(compiler):
    graph = Graph(
        {0: box(200), 1: box(40), 2: box(90), 3: box(30)},
        [Edge(0, 1), Edge(1, 2), Edge(1, 3)],
        layout=LayeredLayout(node_spacing=pt(18)),
    )
    root, parent, a, b = [
        n.bounds for n in nodes(compiler.compile_view(graph), DrawableRectangle)
    ]
    assert (b.x - a.x - a.width).points == pytest.approx(18)
    assert root.x <= a.x < b.x <= root.x + root.width - b.width
    assert a.center.x < parent.center.x < b.center.x


@pytest.mark.parametrize("direction", ["down", "up", "left", "right"])
def test_long_edges_cross_skipped_layers_outside_measured_boxes(compiler, direction):
    diagram = Graph(
        {0: box(), 1: box(120, 60), 2: box(100, 75), 3: box()},
        [
            Edge(0, 1),
            Edge(1, 2),
            Edge(2, 3),
            Edge(0, 3, key="shortcut", gap=pt(2)),
            Edge(0, 3, route="straight"),
        ],
        layout=LayeredLayout(direction=direction),
    )
    scene = compiler.compile_view(diagram)
    _, first, second, _ = nodes(scene, DrawableRectangle)
    guided, straight = nodes(scene, DrawableConnector)[-2:]
    assert len(straight.points) == 2
    # The two intermediate layers have a common gap. One straight run suffices.
    assert len(guided.points) == 4
    for a, b in zip(guided.points, guided.points[1:]):
        assert first.bounds.clip_interval(a, b) is None
        assert second.bounds.clip_interval(a, b) is None
    axis = "y" if direction in ("down", "up") else "x"
    distances = [getattr(p, axis) for p in guided.points]
    assert distances == sorted(distances, reverse=direction in ("up", "left"))


def test_long_edge_remains_one_labelable_editable_route(compiler, tmp_path):
    graph = Graph(
        {"a": box(), "b": box(100, 60), "c": box()},
        [Edge("a", "b"), Edge("b", "c"), Edge("a", "c", key="skip")],
        layout=LayeredLayout(),
        annotations=[Label(PathAnchor("skip", segment=1), "via")],
    )
    scene = compiler.compile_view(graph)
    link = nodes(scene, DrawableConnector)[-1]
    assert len(link.points) == 4
    (tag,) = nodes(scene, DrawableText)
    assert tag.bounds.center == link.points[1].interpolate(link.points[2], 0.5)
    doc = ElementTree.fromstring(svg.render(scene.drawable))
    assert len(doc.findall(".//{*}polyline")) == 1
    target = tmp_path / "dag.pptx"
    pptx.render(CompiledDeck.from_views(scene), target, shape_names="identity")
    (arrow,) = [
        s for s in Presentation(target).slides[0].shapes if "key:skip:" in s.name
    ]
    assert len(arrow.element.xpath(".//a:path/a:lnTo")) == 3
    assert arrow.element.xpath(".//a:tailEnd/@type") == ["triangle"]


@pytest.mark.parametrize("rules,length", [([], 4), ([LayerOrder(1, 2)], 6)])
def test_staggered_gaps_retain_separate_bends(compiler, rules, length):
    graph = Graph(
        {n: box(50, 15) for n in range(6)},
        [Edge(1, 4), Edge(1, 5), Edge(2, 3), Edge(3, 4), Edge(4, 5)],
        layout=LayeredLayout(constraints=rules),
    )
    scene = compiler.compile_view(graph)
    skip = nodes(scene, DrawableConnector)[1]
    boxes = nodes(scene, DrawableRectangle)
    # Free order opens a single straight track. Enforcing the original
    # order leaves two different openings, requiring both bends.
    assert len(skip.points) == length
    for a, b in zip(skip.points, skip.points[1:]):
        for node in boxes[3:5]:
            assert node.bounds.clip_interval(a, b) is None


def test_layer_constraints_combine_transitively_without_drawing_edges(compiler):
    rules = [SameLayer(1, 2), SameLayer("2", 3), LayerGap(0, 3, minimum=3)]
    layout = LayeredLayout(constraints=rules)
    rules.clear()
    graph = Graph({i: box() for i in range(5)}, [Edge(0, 1), Edge(2, 4)], layout=layout)
    scene = compiler.compile_view(graph)
    assert len(nodes(scene, DrawableConnector)) == 2
    assert [n.bounds.y for n in nodes(scene, DrawableRectangle)] == [
        pt(i) for i in [0, 128, 128, 128, 184]
    ]


def test_layer_gap_counts_steps_even_in_reverse_and_across_empty_layers(compiler):
    graph = Graph(
        {i: box() for i in range(3)},
        [Edge(0, 2)],
        layout=LayeredLayout(
            direction="left",
            layer_spacing=pt(10),
            constraints=[LayerGap(0, 1, 2), LayerGap(1, 2, 3)],
        ),
    )
    scene = compiler.compile_view(graph)
    assert [n.bounds.x for n in nodes(scene, DrawableRectangle)] == [
        pt(130),
        pt(70),
        pt(0),
    ]
    (edge,) = nodes(scene, DrawableConnector)
    assert len(edge.points) == 4


@pytest.mark.parametrize(
    "rule,message",
    [
        (SameLayer(0, 2), "cycle"),
        (LayerGap(1, 0), "cycle"),
        (SameLayer(1, "x"), "unknown node 'x'"),
    ],
)
def test_impossible_layer_constraints(compiler, rule, message):
    graph = Graph(
        {i: box() for i in range(3)},
        [Edge(0, 1), Edge(1, 2)],
        layout=LayeredLayout(constraints=[rule]),
    )
    with pytest.raises(ValueError, match=message):
        compiler.compile_view(graph)


def test_layer_constraint_validation():
    with pytest.raises(ValueError, match="distinct"):
        SameLayer(0, "0")
    for invalid in (0, -1, 1.5, True):
        with pytest.raises(ValueError, match="positive integer"):
            LayerGap("a", "b", invalid)
    with pytest.raises(TypeError, match="constraint"):
        LayeredLayout(constraints=["b"])


def test_layer_order_controls_partial_order_before_crossing_search(compiler):
    diagram = Graph(
        {k: box() for k in "abcd"},
        layout=LayeredLayout(constraints=[LayerOrder("c", "b"), LayerOrder("b", "a")]),
    )
    a, b, c, d = nodes(compiler.compile_view(diagram), DrawableRectangle)
    assert c.bounds.x < b.bounds.x < a.bounds.x < d.bounds.x


@pytest.mark.parametrize("direction", ["up", "down", "right", "left"])
def test_crossing_search_preserves_required_order_and_reorders_free_layer(
    compiler, direction
):
    diagram = Graph(
        {k: box() for k in "abcd"},
        [Edge("a", "d"), Edge("b", "c")],
        layout=LayeredLayout(direction=direction, constraints=[LayerOrder("c", "d")]),
    )
    a, b, c, d = nodes(compiler.compile_view(diagram), DrawableRectangle)
    axis = "x" if direction in ("up", "down") else "y"
    assert getattr(b.bounds, axis) < getattr(a.bounds, axis)
    assert getattr(c.bounds, axis) < getattr(d.bounds, axis)


def test_declared_order_can_force_crossings(compiler):
    diagram = Graph(
        {k: box() for k in "abcd"},
        [Edge("a", "d"), Edge("b", "c")],
        layout=LayeredLayout(ordering="declared"),
    )
    a, b, c, d = nodes(compiler.compile_view(diagram), DrawableRectangle)
    assert a.bounds.x < b.bounds.x and c.bounds.x < d.bounds.x


@pytest.mark.parametrize(
    "rules, ordering, message",
    [
        ([LayerOrder(1, 2)], "automatic", "same layer"),
        ([LayerOrder(1, 0)], "declared", "Conflicting order"),
        ([LayerOrder(0, 1), LayerOrder(1, 0)], "automatic", "Conflicting order"),
        ([LayerOrder(1, 9)], "automatic", "unknown node"),
        ([], "unordered", "ordering"),
    ],
)
def test_invalid_layer_order(compiler, rules, ordering, message):
    with pytest.raises(ValueError, match=message):
        compiler.compile_view(
            Graph(
                {i: box() for i in range(3)},
                [Edge(0, 2)],
                layout=LayeredLayout(constraints=rules, ordering=ordering),
            )
        )


def test_tree_order_moves_subtrees_without_reordering_drawables(compiler):
    rules = [LayerOrder("y", "x"), LayerOrder("b", "a")]
    layout = TreeLayout(direction="left", constraints=rules)
    rules.clear()
    graph = Graph(
        {k: box() for k in "xyabcd"},
        [Edge("x", "a"), Edge("x", "b"), Edge("a", "c"), Edge("b", "d")],
        layout=layout,
    )
    scene = compiler.compile_view(graph)
    x, y, a, b, c, d = [n.bounds.center for n in nodes(scene, DrawableRectangle)]
    assert y.y < b.y == d.y < x.y < a.y == c.y
    assert x.y == (a.y + b.y) / 2
    assert nodes(scene, DrawableConnector)[0].points[-1].y > x.y


@pytest.mark.parametrize(
    "rules,message",
    [
        ([LayerOrder(0, 1)], "siblings"),
        ([LayerOrder(1, 3)], "siblings"),
        ([LayerOrder(1, 4)], "unknown node"),
        ([LayerOrder(1, 2), LayerOrder(2, 1)], "Conflicting order"),
    ],
)
def test_tree_order_validation(compiler, rules, message):
    with pytest.raises(ValueError, match=message):
        compiler.compile_view(
            Graph(
                {i: box() for i in range(4)},
                [Edge(0, 1), Edge(0, 2), Edge(2, 3)],
                layout=TreeLayout(constraints=rules),
            )
        )


def test_tree_rejects_rank_constraints():
    with pytest.raises(TypeError, match="LayerOrder"):
        TreeLayout(constraints=[SameLayer("a", "b")])


@pytest.mark.parametrize("direction", ["down", "up", "left", "right"])
def test_align_centers_expands_span_to_respect_measured_neighbors(compiler, direction):
    graph = Graph(
        {0: box(120, 80), 1: box(30, 20), 2: box(50, 45), 3: box(70, 100), 4: box()},
        [Edge(0, 2), Edge(1, 3), Edge(3, 4)],
        layout=LayeredLayout(
            direction=direction,
            node_spacing=pt(17),
            constraints=[
                Align(1, 2),
                Align("2", 4),
                LayerOrder(0, 1),
                LayerOrder(2, 3),
            ],
        ),
    )
    boxes = nodes(compiler.compile_view(graph), DrawableRectangle)
    vertical = direction in ("down", "up")
    axis = "x" if vertical else "y"
    size = "width" if vertical else "height"
    a, b, c, d, e = [getattr(n.bounds.center, axis) for n in boxes]
    assert b == c == e
    for i, j, distance in [(0, 1, b - a), (2, 3, d - c)]:
        assert (
            distance
            == pt(17)
            + (getattr(boxes[i].bounds, size) + getattr(boxes[j].bounds, size)) / 2
        )


def test_alignment_orders_follow_transitive_constraints(compiler):
    graph = Graph(
        {k: box() for k in "abcyx"},
        [Edge("a", "y"), Edge("c", "x")],
        layout=LayeredLayout(
            constraints=[
                Align("a", "x"),
                Align("c", "y"),
                LayerOrder("c", "b", "a"),
            ]
        ),
    )
    a, b, c, y, x = [
        n.bounds.center.x
        for n in nodes(compiler.compile_view(graph), DrawableRectangle)
    ]
    assert y == c < b < a == x


def test_alignment_reserves_guides_for_long_edges(compiler):
    graph = Graph(
        {k: box() for k in "abc"},
        [Edge("a", "b"), Edge("b", "c"), Edge("a", "c")],
        layout=LayeredLayout(constraints=[Align("a", "b", "c")]),
    )
    scene = compiler.compile_view(graph)
    a, b, c = [n.bounds for n in nodes(scene, DrawableRectangle)]
    assert a.center.x == b.center.x == c.center.x
    edge = nodes(scene, DrawableConnector)[-1]
    assert len(edge.points) == 4
    assert all(
        b.clip_interval(u, v) is None for u, v in zip(edge.points, edge.points[1:])
    )


@pytest.mark.parametrize(
    "rules,message",
    [
        ([Align(0, 1)], "different layers"),
        ([Align(0, 2), Align(2, 1)], "different layers"),
        ([Align(0, 9)], "unknown node"),
        (
            [
                Align(0, 3),
                Align(1, 2),
                LayerOrder(0, 1),
                LayerOrder(2, 3),
            ],
            "Conflicting order",
        ),
    ],
)
def test_impossible_alignments(compiler, rules, message):
    graph = Graph(
        {i: box() for i in range(4)},
        [Edge(0, 2), Edge(1, 3)],
        layout=LayeredLayout(constraints=rules),
    )
    with pytest.raises(ValueError, match=message):
        compiler.compile_view(graph)


def test_context_keeps_edge_identity_and_routing_mode(compiler):
    class Inspect(Row):
        def layout(self, context):
            first, second, third = context.edges
            assert first == LayoutEdge("0", "a", "b", False)
            assert second == LayoutEdge("edge:('a', 'b')", "a", "b")
            assert third == LayoutEdge("edge:('a', 'b'):2", "a", "b")
            return super().layout(context)

    diagram = Graph(
        {"a": box(), "b": box()},
        [
            Edge("a", "b", key=0, route="straight"),
            Edge("a", "b"),
            Edge("a", "b", visible=False),
        ],
        layout=Inspect(),
    )
    compiler.compile_view(diagram)


def test_explicit_shortcut_does_not_reserve_an_automatic_channel(compiler):
    diagram = Graph(
        {k: box() for k in "abc"},
        [Edge("a", "b"), Edge("b", "c"), Edge("a", "c", route="straight")],
        layout=LayeredLayout(),
    )
    assert {
        n.bounds.x for n in nodes(compiler.compile_view(diagram), DrawableRectangle)
    } == {pt(0)}


def test_custom_layout_can_copy_a_result_without_losing_routes(compiler):
    from dataclasses import replace

    class Copy:
        def layout(self, context):
            result = LayeredLayout().layout(context)
            return replace(result, centers=dict(result.centers))

    diagram = Graph(
        {k: box() for k in "abc"},
        [Edge("a", "b"), Edge("b", "c"), Edge("a", "c")],
        layout=Copy(),
    )
    assert len(nodes(compiler.compile_view(diagram), DrawableConnector)[-1].points) == 4


def test_custom_layout_can_guide_individual_edges_and_translate_origin(compiler):
    class Split:
        def layout(self, context):
            return GraphLayoutResult(
                {"a": point(0, 30), "b": point(100, 30)},
                {
                    "one": (point(50, 10),),
                    "two": (point(50, 50),),
                    "three": (point(50, 60),),
                },
            )

    diagram = Graph(
        {"a": box(), "b": box()},
        [
            Edge("a", "b", key="one"),
            Edge("a", "b", key="two"),
            Edge("a", "b", key="three", route="straight"),
        ],
        layout=Split(),
    )
    one, two, three = nodes(compiler.compile_view(diagram), DrawableConnector)
    assert one.points[1] == point(70, 10)
    assert two.points[1] == point(70, 50)
    assert len(three.points) == 2


def test_layout_result_copies_and_validates_geometry():
    centers = {0: point(0, 0)}
    guide = [point(1, 1)]
    result = GraphLayoutResult(centers, {"edge": guide})
    guide.clear()
    centers.clear()
    assert result.centers["0"] == point(0, 0)
    assert result.waypoints["edge"] == (point(1, 1),)
    with pytest.raises(TypeError):
        result.centers["0"] = point(2, 2)
    with pytest.raises(ValueError, match="Duplicate graph key"):
        GraphLayoutResult({}, {0: [], "0": []})
    with pytest.raises(TypeError, match="Points"):
        GraphLayoutResult({"a": (0, 0)})
    with pytest.raises(TypeError, match="Points"):
        GraphLayoutResult({}, {"edge": [1]})


@pytest.mark.parametrize(
    "result,error,message",
    [
        ({"a": point(0, 0)}, TypeError, "GraphLayoutResult"),
        (
            GraphLayoutResult({"a": point(0, 0)}, {"missing": ()}),
            ValueError,
            "unknown edges",
        ),
    ],
)
def test_invalid_layout_result(compiler, result, error, message):
    class Invalid:
        def layout(self, context):
            return result

    with pytest.raises(error, match=message):
        compiler.compile_view(Graph({"a": box()}, layout=Invalid()))


def test_rank_diagnostic_explains_contracted_path_and_distance(compiler):
    graph = Graph(
        {k: box() for k in "abcd"},
        [Edge("a", "b"), Edge("c", "d")],
        layout=LayeredLayout(constraints=[SameLayer("c", "a"), LayerGap("b", "c", 2)]),
    )
    with pytest.raises(ValueError, match="SameLayer.*'a' → 'b' → 'c'.*3 layer steps"):
        compiler.compile_view(graph)


def test_order_diagnostic_excludes_blocked_descendants(compiler):
    graph = Graph(
        {k: box() for k in "abcd"},
        layout=TreeLayout(
            constraints=[LayerOrder("a", "b", "c", "d"), LayerOrder("b", "a")]
        ),
    )
    with pytest.raises(ValueError, match="'a' → 'b'|'b' → 'a'") as exc:
        compiler.compile_view(graph)
    assert "'c'" not in str(exc.value)


@pytest.mark.parametrize("direction", ["down", "up", "right", "left"])
@pytest.mark.parametrize("reverse", [False, True])
def test_column_order_moves_aligned_chains_together(compiler, direction, reverse):
    pairs = ["ad", "bc", "ce", "df"]
    graph = Graph(
        {key: box() for key in "abcdef"},
        [Edge(b, a) if reverse else Edge(a, b) for a, b in pairs],
        layout=LayeredLayout(
            direction=direction,
            constraints=[
                LayerOrder("a", "b"),
                Align("c", "e"),
                Align("d", "f"),
            ],
        ),
    )
    axis = "x" if direction in ("up", "down") else "y"
    a, b, c, d, e, f = [
        getattr(n.bounds.center, axis)
        for n in nodes(compiler.compile_view(graph), DrawableRectangle)
    ]
    assert a == d == f < b == c == e


@pytest.mark.parametrize(
    "layout",
    [
        TreeLayout(),
        LayeredLayout(),
        TreeLayout(direction="up"),
        LayeredLayout(direction="up"),
    ],
)
def test_automatic_edges_avoid_tall_siblings(compiler, layout):
    graph = Graph(
        {"root": box(), "l": box(), "m": box(40, 250), "r": box()},
        [Edge("root", k) for k in "lmr"],
        layout=layout,
    )
    scene = compiler.compile_view(graph)
    bounds = nodes(scene, DrawableRectangle)[2].bounds
    left, middle, right = nodes(scene, DrawableConnector)
    assert len(middle.points) == 2
    for link in (left, right):
        assert len(link.points) > 2
        assert all(
            bounds.clip_interval(a, b) is None
            for a, b in zip(link.points, link.points[1:])
        )


def test_automatic_route_clearance_and_explicit_override(compiler):
    layout = ExplicitLayout(
        {"a": point(20, 60), "b": point(200, 60), "block": point(100, 60)}
    )
    graph = Graph(
        {"a": box(), "b": box(), "block": box(40, 60)},
        [Edge("a", "b", route=Automatic(pt(9))), Edge("a", "b", route="straight")],
        layout=layout,
    )
    scene = compiler.compile_view(graph)
    detour, direct = nodes(scene, DrawableConnector)
    assert len(direct.points) == 2
    assert len(detour.points) == 4
    assert abs(detour.points[1].y.points - 60) == pytest.approx(39, abs=0.001)
    with pytest.raises(ValueError, match="clearance"):
        Automatic(pt(-1))


def test_side_anchors_route_around_their_owners(compiler):
    graph = Graph(
        {"a": box(), "b": box()},
        [Edge(Anchor("a", RelativePoint.left), Anchor("b", RelativePoint.right))],
        layout=ExplicitLayout({"a": point(40, 60), "b": point(170, 60)}),
    )
    scene = compiler.compile_view(graph)
    (link,) = nodes(scene, DrawableConnector)
    assert link.points[0].x > link.points[1].x
    assert link.points[-2].x > link.points[-1].x
    for rect in nodes(scene, DrawableRectangle):
        assert all(
            rect.bounds.clip_interval(a, b) is None
            for a, b in zip(link.points, link.points[1:])
        )


def test_unusable_guide_falls_back_to_a_clear_path(compiler):
    class Blocked:
        def layout(self, context):
            return GraphLayoutResult(
                {"s": point(20, 50), "m": point(110, 50), "t": point(210, 50)},
                {"path": (point(110, 50),)},
            )

    diagram = Graph(
        {k: box() for k in "smt"}, [Edge("s", "t", key="path")], layout=Blocked()
    )
    scene = compiler.compile_view(diagram)
    _, blocker, _ = nodes(scene, DrawableRectangle)
    (edge,) = nodes(scene, DrawableConnector)
    assert all(
        blocker.bounds.clip_interval(a, b) is None
        for a, b in zip(edge.points, edge.points[1:])
    )


@pytest.mark.parametrize("layout", [TreeLayout(), LayeredLayout()])
def test_feedback_routes_and_labels_without_affecting_topology(compiler, layout):
    class Inspect:
        def layout(self, ctx):
            assert ctx.edges[-1] == LayoutEdge("again", "c", "a", constrain=False)
            assert ctx.topology == ctx.edges[:2]
            return layout.layout(ctx)

    graph = Graph(
        {k: box() for k in "abc"},
        [Edge("a", "b"), Edge("b", "c"), Edge("c", "a", key="again", constrain=False)],
        layout=Inspect(),
        annotations=[Label(PathAnchor("again"), "Retry")],
    )
    scene = compiler.compile_view(graph)
    a, b, c = [n.bounds for n in nodes(scene, DrawableRectangle)]
    assert a.x == b.x == c.x
    assert c.y - b.y == b.y - a.y == pt(56)
    link = nodes(scene, DrawableConnector)[-1]
    assert all(
        b.clip_interval(p, q) is None for p, q in zip(link.points, link.points[1:])
    )
    assert nodes(scene, DrawableText)[0].text == "Retry"


def test_nonconstraining_edges_still_validate(compiler):
    with pytest.raises(TypeError, match="constrain"):
        Edge("a", "b", constrain=0)
    with pytest.raises(ValueError, match="Unknown graph node"):
        Graph({"a": box()}, [Edge("a", "b", constrain=False)], layout=TreeLayout())


def test_layout_nodes_own_local_keys_and_annotation_lookups(compiler):
    part = Annotated(
        HStack(box().key("pin"), box().key("out"), spacing=pt(30)),
        Connector("pin", "out", key="wire"),
    )
    graph = Graph(
        {"pin": part, "target": part},
        [Edge("pin", "target", key="wire")],
        layout=TreeLayout(),
    )
    scene = compiler.compile_view(graph)
    main, first, second = nodes(scene, DrawableConnector)
    assert len({link.identity for link in (main, first, second)}) == 3
    assert first.points[0].y < main.points[0].y < main.points[1].y < second.points[0].y


def test_node_keys_do_not_leak_to_graph_annotations(compiler):
    graph = Graph(
        {"a": HStack(box().key("pin"))},
        layout=TreeLayout(),
        annotations=[Label(Anchor("pin"), "private")],
    )
    with pytest.raises(ValueError, match="Unknown key 'pin'"):
        compiler.compile_view(graph)


def test_node_exported_anchors_remain_addressable(compiler):
    from deckkit.canvas import Rect
    from deckkit.views import Canvas

    port = Canvas(
        lambda context, size: (Rect(Bounds(pt(2), pt(3), pt(5), pt(7)), key="port"),)
    )
    graph = Graph(
        {"a": port, "b": box()},
        [Edge(Anchor.descendant("a", "port", RelativePoint.right), "b")],
        layout=ExplicitLayout({"a": point(30, 40), "b": point(140, 40)}),
    )
    (edge,) = nodes(compiler.compile_view(graph), DrawableConnector)
    assert edge.points[0] == point(37, 46.5)


@pytest.mark.parametrize(
    "layout",
    [
        TreeLayout(),
        LayeredLayout(direction="right"),
        ExplicitLayout({"a": point(40, 80), "b": point(190, 80)}),
    ],
)
def test_parallel_edges_have_stable_separate_routes(compiler, layout):
    def build(show):
        graph = Graph(
            {"a": box(), "b": box()},
            [Edge("a", "b", key=str(i), visible=i != 1 or show) for i in range(3)],
            layout=layout,
        )
        return [
            e.points for e in nodes(compiler.compile_view(graph), DrawableConnector)
        ]

    first, middle, last = build(True)
    assert len(middle) == 2
    assert first != last and len(first) == len(last) == 3
    assert build(False) == [first, last]


def test_long_parallel_edges_have_separate_clear_channels(compiler):
    graph = Graph(
        {k: box() for k in "abc"},
        [Edge("a", "b"), Edge("b", "c"), Edge("a", "c"), Edge("a", "c")],
        layout=LayeredLayout(),
    )
    scene = compiler.compile_view(graph)
    one, two = nodes(scene, DrawableConnector)[-2:]
    assert one.points[1].x != two.points[1].x
    middle = nodes(scene, DrawableRectangle)[1].bounds
    for edge in (one, two):
        assert all(
            middle.clip_interval(a, b) is None
            for a, b in zip(edge.points, edge.points[1:])
        )


@pytest.mark.parametrize(
    "layout", [TreeLayout(), LayeredLayout(), ExplicitLayout({"x": point(50, 50)})]
)
def test_loops_are_editable_labelable_and_separate(compiler, layout):
    graph = Graph(
        {"x": box()},
        [
            Edge("x", "x", key=k, constrain=isinstance(layout, ExplicitLayout))
            for k in ("one", "two")
        ],
        layout=layout,
        annotations=[Label(PathAnchor("one"), "Loop")],
    )
    scene = compiler.compile_view(graph)
    box_bounds = nodes(scene, DrawableRectangle)[0].bounds
    one, two = nodes(scene, DrawableConnector)
    assert one.points != two.points
    for edge in (one, two):
        assert len(edge.points) == 5
        assert edge.points[0] != edge.points[-1]
        assert all(
            box_bounds.clip_interval(a, b) is None
            for a, b in zip(edge.points, edge.points[1:])
        )
    assert nodes(scene, DrawableText)[0].text == "Loop"
    assert (
        len(
            ElementTree.fromstring(svg.render(scene.drawable)).findall(".//{*}polyline")
        )
        == 2
    )


def test_parallel_routes_can_pass_on_opposite_sides_of_blocker(compiler):
    graph = Graph(
        {k: box() for k in "abc"},
        [Edge("a", "c"), Edge("a", "c")],
        layout=ExplicitLayout(
            {"a": point(30, 40), "b": point(120, 40), "c": point(210, 40)}
        ),
    )
    scene = compiler.compile_view(graph)
    first, second = nodes(scene, DrawableConnector)
    bounds = nodes(scene, DrawableRectangle)[1].bounds
    assert min(p.y for p in first.points) < bounds.y
    assert max(p.y for p in second.points) > bounds.y + bounds.height


def test_automatic_side_detour_removes_unnecessary_diagonal_legs(compiler):
    graph = Graph(
        {"a": box(160, 42), "b": box(125, 42), "c": box(190, 42)},
        [
            Edge(
                Anchor("c", RelativePoint.top),
                Anchor("b", RelativePoint.left),
                route=Automatic(pt(16)),
                gap=pt(2),
            )
        ],
        layout=ExplicitLayout(
            {"a": point(120, 50), "b": point(120, 121), "c": point(350, 50)}
        ),
    )
    scene = compiler.compile_view(graph)
    (edge,) = nodes(scene, DrawableConnector)
    assert len(edge.points) == 5
    for a, b in zip(edge.points, edge.points[1:]):
        assert a.x == b.x or a.y == b.y
        assert all(
            rect.bounds.clip_interval(a, b) is None
            for rect in nodes(scene, DrawableRectangle)
        )


def test_group_measures_members_locally_and_exports_their_frames(compiler):
    members = {0: box(10, 10), "last": box(20, 20)}
    group = NodeGroup(
        members,
        layout=StackLayout("vertical", spacing=pt(4)),
        padding=pt(3),
        background=Rectangle(),
    )
    members.clear()
    graph = Graph(
        {"a": group, "b": group},
        [
            Edge(
                Anchor.descendant("a", "last"),
                Anchor.descendant("b", "0"),
                route="straight",
            )
        ],
        layout=Row(),
    )
    scene = compiler.compile_view(graph)
    background, first, last, other, target, _ = nodes(scene, DrawableRectangle)
    assert (background.bounds.width, background.bounds.height) == (pt(26), pt(40))
    assert first.bounds.center == point(8, 18)
    assert last.bounds.center == point(13, 37)
    assert other.bounds.center == point(99, 30)
    assert nodes(scene, DrawableConnector)[0].points == (
        last.bounds.center,
        target.bounds.center,
    )


def test_group_checks_names_and_layout():
    with pytest.raises(ValueError, match="at least one"):
        NodeGroup({})
    with pytest.raises(ValueError, match="Duplicate graph key"):
        NodeGroup({"0": "a", 0: "b"})
    with pytest.raises(ValueError, match="padding"):
        NodeGroup({"a": "x"}, padding=pt(-1))
    with pytest.raises(TypeError, match="layout"):
        NodeGroup({"a": "x"}, layout=TreeLayout())


def test_member_ports_preserve_topology_and_use_measured_bounds(compiler):
    source = Port(0, 1, side="right", offset_y=pt(3))
    target = Port(1, side="left", offset_y=pt(-2))

    class Inspect(Row):
        def layout(self, context):
            (link,) = context.topology
            assert (link.source, link.target) == ("0", "1")
            assert (link.source_port, link.target_port) == (source, target)
            return super().layout(context)

    group = NodeGroup({0: box(10), 1: box(20)}, padding=pt(4))
    graph = Graph({0: group, 1: group}, [Edge(source, target)], layout=Inspect())
    assert nodes(compiler.compile_view(graph), DrawableConnector)[0].points == (
        point(40, 33),
        point(104, 28),
    )
    other = Graph(
        {"a": group, "b": group}, [Edge(Port("a", 1), Port("b", 0))], layout=Row()
    )
    assert nodes(compiler.compile_view(other), DrawableConnector)[0].points == (
        point(40, 30),
        point(108, 30),
    )


def test_automatic_member_routes_avoid_siblings_and_distinguish_ports(compiler):
    group = NodeGroup({"a": box(), "b": box()})
    link = Edge(Port("g", "a"), "target")
    graph = Graph(
        {"g": group, "target": box()},
        [
            Edge(Port("g", "b"), "target"),
            link,
            Edge(Port("g", "a"), Port("g", "b"), constrain=False),
        ],
        layout=Row(),
    )
    assert graph.edges[1].key == Graph(graph.nodes, [link], layout=Row()).edges[0].key
    scene = compiler.compile_view(graph)
    direct, around, internal = nodes(scene, DrawableConnector)
    assert direct.points == (point(86, 30), point(146, 30))
    assert internal.points == (point(40, 30), point(46, 30))
    _, sibling, _ = nodes(scene, DrawableRectangle)
    assert len(around.points) > 2
    for a, b in zip(around.points, around.points[1:]):
        assert sibling.bounds.clip_interval(a, b) is None


def test_ports_reject_unknown_sides_and_members(compiler):
    with pytest.raises(ValueError, match="port side"):
        Port("g", side="diagonal")
    with pytest.raises(ValueError, match="Unknown member 'bad'.*'g'"):
        compiler.compile_view(
            Graph(
                {"g": NodeGroup({"a": box()})},
                [Edge(Port("g", "bad"), "g")],
                layout=Row(),
            )
        )


def test_reserved_layout_and_visible_enclosure_use_distinct_bounds(compiler):
    measured = []

    class Inspect(Row):
        def layout(self, context):
            group = context.nodes["g"]
            assert isinstance(group, NodeGeometry)
            assert not context.nodes["start"].members
            assert context.nodes["start"].reserved == context.nodes["start"].enclosure
            measured.append(group)
            return super().layout(context)

    def build(show, enclosure):
        group = NodeGroup(
            {"early": box(40, 40).hidden(when=not show), "last": box(20, 10)},
            padding=pt(5),
            background=Rectangle(),
            enclosure=enclosure,
        )
        graph = Graph(
            {"start": box(), "g": group},
            [
                Edge("start", "g"),
                Edge("start", Port("g", side="top"), route="straight"),
            ],
            annotations=[Label(Port("g", side="right"), box(2, 2))],
            layout=Inspect(),
        )
        scene = compiler.compile_view(graph)
        straight, top = nodes(scene, DrawableConnector)
        _, border, *_, last, label = nodes(scene, DrawableRectangle)
        assert straight.points[-1] == Point(border.bounds.x, pt(30))
        assert top.points[-1] == Point(border.bounds.center.x, border.bounds.y)
        assert label.bounds.center == Point(
            border.bounds.x + border.bounds.width, pt(30)
        )
        return border.bounds, last.bounds

    before, last = build(False, "visible")
    after, expanded = build(True, "visible")
    reserved, _ = build(False, "reserved")
    assert last == expanded
    assert before == Bounds(pt(146), pt(20), pt(30), pt(20))
    assert after == reserved == Bounds(pt(100), pt(5), pt(76), pt(50))
    first, second, third = measured
    assert first.members["early"].bounds == second.members["early"].bounds
    assert not first.members["early"].visible and second.members["early"].visible
    assert first.members["last"] == third.members["last"]
    assert first.visible == first.enclosure == third.visible
    assert third.enclosure == first.reserved == second.visible


def test_reflow_and_empty_groups_keep_hidden_ports_resolvable(compiler):
    for reserve in (False, True):
        for empty in (False, True):
            group = NodeGroup(
                {"a": box().hidden(), "b": box(12).hidden(when=empty)},
                reserve_hidden=reserve,
                enclosure="visible",
                background=Rectangle(),
            )
            graph = Graph(
                {"g": group, "t": box()},
                [Edge(Port("g", "a"), "t", visible=False)],
                layout=Row(),
            )
            scene = compiler.compile_view(graph)
            *group_shapes, target = nodes(scene, DrawableRectangle)
            assert len(group_shapes) == (0 if empty else 2)
            size = 58 if reserve else 0 if empty else 12
            assert target.bounds.x == pt(size + 60)
            if not empty:
                assert group_shapes[0].bounds.x == pt(size - 12)


def test_router_uses_enclosure_for_unrelated_group_obstacles(compiler):
    def path(enclosure):
        group = NodeGroup(
            {"a": box().hidden(), "b": box()},
            layout=StackLayout("vertical", spacing=pt(20)),
            enclosure=enclosure,
        )
        scene = compiler.compile_view(
            Graph(
                {"a": box(), "g": group, "b": box()},
                [Edge("a", "b")],
                layout=ExplicitLayout(
                    {"a": point(20, 20), "g": point(100, 40), "b": point(180, 20)}
                ),
            )
        )
        return nodes(scene, DrawableConnector)[0].points

    assert path("visible") == (point(40, 20), point(160, 20))
    assert len(path("reserved")) > 2


def test_visible_group_spans_disjoint_members_independent_of_paint_order(compiler):
    from dataclasses import replace

    class Reversed:
        def measure(self, proposal, children, context):
            content = StackLayout("vertical", spacing=pt(8)).measure(
                proposal, children, context
            )
            return replace(content, placements=tuple(reversed(content.placements)))

    group = NodeGroup(
        {"a": box(20, 10), "b": box(60, 30).hidden(), "c": box(10, 10)},
        layout=Reversed(),
        enclosure="visible",
        padding=pt(5),
        background=Rectangle(),
    )
    scene = compiler.compile_view(
        Graph(
            {"g": group},
            layout=Row(),
            annotations=[Label(Port("g", "a", side="left"), box(2, 2))],
        )
    )
    border, last, first, label = nodes(scene, DrawableRectangle)
    assert (border.bounds.width, border.bounds.height) == (pt(30), pt(76))
    assert first.bounds.y + pt(56) == last.bounds.y
    assert label.bounds.center == Point(first.bounds.x, first.bounds.center.y)


@pytest.mark.parametrize("route", ["straight", Automatic(), "orthogonal"])
def test_distribute_repeated_ports_at_both_ends_keeps_hidden_slots(compiler, route):
    left = Port(0, "op", attachment=Distributed("right"))
    right = Port(1, attachment=Distributed("left"))

    def build(show):
        graph = Graph(
            {0: NodeGroup({"op": box(40, 48)}, padding=pt(4)), 1: box(40, 48)},
            [
                Edge(left, right, key=f"link-{i}", route=route, visible=show or i != 1)
                for i in range(3)
            ],
            layout=Row(),
        )
        return [
            d.points for d in nodes(compiler.compile_view(graph), DrawableConnector)
        ]

    full = build(True)
    assert full == [(point(44, y), point(108, y)) for y in (14, 30, 46)]
    assert build(False) == [full[0], full[2]]


def test_distributed_ports_order_by_neighbor_even_for_reversed_input(compiler):
    port = Port("center", attachment=Distributed("bottom"), offset_y=pt(2))
    graph = Graph(
        {"center": box(90), "left": box(), "right": box(), "middle": box()},
        [
            Edge(port, "right", route="straight"),
            Edge("left", port, route="straight"),
            Edge(Port("center", side="bottom"), "middle", route="straight"),
        ],
        layout=ExplicitLayout(
            {
                "center": point(100, 20),
                "right": point(180, 120),
                "left": point(20, 120),
                "middle": point(100, 120),
            }
        ),
    )
    right, left, fixed = nodes(compiler.compile_view(graph), DrawableConnector)
    assert right.points[0] == point(122.5, 32)
    assert left.points[-1] == point(77.5, 32)
    assert fixed.points[0] == point(100, 30)


def test_distribution_uses_visible_enclosure_and_member_geometry(compiler):
    target = Port("t", attachment=Distributed("top"))
    graph = Graph(
        {
            "s": NodeGroup({"a": box(), "b": box()}),
            "t": NodeGroup({"a": box().hidden(), "b": box()}, enclosure="visible"),
        },
        [
            Edge(Port("s", name, attachment=Distributed("bottom")), target)
            for name in ("b", "a")
        ],
        layout=ExplicitLayout({"s": point(43, 10), "t": point(43, 100)}),
    )
    b, a = nodes(compiler.compile_view(graph), DrawableConnector)
    assert b.points == (point(66, 20), point(76, 90))
    assert a.points == (point(20, 20), point(56, 90))


def test_distributed_ports_order_by_first_guide(compiler):
    class Guides:
        def layout(self, context):
            return GraphLayoutResult(
                {"a": point(60, 20), "b": point(60, 140)},
                {"left": (point(20, 70),), "right": (point(100, 70),)},
            )

    graph = Graph(
        {k: box() for k in "ab"},
        [
            Edge(Port("a", attachment=Distributed("bottom")), "b", key=k)
            for k in ("right", "left")
        ],
        layout=Guides(),
    )
    right, left = nodes(compiler.compile_view(graph), DrawableConnector)
    assert right.points[0] == point(70, 30)
    assert left.points[0] == point(50, 30)


def test_distributed_ports_require_an_unambiguous_side():
    with pytest.raises(ValueError, match="either"):
        Port("a", attachment=Boundary(), side="left")
    with pytest.raises(ValueError, match="along its side"):
        Port("a", attachment=Distributed("left"), offset_y=pt(5))
    with pytest.raises(ValueError, match="between"):
        Side("top", at=1.1)


@pytest.mark.parametrize("direction", ["down", "up", "left", "right"])
def test_align_member_port_and_offset_port_with_clearance(compiler, direction):
    vertical = direction in ("down", "up")
    side = {"down": "bottom", "up": "top", "left": "left", "right": "right"}
    opposite = {"down": "top", "up": "bottom", "left": "right", "right": "left"}
    source = Port(0, 0, side=side[direction])
    target = Port(
        1,
        side=opposite[direction],
        offset_x=pt(5 if vertical else 0),
        offset_y=pt(0 if vertical else 5),
    )
    group = NodeGroup(
        {0: box(20, 20), "next": box(80, 80)},
        layout=StackLayout("horizontal" if vertical else "vertical", spacing=pt(8)),
        padding=pt(4),
        background=Rectangle(),
    )
    graph = Graph(
        {0: group, 1: box(30, 30), 2: box(50, 50), 3: box(30, 30)},
        [Edge(source, target), Edge(0, 2), Edge(1, 3)],
        layout=LayeredLayout(
            direction=direction,
            node_spacing=pt(17),
            constraints=[
                Align(source, target),
                Align(1, 3),
                LayerOrder(2, 1),
            ],
        ),
    )
    scene = compiler.compile_view(graph)
    border, first, _, child, other, last = [
        d.bounds for d in nodes(scene, DrawableRectangle)
    ]
    axis = "x" if vertical else "y"
    start, end = nodes(scene, DrawableConnector)[0].points
    assert getattr(start, axis) == getattr(end, axis) == getattr(first.center, axis)
    assert getattr(first.center, axis) == getattr(child.center, axis) + pt(5)
    assert getattr(child.center, axis) == getattr(last.center, axis)
    assert getattr(child.center, axis) - getattr(other.center, axis) >= pt(57)
    assert getattr(border, axis) >= pt(0)


def test_align_ports_across_visible_enclosures_and_chained_offsets(compiler):
    group = NodeGroup(
        {"a": box(50).hidden(), "b": box(20)},
        enclosure="visible",
        background=Rectangle(),
    )
    graph = Graph(
        {"a": group, "b": box(60), "c": box()},
        [Edge("a", "b"), Edge("b", "c")],
        layout=LayeredLayout(
            constraints=[
                Align(Port("a"), Port("b", side="left")),
                Align(Port("b", side="right"), "c"),
                Align(Port("a"), Port("c", offset_x=pt(-60))),
            ]
        ),
    )
    border, _, middle, end = [
        d.bounds for d in nodes(compiler.compile_view(graph), DrawableRectangle)
    ]
    assert border.center.x == middle.x
    assert end.center.x == middle.x + pt(60)


def test_align_ports_reports_invalid_references_and_conflicts(compiler):
    with pytest.raises(ValueError, match="distinct"):
        Align(0, Port("0", "x"))
    with pytest.raises(ValueError, match="fixed ports"):
        Align(Port("a", attachment=Distributed("bottom")), "b")
    for rules, reason in [
        ([Align("a", "bad")], "unknown node"),
        ([Align(Port("a", "bad"), "b")], "Unknown member"),
        ([Align("b", "c")], "different layers"),
        (
            [Align("a", "b"), Align(Port("a", side="left"), "b")],
            "Conflicting alignments",
        ),
    ]:
        graph = Graph(
            {k: box() for k in "abc"},
            [Edge("a", "b"), Edge("a", "c")],
            layout=LayeredLayout(constraints=rules),
        )
        with pytest.raises(ValueError, match=reason):
            compiler.compile_view(graph)


def test_align_siblings_under_distinct_members_preserves_guide_clearance(compiler):
    source = NodeGroup(
        {"first": box(50), "second": box(50)}, layout=StackLayout(spacing=pt(14))
    )
    left = Port("root", "first", side="bottom")
    right = Port("root", "second", side="bottom")

    def graph(gap):
        return Graph(
            {"root": source, "right": box(), "left": box(), "end": box()},
            [
                Edge(right, "right"),
                Edge(left, "left"),
                Edge("left", "end"),
                Edge("root", "end"),
            ],
            layout=LayeredLayout(
                node_spacing=pt(gap),
                constraints=[Align(left, "left"), Align(right, "right")],
            ),
        )

    scene = compiler.compile_view(graph(24))
    a, b, y, x, _ = [d.bounds for d in nodes(scene, DrawableRectangle)]
    assert a.center.x == x.center.x
    assert b.center.x == y.center.x
    assert x.x + x.width + pt(24) == y.x
    for link in nodes(scene, DrawableConnector)[:2]:
        assert link.points[0].x == link.points[-1].x
    with pytest.raises(ValueError, match="spacing"):
        compiler.compile_view(graph(25))


@pytest.mark.parametrize(
    "wrap",
    [
        lambda g: g.padding(pt(7)),
        lambda g: g.frame(width=pt(140), height=pt(75)),
        lambda g: g.offset(x=pt(11), y=pt(3)),
        lambda g: g.overlay(box(3, 3).key("m")),
        lambda g: g.background(box(3, 3)),
        lambda g: g.padding(pt(4)).frame(width=pt(160)).offset(x=pt(7)),
    ],
)
def test_wrappers_forward_member_and_enclosure_geometry(compiler, wrap):
    g = NodeGroup(
        {"m": box(32), "n": box().hidden()},
        padding=pt(5),
        background=Rectangle(),
        enclosure="visible",
    )
    p = Port("a", "m", side="bottom")
    graph = Graph(
        {"a": wrap(g), "b": box()},
        [Edge(p, Port("b", side="top"))],
        layout=LayeredLayout(constraints=[Align(p, "b")]),
        annotations=[Label(Port("a", side="left"), box(2, 2))],
    )
    scene = compiler.compile_view(graph)
    rects = {r.bounds.width: r.bounds for r in nodes(scene, DrawableRectangle)}
    a, b = nodes(scene, DrawableConnector)[0].points
    assert a.x == b.x == rects[pt(32)].center.x
    assert a.y == rects[pt(32)].y + pt(20)
    assert rects[pt(2)].center.x == rects[pt(42)].x


def test_rotate_member_export(compiler):
    g = NodeGroup({"m": box(40, 20), "n": box(40, 20)}).rotation(90)
    graph = Graph(
        {"g": g, "t": box()},
        [Edge(Port("g", "m", side="right"), "t", route="straight")],
        layout=ExplicitLayout({"g": point(50, 70), "t": point(160, 47)}),
    )
    assert nodes(compiler.compile_view(graph), DrawableConnector)[0].points[0] == point(
        60, 47
    )


@pytest.mark.parametrize("align", [False, True])
def test_removed_member_is_unavailable_for_visible_links_or_alignment(compiler, align):
    port = Port("g", "removed")
    group = NodeGroup({"a": box(), "removed": box().hidden()}, reserve_hidden=False)
    layout = LayeredLayout(constraints=[Align(port, "b")] if align else [])
    graph = Graph(
        {"g": group, "b": box()}, [Edge(port, "b", visible=not align)], layout=layout
    )
    with pytest.raises(ValueError, match="Unavailable member 'removed'.*'g'"):
        compiler.compile_view(graph)


def test_port_policies_are_replaceable_and_shared_with_fixed_anchors(compiler):
    from dataclasses import replace

    port = replace(Port("a"), attachment=Side("right", at=0.25))
    graph = Graph({"a": box(), "b": box()}, [Edge(port, "b")], layout=Row())
    assert nodes(compiler.compile_view(graph), DrawableConnector)[0].points[0] == point(
        40, 25
    )
    p = Port("a", attachment=Distributed("right"))
    graph = Graph(
        graph.nodes,
        [Edge(p, "b"), Edge(Anchor("a", RelativePoint.right), "b")],
        layout=Row(),
    )
    a, b = nodes(compiler.compile_view(graph), DrawableConnector)
    assert a.points[0] != b.points[0]
    with pytest.raises(ValueError, match="graph edge endpoint"):
        compiler.compile_view(
            Graph(graph.nodes, layout=Row(), annotations=[Label(p, "tag")])
        )


@pytest.mark.parametrize("shift", [-5, 5])
def test_boundary_offsets_move_ray_origin_without_shifting_outline(compiler, shift):
    a = Port("a", offset_x=pt(shift))
    b = Port("b", offset_x=pt(-shift))
    graph = Graph({"a": box(), "b": box()}, [Edge(a, b, gap=pt(2))], layout=Row())
    assert nodes(compiler.compile_view(graph), DrawableConnector)[0].points == (
        point(42, 30),
        point(98, 30),
    )


def test_offset_boundary_intersection_on_diagonal_and_orthogonal_paths(compiler):
    a = Port("a", offset_y=pt(5))
    graph = Graph(
        {"a": box(), "b": box()},
        [Edge(a, "b", route="straight"), Edge(a, "b", route="orthogonal")],
        layout=ExplicitLayout({"a": point(20, 10), "b": point(120, 65)}),
    )
    diagonal, square = nodes(compiler.compile_view(graph), DrawableConnector)
    assert diagonal.points[0] == point(30, 20)
    assert square.points[0] == point(40, 15)


@pytest.mark.parametrize("shift", [-1, 0, 1])
def test_distribution_respects_fixed_link_order_even_in_narrower_half(compiler, shift):
    graph = Graph(
        {"p": box(100), "x": box(), "y": box()},
        [
            Edge(Port("p", side="bottom", offset_x=pt(shift)), Port("x", side="top")),
            Edge(Port("p", attachment=Distributed("bottom")), Port("y", side="top")),
        ],
        layout=ExplicitLayout(
            {"p": point(100, 50), "x": point(100, 150), "y": point(180, 150)}
        ),
    )
    fixed, free = nodes(compiler.compile_view(graph), DrawableConnector)
    assert free.points[0].x > fixed.points[0].x
    assert free.points[-1].x > fixed.points[-1].x


def test_distribution_policy_pitch_inset_and_declared_order(compiler):
    def build(size):
        port = Port(
            "p",
            attachment=Distributed(
                "bottom", inset=pt(4), spacing=pt(12), order="declared"
            ),
        )
        graph = Graph(
            {"p": box(size), "x": box(), "y": box()},
            [Edge(port, "y"), Edge(port, "x")],
            layout=ExplicitLayout(
                {"p": point(100, 50), "x": point(60, 150), "y": point(140, 150)}
            ),
        )
        return [
            d.points[0].x
            for d in nodes(compiler.compile_view(graph), DrawableConnector)
        ]

    assert build(100) == [pt(94), pt(106)]
    assert build(24) == [pt(96), pt(104)]
    assert build(8) == [pt(99), pt(101)]


@pytest.mark.parametrize("reverse", [True, False])
@pytest.mark.parametrize("fixed", [True, False])
def test_feedback_leaves_enclosure_and_avoids_members(compiler, reverse, fixed):
    group = NodeGroup({"m": box(), "n": box()}, background=Rectangle(), padding=pt(5))
    a = Port("g", "n", side="right" if fixed else None)
    b = Port("g", side="top" if fixed else None)
    graph = Graph(
        {"g": group},
        [Edge(b, a, constrain=False) if reverse else Edge(a, b, constrain=False)],
        layout=LayeredLayout(),
    )
    scene = compiler.compile_view(graph)
    border, *members = [d.bounds for d in nodes(scene, DrawableRectangle)]
    pts = nodes(scene, DrawableConnector)[0].points
    if reverse:
        pts = pts[::-1]
    assert len(pts) >= 4 and pts[0] != pts[-1]
    assert all(not border.contains(Bounds(p.x, p.y, pt(0), pt(0))) for p in pts[1:-1])
    assert all(
        m.clip_interval(a, b) is None for a, b in zip(pts, pts[1:]) for m in members
    )
    if fixed:
        assert pts[0].x == members[-1].x + members[-1].width
        assert pts[-1].y == border.y


def test_align_keys_choose_reserved_centers_and_ports_choose_enclosures(compiler):
    group = NodeGroup(
        {"a": box().hidden(), "b": box()}, enclosure="visible", background=Rectangle()
    )
    graph = Graph(
        {"g": group, "first": box(), "last": box()},
        [Edge("g", "first"), Edge("first", "last")],
        layout=LayeredLayout(
            constraints=[Align("g", "first"), Align(Port("g"), "last")]
        ),
    )
    border, _, first, last = [
        r.bounds for r in nodes(compiler.compile_view(graph), DrawableRectangle)
    ]
    assert last.center.x == border.center.x == first.center.x + pt(23)


@pytest.mark.parametrize("direction", ["right", "down", "up", "left"])
def test_interleaved_sibling_between_fixed_ports(compiler, direction):
    vertical = direction in ("down", "up")

    def build(size):
        parent = NodeGroup(
            {"a": box(120, 120), "b": box(120, 120)},
            layout=StackLayout("horizontal" if vertical else "vertical", spacing=pt(6)),
        )
        return compiler.compile_view(
            Graph(
                {"p": parent, "x": box(20, 20), "y": box(20, 20), "z": box(size, size)},
                [Edge("p", k) for k in "xyz"],
                layout=LayeredLayout(
                    direction=direction,
                    node_spacing=pt(10),
                    constraints=[
                        Align(Port("p", "a"), "x"),
                        Align(Port("p", "b"), "y"),
                        LayerOrder("x", "z", "y"),
                    ],
                ),
            )
        )

    a, b, x, y, z = [
        getattr(d.bounds.center, "x" if vertical else "y")
        for d in nodes(build(86), DrawableRectangle)
    ]
    assert a == x < z < y == b
    assert z - x == y - z == pt(63)
    with pytest.raises(ValueError, match="spacing"):
        build(87)


def test_resolved_endpoint_labels_follow_individual_slots_before_gap(compiler):
    send = Port("a", attachment=Distributed("right"))
    graph = Graph(
        {"a": box(), "b": box()},
        [Edge(send, "b", key=i, route="straight", gap=pt(3)) for i in (0, 1)],
        layout=Row(),
        annotations=[Label(EdgeEndpoint(i, "start"), box(2, 2)) for i in (0, 1)]
        + [Label(EdgeEndpoint(0, "end", offset_x=pt(5)), box(2, 2))],
    )
    scene = compiler.compile_view(graph)
    _, _, first, second, target = nodes(scene, DrawableRectangle)
    assert first.bounds.center == point(40, 25)
    assert second.bounds.center == point(40, 35)
    assert target.bounds.center.x == pt(105)
    assert nodes(scene, DrawableConnector)[0].points[0].x > first.bounds.center.x
    with pytest.raises(ValueError, match="endpoint"):
        EdgeEndpoint("edge", "middle")


def test_connector_can_reference_later_resolved_endpoint(compiler):
    scene = compiler.compile_view(
        Annotated(
            HStack(box().key("a"), box().key("b"), spacing=pt(60)),
            Connector(EdgeEndpoint("link", "start"), EdgeEndpoint("link", "end")),
            Connector("a", "b", gap=pt(3), key="link"),
        )
    )
    first, second = nodes(scene, DrawableConnector)
    assert first.points == (point(40, 10), point(100, 10))
    assert second.points == (point(43, 10), point(97, 10))


def test_hidden_endpoint_label_skips_an_unavailable_route(compiler):
    group = NodeGroup({"removed": box().hidden(), "m": box()}, reserve_hidden=False)

    def render(visible):
        return compiler.compile_view(
            Graph(
                {"g": group, "b": box()},
                [Edge(Port("g", "removed"), "b", visible=False, key="line")],
                layout=Row(),
                annotations=[
                    Label(EdgeEndpoint("line", "start"), "mark", visible=visible)
                ],
            )
        )

    assert not nodes(render(False), DrawableText)
    with pytest.raises(ValueError, match="unavailable attachment"):
        render(True)


@pytest.mark.parametrize("route", ["straight", Automatic()])
def test_member_visibility_keeps_distributed_slots_and_dependent_labels(
    compiler, route
):
    def render(show):
        group = (
            NodeGroup(
                {"base": box(), "new": box().hidden(when=not show)},
            )
            .padding(pt(4))
            .frame(width=pt(120))
        )
        target = Port("t", attachment=Distributed("left", order="declared"))
        return compiler.compile_view(
            Graph(
                {"g": group, "t": box()},
                [
                    Edge(Port("g", name, side="right"), target, key=name, route=route)
                    for name in ("new", "base")
                ],
                layout=Row(),
                annotations=[
                    Label(EdgeEndpoint("new", "end"), "slot"),
                    Label(PathAnchor("new"), "path"),
                    Label(Port("g", "new"), "member"),
                    Label(Port("g", "new"), "forced", visible=True),
                    Label(Port("g"), "group"),
                ],
            )
        )

    before, after = render(False), render(True)
    (fixed,) = nodes(before, DrawableConnector)
    new, unchanged = nodes(after, DrawableConnector)
    assert fixed.points == unchanged.points
    assert new.end != unchanged.end
    assert {d.text for d in nodes(before, DrawableText)} == {"group", "forced"}
    assert {d.text for d in nodes(after, DrawableText)} == {
        "group",
        "forced",
        "member",
        "slot",
        "path",
    }
    assert before.drawable.children[0].bounds == after.drawable.children[0].bounds


@pytest.mark.parametrize(
    "group",
    [
        NodeGroup({"m": box().hidden()}, enclosure="visible"),
        NodeGroup({"m": box()}).hidden().padding(pt(4)),
        NodeGroup({"m": box()}).hidden(),
    ],
)
def test_hidden_group_suppresses_member_and_whole_node_edges(compiler, group):
    scene = compiler.compile_view(
        Graph(
            {"g": group, "t": box()},
            [Edge("g", "t"), Edge(Port("g", "m"), "t"), Edge("g", "t", visible=True)],
            layout=Row(),
        )
    )
    assert len(nodes(scene, DrawableConnector)) == 1


def test_removed_port_suppresses_inherited_annotations_without_inventing_geometry(
    compiler,
):
    group = NodeGroup({"removed": box().hidden(), "m": box()}, reserve_hidden=False)
    port = Port("g", "removed")

    def diagram(*extra):
        return Graph(
            {"g": group, "b": box()},
            [Edge(port, "b", key="missing")],
            layout=Row(),
            annotations=[
                Label(Anchor("caption"), "follows caption"),
                Label(PathAnchor("missing"), "caption", key="caption"),
                Label(EdgeEndpoint("missing", "start"), "endpoint"),
                Label(port, "direct"),
                Connector(port, Anchor("b")),
                *extra,
            ],
        )

    scene = compiler.compile_view(diagram())
    assert not nodes(scene, DrawableConnector)
    assert not nodes(scene, DrawableText)
    with pytest.raises(ValueError, match="unavailable attachment"):
        compiler.compile_view(diagram(Label(port, "forced", visible=True)))
    with pytest.raises(ValueError, match="unavailable attachment"):
        compiler.compile_view(diagram(Label(Anchor("caption"), "forced", visible=True)))


def test_unavailable_path_in_nested_annotation_scope(compiler):
    group = NodeGroup({"removed": box().hidden(), "m": box()}, reserve_hidden=False)
    content = HStack(group.key("g"), box().key("b"), spacing=pt(60))
    inner = Annotated(content, Connector(Port("g", "removed"), "b", key="line"))

    def render(visible):
        return compiler.compile_view(
            Annotated(inner, Label(PathAnchor("line"), "caption", visible=visible))
        )

    assert not nodes(render(None), DrawableText)
    with pytest.raises(ValueError, match="unavailable attachment"):
        render(True)


@pytest.mark.parametrize("reserve, width", [(False, 30), (True, 170)])
def test_unreserved_member_subtree_does_not_affect_shared_widths(
    compiler, reserve, width
):
    from deckkit.layout import SharedWidthGroup
    from deckkit.layout.policies import SharedWidthLayout
    from deckkit.views import LayoutView, VStack

    group = SharedWidthGroup()

    class Marker(LayoutView):
        def resolve_layout(self, lookup):
            return SharedWidthLayout(group)

    row = NodeGroup(
        {"old": Marker(box(170)).hidden(), "new": box(15)}, reserve_hidden=reserve
    )
    scene = compiler.compile_view(
        VStack(row, Marker(box(30)).key("other")), inspect=True
    )
    assert scene.layout.find(key="other").bounds.width == pt(width)


@pytest.mark.parametrize("trace", [False, True])
def test_group_layout_delegates_shared_width_to_participating_members(compiler, trace):
    from deckkit.layout import SharedWidthGroup
    from deckkit.layout.policies import SharedWidthLayout
    from deckkit.views import VStack

    policy = SharedWidthLayout(SharedWidthGroup())

    def row(width):
        return NodeGroup(
            {"old": box(170).hidden(), "tag": box(width).hidden(when=not width)},
            layout=policy,
            padding=pt(3),
            background=Rectangle(),
            reserve_hidden=False,
        )

    scene = compiler.compile_view(
        VStack(row(0), row(30), row(60)), inspect=True, trace=trace
    )
    assert [n.bounds.width for n in scene.layout.find_all(view_type=NodeGroup)] == [
        pt(6),
        pt(66),
        pt(66),
    ]


def test_group_combines_member_policy_and_background_inputs(compiler):
    from deckkit.views import FontSizeGroup, Text

    def group(background):
        return FontSizeGroup(
            NodeGroup({"a": box()}, background=background), sizes=[pt(10)]
        )

    with pytest.raises(ValueError, match="no participants"):
        compiler.compile_view(group(Rectangle()))
    compiler.compile_view(group(Text("background").fit_font()))


@pytest.mark.parametrize("member", [None, "tag"])
def test_port_and_visible_member_use_the_complete_transform(compiler, member):
    group = NodeGroup({"tag": box(40, 20)}).rotation(45).rotation(-45)
    graph = Graph(
        {"g": group, "t": box()},
        [Edge(Port("g", member, side="right"), "t", route="straight")],
        layout=ExplicitLayout({"g": point(100, 100), "t": point(210, 100)}),
    )
    scene = compiler.compile_view(graph, inspect=True)
    node = scene.layout.find(key="g")
    assert node.visible_bounds.width == pt(40)
    assert node.anchor(member).bounds.width == pt(40)
    start = nodes(scene, DrawableConnector)[0].points[0]
    assert start.x.points == pytest.approx(120)
    assert start.y.points == pytest.approx(100)


@pytest.mark.parametrize("member", [None, "range"])
@pytest.mark.parametrize("distributed", [False, True])
def test_unavailable_graph_node_skips_routing_but_checks_required_ports(
    compiler, member, distributed
):
    from deckkit.layout import LayoutExports, LayoutPlan, LocalAnchor
    from deckkit.views import LayoutView

    class Placeholder(LayoutView):
        def resolve_layout(self, lookup):
            return self

        def measure(self, proposal, children, context):
            exports = LayoutExports(
                anchor_available=False,
                anchors={"range": LocalAnchor(Bounds(pt(2), pt(2), pt(6), pt(6)))},
            )
            return LayoutPlan.box(pt(40), pt(20), exports=exports)

    port = Port("g", member, attachment=Distributed("right") if distributed else None)

    def diagram(visible=None, alignment=False):
        return Graph(
            {"g": Placeholder(), "t": box()},
            [Edge(port, "t", key="edge", visible=visible)],
            layout=LayeredLayout(constraints=[Align(port, "t")] if alignment else ()),
        )

    scene = compiler.compile_view(diagram(), inspect=True)
    assert not scene.layout.find(key="edge").anchors_available
    with pytest.raises(ValueError, match="Unavailable"):
        compiler.compile_view(diagram(True))
    if not distributed:
        with pytest.raises(ValueError, match="Unavailable"):
            compiler.compile_view(diagram(alignment=True))


@pytest.mark.parametrize("parent_width", [60, 65, 70])
def test_guide_can_move_outside_a_tightly_pinned_interval(compiler, parent_width):
    diagram = Graph(
        {"p": box(parent_width), **{key: box(20) for key in "xzyab"}},
        [Edge("p", k) for k in "xzy"]
        + [Edge("x", "a"), Edge("y", "b"), Edge("p", "a")],
        layout=LayeredLayout(
            ordering="declared",
            node_spacing=pt(10),
            constraints=[
                Align(Port("p", side="left"), "x"),
                Align(Port("p", side="right"), "y"),
            ],
        ),
    )
    scene = compiler.compile_view(diagram)
    p, x, z, y, *_ = [d.bounds for d in nodes(scene, DrawableRectangle)]
    assert p.x == x.center.x < z.center.x < y.center.x == p.x + p.width
    shortcut = nodes(scene, DrawableConnector)[-1]
    for start, end in zip(shortcut.points, shortcut.points[1:]):
        assert all(b.clip_interval(start, end) is None for b in (x, z, y))


@pytest.mark.parametrize("ordering", ["xzwy", "wxzy", "xzyw"])
def test_optional_sibling_moves_outside_pins_while_mandatory_one_stays(
    compiler, ordering
):
    diagram = Graph(
        {"p": box(60), **{k: box(80 if k == "w" else 20) for k in ordering}},
        [Edge("p", k) for k in ordering],
        layout=LayeredLayout(
            node_spacing=pt(10),
            constraints=[
                Align(Port("p", side="left"), "x"),
                Align(Port("p", side="right"), "y"),
                LayerOrder("x", "z", "y"),
            ],
        ),
    )
    scene = compiler.compile_view(diagram)
    p, *others = [d.bounds for d in nodes(scene, DrawableRectangle)]
    positions = {k: box.center.x for k, box in zip(ordering, others)}
    assert positions["x"] == p.x
    assert positions["y"] == p.x + p.width
    assert positions["z"] == p.center.x
    assert positions["w"] <= positions["x"] - pt(60) or positions["w"] >= positions[
        "y"
    ] + pt(60)


def test_overfull_pinned_interval_counts_unordered_occupants(compiler):
    diagram = Graph(
        {key: box(20) for key in range(14)},
        layout=LayeredLayout(
            node_spacing=pt(10),
            constraints=[
                Align(Port(0, offset_x=pt(389)), 13),
                *(LayerOrder(0, i, 13) for i in range(1, 13)),
            ],
        ),
    )
    with pytest.raises(ValueError, match="spacing.*'0'.*'13'.*1 additional"):
        compiler.compile_view(diagram)


def test_rank_cycle_names_actual_edges_instead_of_group_representatives(compiler):
    graph = Graph(
        {k: box() for k in "azb"},
        [Edge("z", "b"), Edge("b", "z")],
        layout=LayeredLayout(constraints=[SameLayer("a", "z")]),
    )
    with pytest.raises(ValueError, match="'z' → 'b' → 'z'|'b' → 'z' → 'b'") as exc:
        compiler.compile_view(graph)
    assert "'a'" not in str(exc.value)


def test_rank_diagnostic_preserves_strongest_parallel_arc(compiler):
    graph = Graph(
        {k: box() for k in "abc"},
        [Edge("b", "c")],
        layout=LayeredLayout(
            constraints=[
                SameLayer("a", "c"),
                LayerGap("a", "b", 4),
                LayerGap("a", "b", 2),
            ]
        ),
    )
    with pytest.raises(ValueError, match="5 layer steps"):
        compiler.compile_view(graph)


def test_order_cycle_shows_real_order_and_alignment_hops(compiler):
    graph = Graph(
        {k: box() for k in "abcd"},
        [Edge("a", "c"), Edge("b", "d")],
        layout=LayeredLayout(
            constraints=[
                Align("a", "c"),
                Align("b", "d"),
                LayerOrder("a", "b"),
                LayerOrder("d", "c"),
            ]
        ),
    )
    with pytest.raises(ValueError, match="Conflicting order") as exc:
        compiler.compile_view(graph)
    assert "'a' → 'b'" in str(exc.value)
    assert "'d' → 'c'" in str(exc.value)


def test_independent_alignment_groups_recover_in_consistent_order(compiler):
    keys = "azwbcdef"
    graph = Graph(
        {k: box(20) for k in keys},
        [Edge("a", "e"), Edge("b", "f")],
        layout=LayeredLayout(
            node_spacing=pt(10),
            constraints=[
                Align(Port("a", offset_x=pt(60)), "b"),
                LayerOrder("a", "z", "b"),
                Align(Port("c", offset_x=pt(30)), "d"),
                Align("a", "f"),
                Align("c", "e"),
            ],
        ),
    )
    a, z, w, b, c, d, e, f = [
        n.bounds.center.x
        for n in nodes(compiler.compile_view(graph), DrawableRectangle)
    ]
    assert a == f and c == e
    assert z - a == b - z == d - c == pt(30)
    row = sorted([a, b, c, d, z, w])
    assert min(y - x for x, y in zip(row, row[1:])) >= pt(30)


@pytest.mark.parametrize(
    "fixed",
    [
        Port("a", side="right"),
        Port("a", attachment=RelativePoint.right),
        Anchor("a", RelativePoint.right),
    ],
)
def test_fixed_side_spellings_reserve_the_same_distributed_slot(compiler, fixed):
    graph = Graph(
        {"a": box(), "b": box()},
        [Edge(Port("a", attachment=Distributed("right")), "b"), Edge(fixed, "b")],
        layout=ExplicitLayout({"a": point(40, 60), "b": point(150, 60)}),
    )
    free, pinned = nodes(compiler.compile_view(graph), DrawableConnector)
    assert free.start.y < pinned.start.y == pt(60)


def test_plain_node_and_default_boundary_port_share_parallel_lanes(compiler):
    graph = Graph(
        {"a": box(), "b": box()},
        [Edge("a", Port("b")), Edge(Port("a"), "b")],
        layout=ExplicitLayout({"a": point(40, 60), "b": point(150, 60)}),
    )
    first, second = nodes(compiler.compile_view(graph), DrawableConnector)
    assert first.start.y < pt(60) < second.start.y


@pytest.mark.parametrize("count", [2, 3, 6])
@pytest.mark.parametrize("transpose", [True, False])
def test_parallel_lanes_stay_between_staggered_endpoint_boxes(
    compiler, count, transpose
):
    def node():
        return box(20, 100) if transpose else box(100, 20)

    graph = Graph(
        {"a": node(), "b": node()},
        [Edge("a", "b") for _ in range(count)],
        layout=ExplicitLayout(
            {
                "a": point(40, 100) if transpose else point(100, 40),
                "b": point(68, 160) if transpose else point(160, 68),
            }
        ),
    )
    scene = compiler.compile_view(graph)
    links = nodes(scene, DrawableConnector)
    assert len({link.points for link in links}) == count
    for link in links:
        for p, q in zip(link.points, link.points[1:]):
            for node in nodes(scene, DrawableRectangle):
                assert node.bounds.clip_interval(p, q) is None


@pytest.mark.parametrize("reverse", [False, True])
def test_feedback_checks_only_the_exposed_leg_at_the_enclosure(compiler, reverse):
    group = NodeGroup({k: box() for k in "abc"}, background=Rectangle(), padding=pt(5))
    member = Port("g", "a")
    graph = Graph(
        {"g": group},
        [Edge("g", member) if reverse else Edge(member, "g")],
        layout=ExplicitLayout({"g": point(150, 80)}),
    )
    scene = compiler.compile_view(graph)
    enclosure, *members = [r.bounds for r in nodes(scene, DrawableRectangle)]
    assert members[1].center == enclosure.center
    pts = nodes(scene, DrawableConnector)[0].points
    if reverse:
        pts = pts[::-1]
    assert enclosure.contains(Bounds(pts[-1].x, pts[-1].y, pt(0), pt(0)))
    assert all(
        m.clip_interval(a, b) is None for a, b in zip(pts, pts[1:]) for m in members
    )


@pytest.mark.parametrize("reverse", [False, True])
@pytest.mark.parametrize("gap", [0, 2, 3, 5])
def test_automatic_route_turns_before_a_close_blocker(compiler, reverse, gap):
    port = Port("a", side="right")
    graph = Graph(
        {k: box() for k in "abc"},
        [Edge("b", port, gap=pt(gap)) if reverse else Edge(port, "b", gap=pt(gap))],
        layout=ExplicitLayout(
            {"a": point(40, 60), "b": point(150, 60), "c": point(84, 60)}
        ),
    )
    scene = compiler.compile_view(graph)
    pts = nodes(scene, DrawableConnector)[0].points
    assert len(pts) > 2
    for a, b in zip(pts, pts[1:]):
        assert all(
            node.bounds.clip_interval(a, b) is None
            for node in nodes(scene, DrawableRectangle)
        )


def test_enclosed_endpoint_requires_an_explicit_route_to_cross_an_obstacle(compiler):
    def graph(route):
        return Graph(
            {"a": box(), "b": box(), "c": box(100, 60)},
            [Edge("a", "b", key="obstructed", route=route)],
            layout=ExplicitLayout(
                {"a": point(60, 60), "b": point(180, 60), "c": point(60, 60)}
            ),
        )

    with pytest.raises(ValueError, match="obstructed.*No clear automatic route"):
        compiler.compile_view(graph(Automatic()))
    (edge,) = nodes(compiler.compile_view(graph("straight")), DrawableConnector)
    assert edge.start == point(80, 60) and edge.end == point(160, 60)

"""Spacing along the primary graph axis includes measured edge captions."""

import pytest

from deckkit.annotations import InlinePath, Label, PathAnchor
from deckkit.constraints import Pin, PositionConflict
from deckkit.geometry import Bounds
from deckkit.graphs import (
    Edge,
    Graph,
    GraphLayoutContext,
    LabelSpace,
    LayeredLayout,
    LayoutEdge,
    NodeGeometry,
    TreeLayout,
)
from deckkit.layout import ProposedSize
from deckkit.units import pt
from deckkit.views import Rectangle


def context(*edges):
    box = Bounds(pt(0), pt(0), pt(30), pt(20))
    return GraphLayoutContext(
        {key: NodeGeometry(box, box, box) for key in "abc"}, edges, ProposedSize()
    )


@pytest.mark.parametrize("policy", [TreeLayout, LayeredLayout])
@pytest.mark.parametrize(
    "direction,dimension,first,second",
    [
        ("down", "y", 80, 56),
        ("up", "y", -80, -56),
        ("right", "x", 110, 66),
        ("left", "x", -110, -66),
    ],
)
def test_measure_space_on_each_edge_only_along_the_layout_axis(
    policy, direction, dimension, first, second
):
    graph = context(
        LayoutEdge("one", "a", "b", label_space=LabelSpace(pt(80), pt(60))),
        LayoutEdge("two", "b", "c", label_space=LabelSpace(pt(3), pt(8))),
        LayoutEdge(
            "return",
            "c",
            "a",
            constrain=False,
            label_space=LabelSpace(pt(800), pt(900)),
        ),
    )
    result = policy(direction).layout(graph)
    a, b, c = [getattr(result.centers[k], dimension) for k in "abc"]
    assert b - a == pt(first)
    assert c - b == pt(second)


def test_long_edge_uses_intervening_depth_and_allows_slack_to_move():
    graph = context(
        LayoutEdge("one", "a", "b"),
        LayoutEdge("two", "b", "c"),
        LayoutEdge("long", "a", "c", label_space=LabelSpace(pt(20), pt(120))),
    )
    initial = LayeredLayout().layout(graph)
    assert initial.centers["c"].y - initial.centers["a"].y == pt(140)
    fixed = [Pin("a", y=pt(0)), Pin("b", y=pt(80))]
    assert (
        not LayeredLayout(constraints=[*fixed, Pin("c", y=pt(140))]).layout(graph).unmet
    )
    with pytest.raises(PositionConflict, match="label space on edge.*long"):
        LayeredLayout(constraints=[*fixed, Pin("c", y=pt(139))]).layout(graph)


def test_edge_space_requires_nonnegative_dimensions():
    with pytest.raises(ValueError, match="nonnegative"):
        LabelSpace(pt(-1), pt(3))
    with pytest.raises(TypeError, match="Length"):
        LabelSpace(pt(3), 4)
    with pytest.raises(TypeError, match="LabelSpace"):
        LayoutEdge("x", "a", "b", label_space=pt(40))


def box(w=20, h=20):
    return Rectangle().frame(width=pt(w), height=pt(h))


@pytest.mark.parametrize("policy", [TreeLayout, LayeredLayout])
@pytest.mark.parametrize("visible", [True, False])
@pytest.mark.parametrize("clearance,span", [(None, 50), (0, 80), (12, 104)])
def test_edge_clearance_accounts_for_measurement_trim_padding_and_visibility(
    compiler, policy, visible, clearance, span
):
    graph = Graph(
        {"a": box(), "b": box()},
        [
            Edge(
                "a",
                "b",
                key="link",
                label_clearance=pt(clearance) if clearance is not None else None,
                gap=pt(6),
            )
        ],
        layout=policy(direction="right", layer_spacing=pt(50)),
        annotations=[
            Label(
                PathAnchor("link"),
                box(60),
                visible=visible,
                placement=InlinePath(padding=pt(4)),
                key="tag",
            )
        ],
    )
    layout = compiler.compile_view(graph, inspect=True).layout
    a, b = layout.find(key="a").bounds, layout.find(key="b").bounds
    label = layout.find(key="tag")
    assert b.x - a.x - a.width == pt(span)
    assert label.bounds.width == pt(60)
    assert label.visible is visible
    assert layout.find(key="link").path.length == pt(span - 12)


def test_custom_layout_receives_largest_span_and_tangent_projection(compiler):
    seen = []

    class Record:
        def layout(self, context):
            seen.append([edge.label_space for edge in context.edges])
            return TreeLayout().layout(context)

    graph = Graph(
        {k: box() for k in "abc"},
        [Edge("a", "b", key=0, label_clearance=pt(5)), Edge("b", "c", key=1)],
        layout=Record(),
        annotations=[
            Label(PathAnchor(0), box(60, 80), rotation="tangent"),
            Label(PathAnchor(0), box(120, 10)),
            Label(PathAnchor(1), box(400, 200)),
        ],
    )
    compiler.compile_view(graph)
    assert seen and all(
        spaces == [LabelSpace(pt(130), pt(110)), None] for spaces in seen
    )


def test_label_clearance_must_be_nonnegative_length():
    with pytest.raises(TypeError, match="Length"):
        Edge("a", "b", label_clearance=10)
    with pytest.raises(ValueError, match="nonnegative"):
        Edge("a", "b", label_clearance=pt(-1))


def test_extra_connector_annotations_are_not_layout_edges(compiler):
    graph = Graph(
        {"a": box(), "b": box()},
        layout=TreeLayout(),
        annotations=[Edge("a", "b", route="straight", label_clearance=pt(0))],
    )
    compiler.compile_view(graph)


def test_unavailable_label_does_not_reject_graph_during_preflight(compiler):
    from deckkit.canvas import CanvasScene, CanvasSize
    from deckkit.graphs import NodeGroup, Port
    from deckkit.views import Canvas

    def render(context, size):
        size.require(width=pt(50))
        return CanvasScene()

    caption = Canvas(render, ideal_size=CanvasSize(pt(30), pt(20)))
    group = NodeGroup({"gone": box().hidden(), "keep": box()}, reserve_hidden=False)
    graph = Graph(
        {"a": group, "b": box()},
        [Edge(Port("a", "gone"), "b", key="link", label_clearance=pt(0))],
        layout=TreeLayout(),
        annotations=[Label(PathAnchor("link"), caption, key="caption")],
    )
    layout = compiler.compile_view(graph, inspect=True).layout
    assert not layout.find(key="caption").anchors_available


@pytest.mark.parametrize("via", ["key", "port", "waypoint", "indirect", "descendant"])
def test_suppressed_edges_drop_reservations_even_through_other_routes(compiler, via):
    from deckkit.annotations import Connector, Polyline
    from deckkit.graphs import NodeGroup, Port
    from deckkit.layout import LayoutExports, LayoutPlan
    from deckkit.views import LayoutView

    class Placeholder(LayoutView):
        def resolve_layout(self, lookup):
            return self

        def measure(self, proposal, children, context):
            return LayoutPlan.box(
                pt(20), pt(20), exports=LayoutExports(anchor_available=False)
            )

    start = Placeholder()
    source = Port("a") if via == "port" else "a"
    route = "straight"
    annotations = [Label(PathAnchor("link"), box(200), key="caption")]
    if via in ("waypoint", "indirect", "descendant"):
        start = NodeGroup({"gone": box().hidden(), "keep": box()}, reserve_hidden=False)
        missing = Port("a", "gone")
        if via == "indirect":
            annotations.append(Connector(missing, "b", key="other"))
            missing = PathAnchor("other")
        if via == "descendant":
            from deckkit.annotations import Anchor
            from deckkit.views import HStack

            annotations.append(
                Label(missing, HStack(box().key("child"), box()), key="helper")
            )
            missing = Anchor("child")
        route = Polyline(missing)
    diagram = Graph(
        {"a": start, "b": box()},
        [
            Edge(
                source,
                "b",
                key="link",
                visible=False,
                route=route,
                label_clearance=pt(5),
            )
        ],
        layout=LayeredLayout("right"),
        annotations=annotations,
    )
    layout = compiler.compile_view(diagram, inspect=True).layout
    assert not layout.find(key="caption").anchors_available
    first = layout.find(key="a").bounds
    assert layout.find(key="b").bounds.x - first.x - first.width == pt(36)


@pytest.mark.parametrize("reverse", [False, True])
def test_each_caption_has_its_own_reservation_dependencies(compiler, reverse):
    from deckkit.graphs import NodeGroup, Port
    from deckkit.layout.policies.annotations import ResolvedLabel

    class Conditional(Label):
        def resolve(self, lookup):
            missing = Port("a", "gone").resolve(lookup).target

            class Plan(ResolvedLabel):
                @property
                def visibility_dependencies(self):
                    return (*super().visibility_dependencies, missing)

            return Plan(self.anchor.resolve(lookup), self.alignment, None, False)

    group = NodeGroup({"gone": box().hidden(), "keep": box()}, reserve_hidden=False)
    labels = [
        Label(PathAnchor("step"), box(100)),
        Conditional(PathAnchor("step"), box(200), key="removed"),
    ]
    view = Graph(
        {"a": group, "b": box()},
        [Edge("a", "b", key="step", label_clearance=pt(10))],
        layout=TreeLayout(direction="right"),
        annotations=labels[::-1] if reverse else labels,
    )
    layout = compiler.compile_view(view, inspect=True).layout
    assert not layout.find(key="removed").anchors_available
    first = layout.find(key="a").bounds
    assert layout.find(key="b").bounds.x - first.x - first.width == pt(120)

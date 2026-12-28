import pytest

from deckkit import Deck
from deckkit.annotations import Connector, Label
from deckkit.geometry import PathGeometry, Point, RelativePoint
from deckkit.graphs import (
    Distributed,
    Edge,
    ExplicitLayout,
    Graph,
    LayeredLayout,
    NodeGroup,
    Port,
)
from deckkit.inspection import (
    DiagnosticCode,
    EdgeConflict,
    LayoutOverlay,
    LayoutSelector,
    minimum_edge_clearance,
    valid_attachments,
)
from deckkit.layout.policies import StackLayout
from deckkit.units import pt
from deckkit.views import HStack, Rectangle, Slide, Text


def inspect(view):
    return Deck([Slide(view)]).inspect().slide(1).state(0)


def test_graph_bindings_follow_real_edges_in_declaration_order():
    port = Port("op", "add", Distributed("bottom"), offset_y=pt(3))
    graph = Graph(
        {"op": NodeGroup({"add": "+"}, padding=pt(10)), 0: "A"},
        [
            Edge(port, 0, key="first", layer="foreground", gap=pt(3)),
            Edge(port, 0, key="second"),
        ],
        annotations=[
            Label(Port("op"), "long caption", key="title"),
            Connector("op", 0, key="arrow"),
        ],
        layout=LayeredLayout(),
    ).key("sample")
    scene = inspect(graph.rotation(22))
    assert not scene.check(valid_attachments(), minimum_edge_clearance())
    result = scene.layout.graph("sample")
    assert result.root.key == "sample"
    assert tuple(result.nodes) == ("op", "0")
    assert tuple(result.edges) == ("first", "second")
    edge = result.edge("first")
    assert edge.source.port == port
    assert edge.target.port == Port("0")
    assert edge.source.anchor == result.node("op").anchor("add")
    assert edge.target.anchor == result.node(0).anchor()
    assert edge.source.point != result.edge("second").source.point
    assert edge.source.assigned.x.points == pytest.approx(edge.source.point.x.points)
    assert edge.source.assigned.y.points == pytest.approx(edge.source.point.y.points)
    assert edge.source.point != edge.path.points[0]
    assert edge.target.assigned is None
    assert edge.target.point != edge.path.points[-1]
    with pytest.raises(TypeError):
        result.nodes["a"] = None


def test_graph_lookup_respects_nested_and_sibling_scopes():
    def pair(view):
        return Graph(
            {"a": view, "b": "B"}, [Edge("a", "b", key="link")], layout=LayeredLayout()
        )

    layout = inspect(
        HStack(pair(pair("A")).key("outer"), pair("A").key("other"))
    ).layout
    with pytest.raises(LookupError, match="found 3"):
        layout.graph()
    outer = layout.graph("outer")
    inner = outer.node("a").graph()
    other = layout.graph("other")
    assert outer.node("a") is inner.root
    for graph in (outer, inner, other):
        assert graph.edge("link").source.anchor == graph.node("a").anchor()
    assert len({g.edge("link").placement.identity for g in layout.graphs()}) == 3


@pytest.mark.parametrize("reserve", [True, False])
def test_reserved_and_unavailable_endpoints(reserve):
    graph = Graph(
        {
            1: NodeGroup({"m": Text("x").hidden(), "y": "y"}, reserve_hidden=reserve),
            2: "x",
        },
        [Edge(Port(1, "m"), Port(2, attachment=Distributed("top")), key=0)],
        layout=LayeredLayout(),
    )
    edge = inspect(graph).layout.graph().edge(0)
    assert edge.placement.hidden
    assert edge.source.port.member == "m"
    assert (edge.source.point is not None) == reserve
    assert (edge.source.anchor is not None) == reserve
    assert edge.target.anchor is not None
    assert (edge.target.assigned is not None) == reserve
    assert (edge.path is not None) == reserve


def obstacle_graph(y, *, hidden=False):
    box = Rectangle().frame(width=pt(20), height=pt(20))
    return Graph(
        {"first": box, "second": box, "obstacle": box.hidden(when=hidden)},
        [Edge("first", "second", route="straight", key="line")],
        layout=ExplicitLayout(
            {
                "first": Point(pt(0), pt(0)),
                "second": Point(pt(100), pt(0)),
                "obstacle": Point(pt(50), pt(y)),
            }
        ),
    )


def test_clearance_uses_visible_nodes_and_scopes():
    scene = inspect(
        HStack(
            obstacle_graph(0).key("hit"),
            obstacle_graph(13).key("near"),
            obstacle_graph(0, hidden=True).key("hidden"),
        )
    )
    assert not scene.check(valid_attachments())
    (issue,) = scene.check(minimum_edge_clearance())
    assert issue.location.key == "line"
    assert issue.details.other == scene.layout.graph("hit").node("obstacle").identity
    assert issue.details.proximity.overlaps
    (issue,) = scene.check(minimum_edge_clearance(pt(4), graph="near"))
    assert issue.details.proximity.distance == pt(3)
    assert not scene.check(minimum_edge_clearance(pt(3), graph="near"))
    assert not scene.check(minimum_edge_clearance(pt(4), graph="hidden"))
    with pytest.raises(ValueError, match="nonnegative"):
        minimum_edge_clearance(pt(-1))


def test_member_departure_can_cross_enclosure_but_not_other_members():
    group = NodeGroup(
        {"top": "A", "below": "B"}, padding=pt(6), layout=StackLayout(axis="vertical")
    )
    graph = Graph(
        {"op": group, "x": "X"},
        [Edge(Port("op", "top", side="bottom"), "x", route="straight", key="link")],
        layout=LayeredLayout(),
    )
    scene = inspect(graph)
    issues = scene.check(minimum_edge_clearance())
    assert len(issues) == 1
    assert "member 'below'" in issues[0].message
    assert issues[0].details.member == "below"
    assert issues[0].details.endpoint is None
    assert not scene.check(valid_attachments())


def test_misrouted_edge_reports_wrong_boundary_and_fixed_slot():
    class Miss:
        def route(self, context):
            return PathGeometry(
                (context.start.bounds.center, context.end.bounds.center)
            )

    graph = Graph(
        {"a": "A", "b": "B"},
        [Edge("a", Port("b", side="top"), route=Miss(), key="bad")],
        layout=LayeredLayout(),
    )
    scene = inspect(graph)
    issues = scene.check(valid_attachments())
    assert [i.details.port.node for i in issues] == ["a", "b"]
    assert [i.details.endpoint for i in issues] == ["source", "target"]
    assert all(i.code == DiagnosticCode.INVALID_ATTACHMENT for i in issues)
    assert issues[0].details.assigned is None
    assert issues[1].details.assigned != issues[1].details.actual
    assert scene.render_svg(overlay=LayoutOverlay(checks=(valid_attachments(),)))


def test_snapshot_detaches_port_and_attachment_subclass_state():
    class CustomPort(Port):
        pass

    class CustomPolicy(Distributed):
        pass

    port = CustomPort("a", attachment=CustomPolicy("bottom"))
    port.state = []
    port.attachment.state = []
    edge = Edge(port, "b", key="link")
    graph = Graph({"a": "A", "b": "B"}, [edge], layout=LayeredLayout())
    value = inspect(graph).layout.graph().edge("link").source.port
    assert type(value) is Port
    assert type(value.attachment) is Distributed
    assert value == Port("a", attachment=Distributed("bottom"))


def test_reentry_evidence_excludes_the_legal_interior_departure():
    from deckkit.geometry import RelativePoint

    class Reenter:
        def route(self, context):
            start = context.start.point
            above = Point(start.x, start.y - pt(30))
            below = Point(start.x, start.y + pt(30))
            return PathGeometry((start, above, below, context.end.point))

    box = Rectangle().frame(width=pt(20), height=pt(20))
    graph = Graph(
        {"a": box, "b": box},
        [
            Edge(
                Port("a", attachment=RelativePoint.center),
                Port("b", side="top"),
                route=Reenter(),
            )
        ],
        layout=LayeredLayout(),
    )
    scene = inspect(graph)
    (issue,) = scene.check(minimum_edge_clearance())
    first, last = issue.details.proximity.intersection
    assert last.y - first.y == pt(20)


def test_port_stability_ignores_gap_but_not_retargeting_at_same_location():
    from deckkit.animation import SlideTimeline
    from deckkit.inspection import stable_path, stable_ports

    class Example(Slide):
        def timeline(self):
            return SlideTimeline.steps(3)

        def body(self, context):
            step = context.state["step"]
            end = "b" if step < 2 else "c"
            return Graph(
                {"a": "A", "b": "B", "c": "B"},
                [
                    Edge(
                        "a", end, key="link", route="straight", gap=pt(3 if step else 0)
                    )
                ],
                layout=ExplicitLayout(
                    {
                        "a": Point(pt(0), pt(0)),
                        "b": Point(pt(90), pt(0)),
                        "c": Point(pt(90), pt(0)),
                    }
                ),
            )

    report = Deck([Example()]).inspect()
    assert report.check(stable_path(key="link", through_step=1))
    (issue,) = report.check(stable_ports(key="link"))
    assert issue.location.step == 2
    assert issue.details.before.source == issue.details.after.source
    assert issue.details.before.target == issue.details.after.target
    assert "target changed from Text 'b' to Text 'c'" in issue.message


def test_port_stability_describes_moved_and_retargeted_member_contacts():
    from deckkit.animation import SlideTimeline
    from deckkit.inspection import stable_ports

    class Example(Slide):
        def timeline(self):
            return SlideTimeline.steps(2)

        def body(self, context):
            step = context.state["step"]
            member = "y" if step else "x"
            return Graph(
                {"a": NodeGroup({"x": "x", "y": "y"}), "b": "B"},
                [Edge(Port("a", member), Port("b", side="left"), key="link")],
                layout=ExplicitLayout(
                    {
                        "a": Point(pt(0), pt(0)),
                        "b": Point(pt(90), pt(10 * step)),
                    }
                ),
            )

    (issue,) = Deck([Example()]).inspect().check(stable_ports(key="link"))
    assert "source changed from anchor 'x'" in issue.message
    assert "to anchor 'y'" in issue.message
    assert "target moved 10 pt down" in issue.message


@pytest.mark.parametrize("attachment", [Distributed("bottom"), "bottom", None])
def test_oblique_member_distinguishes_the_assigned_slot_from_the_outline(attachment):
    port = (
        Port("a", "x", side=attachment)
        if isinstance(attachment, str)
        else Port("a", "x", attachment)
    )
    node = NodeGroup({"x": Rectangle().frame(width=pt(80), height=pt(20))}).rotation(45)
    scene = inspect(
        Graph(
            {"a": node, "b": "B"}, [Edge(port, "b", key="edge")], layout=LayeredLayout()
        )
    )
    contact = scene.layout.graph().edge("edge").source
    assert contact.attached
    assert not scene.check(valid_attachments())
    issues = scene.check(valid_attachments(require_boundary=True))
    if attachment is None:
        assert contact.on_boundary
        assert not issues
    else:
        assert not contact.on_boundary
        (issue,) = issues
        assert "source misses the outline of node 'a' member 'x'" in issue.message


@pytest.mark.parametrize("reserve", [False, True])
def test_visible_elements_follow_compiled_anchors_and_hidden_enclosures(reserve):
    from deckkit.graphs import GraphChanges, GraphElements
    from deckkit.views import TextSpan

    def version(hidden):
        group = NodeGroup(
            {"x": Text("+").hidden(when=hidden)},
            reserve_hidden=reserve,
        ).padding(pt(8))
        term = Text.compose("Use ", TextSpan.code("map", key="call"))
        return inspect(
            Graph(
                {"op": group, "name": term},
                [
                    Edge(Port("op", "x"), Port("name", "call"), key="use"),
                    Edge("op", "name", visible=True, key="forced"),
                ],
                layout=LayeredLayout(),
            )
        ).layout.graph()

    start, end = version(True), version(False)
    assert start.visible_elements == GraphElements(
        nodes=["name"], members=[("name", "call")], edges=["forced"]
    )
    revealed = GraphElements(nodes=["op"], members=[("op", "x")], edges=["use"])
    assert end.changes_from(start) == GraphChanges(
        revealed, GraphElements(), frozenset()
    )
    assert start.changes_from(end).removed == revealed


def test_visible_topology_compares_local_port_keys_across_scopes():
    def graph(name, member, side):
        return Graph(
            {"op": NodeGroup({"x": "x", "y": "y"}), "other": "X"},
            [Edge(Port("op", member, side=side), "other", key="link")],
            layout=LayeredLayout(),
        ).key(name)

    layout = inspect(
        HStack(
            graph("first", "x", "bottom"),
            graph("next", "x", "right"),
            graph("third", "y", "bottom"),
        )
    ).layout
    first = layout.graph("first")
    assert not layout.graph("next").changes_from(first).retargeted
    assert layout.graph("third").changes_from(first).retargeted == {"link"}


def test_graph_local_queries_exclude_members_auxiliary_connectors_and_nested_edges():
    inner = Graph(
        {"x": Text("x").tag("op"), "y": "y"},
        [Edge("x", "y", key="inner").tag("call")],
        layout=LayeredLayout(),
    )
    group = NodeGroup({"add": Text("+").tag("op"), "times": "×"}).tag("op")
    scene = inspect(
        Graph(
            {"a": group, "b": inner.tag("op")},
            [
                Edge(Port("a", "times"), "b", key="last").tag("call"),
                Edge(Port("a", "add"), "b", key="first").tag("call"),
                Edge("a", "b", key="later", visible=False).tag("call"),
            ],
            annotations=[Connector("a", "b", key="other").tag("call")],
            layout=LayeredLayout(),
        ).key("parent")
    )
    graph = scene.layout.graph("parent")
    assert graph.find_nodes(tag="op") == (graph.node("a"), graph.node("b"))
    assert graph.find_nodes(view_type=Graph) == (graph.node("b"),)
    assert graph.find_edges(tag="call", hidden=False) == (
        graph.edge("last"),
        graph.edge("first"),
    )
    assert graph.find_edges(
        LayoutSelector(tag="call"), where=lambda e: e.source.port.member == "add"
    ) == (graph.edge("first"),)
    assert graph.find_edges(hidden=True) == (graph.edge("later"),)
    assert graph.find_edges(LayoutSelector(where=lambda n: n.key == "first")) == (
        graph.edge("first"),
    )
    with pytest.raises(TypeError, match="either"):
        graph.find_nodes(LayoutSelector(tag="op"), key="a")


def test_graph_checks_select_visible_edges_independently_of_obstacles_and_graphs():
    def sample(key):
        graph = obstacle_graph(0)
        return Graph(
            graph.nodes,
            [
                graph.edges[0].tag("data"),
                Edge(
                    "first", "second", key="reserved", route="straight", visible=False
                ).tag("data"),
                Edge(
                    Port("first", attachment=RelativePoint.center),
                    "second",
                    key="guide",
                    route="straight",
                ).tag("guide"),
            ],
            layout=graph.layout,
        ).key(key)

    scene = inspect(HStack(sample("one"), sample("two")))
    data = LayoutSelector(tag="data")
    (issue,) = scene.check(minimum_edge_clearance(graph="one", edges=data))
    assert issue.location.key == "line"
    assert issue.details.other == scene.layout.graph("one").node("obstacle").identity
    assert len(scene.check(minimum_edge_clearance(edges="line"))) == 2
    assert not scene.check(valid_attachments(edges=data, require_boundary=True))
    (bad,) = scene.check(valid_attachments("two", edges="guide", require_boundary=True))
    assert bad.location.key == "guide"


def test_self_loop_crossings_disambiguate_contacts_on_one_member():
    diagram = Graph(
        {"a": NodeGroup({"op": "abc"})},
        [
            Edge(
                Port("a", "op", side="top"),
                Port("a", "op", side="bottom"),
                key="loop",
                route="straight",
            )
        ],
        layout=ExplicitLayout({"a": Point(pt(0), pt(0))}),
    )
    issues = inspect(diagram).check(minimum_edge_clearance())
    assert len(issues) == 2
    for issue, role in zip(issues, ("source", "target")):
        assert isinstance(issue.details, EdgeConflict)
        assert (issue.details.node, issue.details.member, issue.details.endpoint) == (
            "a",
            "op",
            role,
        )
        assert f"{role} on node 'a' member 'op'" in issue.message

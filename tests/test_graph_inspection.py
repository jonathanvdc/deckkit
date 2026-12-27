import pytest

from deckkit import Deck
from deckkit.annotations import Connector, Label
from deckkit.graphs import (
    Distributed,
    Edge,
    Graph,
    LayeredLayout,
    NodeGroup,
    Port,
)
from deckkit.units import pt
from deckkit.views import HStack, Slide, Text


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
        [Edge(Port(1, "m"), 2, key=0)],
        layout=LayeredLayout(),
    )
    edge = inspect(graph).layout.graph().edge(0)
    assert edge.placement.hidden
    assert edge.source.port.member == "m"
    assert (edge.source.point is not None) == reserve
    assert (edge.source.anchor is not None) == reserve
    assert edge.target.anchor is not None
    assert (edge.path is not None) == reserve

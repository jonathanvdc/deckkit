from xml.etree import ElementTree

import pytest
from pptx import Presentation

from deckkit import CompiledDeck
from deckkit.annotations import Anchor, BesidePath, Label, PathAnchor
from deckkit.backends import pptx, svg
from deckkit.drawables import DrawableConnector, DrawableRectangle, DrawableText
from deckkit.geometry import Point, RelativePoint
from deckkit.graphs import Edge, ExplicitLayout, Graph
from deckkit.units import pt
from deckkit.views import HStack, Rectangle


def point(x, y):
    return Point(pt(x), pt(y))


def box(w=40, h=20):
    return Rectangle().frame(width=pt(w), height=pt(h))


class Row:
    def positions(self, context):
        x = pt(0)
        result = {}
        for key, frame in context.nodes.items():
            result[key] = Point(x + frame.width / 2, pt(30))
            x += frame.width + pt(60)
        return result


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
    pptx.render(CompiledDeck.from_views(scene), target)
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

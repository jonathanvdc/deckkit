import pytest

from deckkit.annotations import Label
from deckkit.graphs import (
    Edge,
    Graph,
    GraphChanges,
    GraphElements,
    GraphEvolution,
    LayeredLayout,
    NodeGroup,
    Port,
)


@pytest.mark.parametrize(
    "edges, extras",
    [
        ([Edge(0, 1, key="0")], []),
        ([Edge(0, 1, key="2"), Edge(0, 1, key=2)], []),
        ([Edge(0, 1, key=2)], [Label(Port(0), "start", key="2")]),
    ],
)
def test_graph_requires_unique_element_keys_before_rendering(edges, extras):
    with pytest.raises(ValueError, match="Duplicate graph key"):
        Graph({0: "X", 1: "Y"}, edges, layout=LayeredLayout(), annotations=extras)


def test_versions_compare_topology_without_guessing_view_equality():
    first = Graph(
        {0: NodeGroup({"x": "x"}), 1: "B", 2: "C"},
        [Edge(Port(0, "x"), 1, key="link"), Edge(0, 2, key="gone")],
        layout=LayeredLayout(),
    )
    second = Graph(
        {"0": NodeGroup({"y": "y", "x": "X"}), "1": "B", "3": "D"},
        [Edge(Port(0, "y"), 1, key="link"), Edge(0, 3, key="new")],
        layout=LayeredLayout(),
    )
    versions = {"before": first, "after": second}
    evolution = GraphEvolution(versions)
    versions.clear()
    assert evolution.at("after") is second
    assert evolution.compare("after").changes == GraphChanges(
        added=GraphElements(nodes=[3], members=[(0, "y")], edges=["new"]),
        removed=GraphElements(nodes=[2], edges=["gone"]),
        retargeted=frozenset({"link"}),
    )
    assert evolution.compare("before").changes.added.nodes == {"0", "1", "2"}
    assert (
        GraphChanges.between(second, first).removed
        == evolution.compare("after").changes.added
    )
    with pytest.raises(KeyError):
        evolution.at("missing")
    with pytest.raises(TypeError):
        evolution.versions["before"] = second


def test_evolution_inputs():
    with pytest.raises(ValueError, match="one version"):
        GraphEvolution({})
    with pytest.raises(TypeError, match="Graph values"):
        GraphEvolution({1: "bad"})
    with pytest.raises(TypeError, match="collection"):
        GraphElements(nodes="abc")
    with pytest.raises(TypeError, match="pairs"):
        GraphElements(members=("ab", "cd"))
    with pytest.raises(TypeError, match="Graph"):
        GraphEvolution.revealing("invalid", {})


def test_reserve_members_nodes_and_parallel_edges_in_reference_order(compiler):
    from deckkit.annotations import EdgeEndpoint
    from deckkit.graphs import Distributed
    from deckkit.units import pt
    from deckkit.views import Rectangle

    source = NodeGroup(
        {"new": "N", "old": "O"}, background=Rectangle(), enclosure="visible"
    ).font(size=pt(14))
    port = Port("src", "old", Distributed("bottom"))
    graph = Graph(
        {"src": source, "dst": "D", "extra": "E"},
        [
            Edge(port, "dst", key="one"),
            Edge(port, "dst", key="two"),
            Edge(Port("src", "new"), "extra", key="three"),
        ],
        layout=LayeredLayout(),
        annotations=[Label(EdgeEndpoint("two", "start"), "label", key="label")],
    ).key("g")
    sequence = GraphEvolution.revealing(
        graph,
        {
            "opening": GraphElements(),
            "parallel": GraphElements(edges=["two"]),
            "expanded": GraphElements(nodes=["extra"], members=[("src", "new")]),
        },
    )

    def layout(version):
        return (
            compiler.compile_view(sequence.at(version), inspect=True).inspect().layout
        )

    end = layout("expanded")
    start = layout("opening")
    middle = layout("parallel")
    assert sequence.at("expanded") is graph
    assert sequence.compare("opening").changes.added == GraphElements(
        nodes=["src", "dst"], members=[("src", "old")], edges=["one"]
    )
    assert sequence.compare("expanded").changes.added.edges == {"three"}
    assert start.find(key="g").bounds == end.find(key="g").bounds
    assert start.find(key="old").bounds == end.find(key="old").bounds
    assert start.find(key="one").path == middle.find(key="one").path
    assert start.find(key="two").hidden
    assert start.find(key="label").hidden
    assert not middle.find(key="label").hidden
    assert middle.find(key="three").hidden
    assert not end.find(key="three").hidden


@pytest.mark.parametrize(
    "selection",
    [
        GraphElements(nodes=["missing"]),
        GraphElements(members=[("a", "missing")]),
        GraphElements(edges=["missing"]),
        GraphElements(nodes=["b"]),
    ],
)
def test_reveal_rejects_unknown_and_repeated_elements(selection):
    graph = Graph({"a": "A", "b": "B"}, layout=LayeredLayout())
    with pytest.raises(ValueError, match="repeated"):
        GraphEvolution.revealing(graph, {1: selection, 2: GraphElements(nodes=["b"])})


def test_edges_to_empty_groups_become_active_with_first_member(compiler):
    graph = Graph(
        {"a": NodeGroup({"x": "X"}), "b": "B"},
        [Edge("a", "b", key="out"), Edge("a", "b", key="forced", visible=True)],
        layout=LayeredLayout(),
    )
    evolution = GraphEvolution.revealing(
        graph, {0: GraphElements(), 1: GraphElements(members=[("a", "x")])}
    )
    assert evolution.compare(0).changes.added.edges == {"forced"}
    assert evolution.compare(1).changes.added.edges == {"out"}
    opening = compiler.compile_view(evolution.at(0), inspect=True).inspect().layout
    assert opening.find(key="out").hidden
    assert not opening.find(key="forced").hidden


def test_normalized_ports_are_the_source_of_topology_and_layout():
    from dataclasses import replace

    from deckkit.annotations import Anchor
    from deckkit.geometry import RelativePoint
    from deckkit.graphs import LayoutEdge

    edge = Edge(0, Anchor.descendant("op", "add", RelativePoint.left))
    assert edge.ports == (Port("0"), Port("op", "add", side="left"))
    assert edge.endpoints == ("0", "op")
    assert replace(edge, end="new").endpoints == ("0", "new")
    occurrence = LayoutEdge("link", *edge.ports)
    assert (occurrence.source, occurrence.target) == edge.endpoints
    revised = replace(occurrence, source_port=Port("other"))
    assert revised.source == "other"
    assert revised.target_port == edge.ports[1]


def test_changing_attachment_policy_keeps_member_and_node_identity():
    from deckkit.graphs import Distributed

    graph = Graph(
        {"a": NodeGroup({"x": "X"}), "b": "B"},
        [Edge(Port("a", "x", side="bottom"), "b", key="link")],
        layout=LayeredLayout(),
    )
    redistributed = Graph(
        graph.nodes,
        [Edge(Port("a", "x", Distributed("bottom")), "b", key="link")],
        layout=graph.layout,
    )
    assert GraphChanges.between(graph, redistributed) == GraphChanges(
        GraphElements(), GraphElements(), frozenset()
    )


def test_stages_set_earliest_visibility_subject_to_owners_and_endpoint_dependencies():
    graph = Graph(
        {"op": NodeGroup({"x": "X"}), "value": "v"},
        [Edge(Port("op", "x"), "value", key="use")],
        layout=LayeredLayout(),
    )
    evolution = GraphEvolution.revealing(
        graph,
        {
            0: GraphElements(),
            1: GraphElements(members=[("op", "x")], edges=["use"]),
            2: GraphElements(nodes=["op"]),
        },
    )
    assert evolution.compare(1).changes.added == GraphElements()
    assert evolution.compare(2).changes.added == GraphElements(
        nodes=["op"], members=[("op", "x")], edges=["use"]
    )


def test_independent_phases_join_at_their_authored_boundary():
    initial = Graph({"input": "x"}, [], layout=LayeredLayout())
    final = Graph(
        {"input": "x", "result": "y"},
        [Edge("result", "input", key="use")],
        layout=LayeredLayout(),
    )
    start = GraphEvolution({"entry": initial})
    finish = GraphEvolution.revealing(
        final,
        {
            "new": GraphElements(),
            "connect": GraphElements(edges=["use"]),
        },
    )
    combined = start.then(finish)
    assert tuple(combined.versions) == ("entry", "new", "connect")
    assert combined.at("entry") is initial
    assert combined.at("new") is finish.at("new")
    assert combined.compare("new", since="new").changes.added == GraphElements()
    assert combined.compare("new").changes.added == GraphElements(nodes=["result"])
    assert combined.compare("connect").changes == finish.compare("connect").changes
    assert tuple(start.versions) == ("entry",)
    assert finish.compare("new").changes.added == GraphElements(
        nodes=["input", "result"]
    )
    with pytest.raises(ValueError, match="Duplicate graph version 'new'"):
        combined.then(finish)
    with pytest.raises(TypeError, match="GraphEvolution"):
        start.then(finish.versions)

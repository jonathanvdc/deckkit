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
        ([Edge(0, 1, key=2)], [Label(0, "start", key="2")]),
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
    assert evolution.changes("after") == GraphChanges(
        added=GraphElements(nodes=[3], members=[(0, "y")], edges=["new"]),
        removed=GraphElements(nodes=[2], edges=["gone"]),
        retargeted=frozenset({"link"}),
    )
    assert evolution.changes("before").added.nodes == {"0", "1", "2"}
    assert (
        GraphChanges.between(second, first).removed == evolution.changes("after").added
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

import pytest

from deckkit.annotations import Label
from deckkit.graphs import Edge, Graph, LayeredLayout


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

"""Spacing along the primary graph axis includes measured edge captions."""

import pytest

from deckkit.constraints import Pin, PositionConflict
from deckkit.geometry import Bounds
from deckkit.graphs import (
    GraphLayoutContext,
    LabelSpace,
    LayeredLayout,
    LayoutEdge,
    NodeGeometry,
    TreeLayout,
)
from deckkit.layout import ProposedSize
from deckkit.units import pt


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

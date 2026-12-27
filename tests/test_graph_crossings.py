from dataclasses import replace
from itertools import permutations
from random import Random

from deckkit.graphs import LayoutEdge
from deckkit.graphs._ordering import LayerGraph


def _graph(top, bottom, pairs):
    ranks = {**dict.fromkeys(top, 0), **dict.fromkeys(bottom, 1)}
    return LayerGraph.build(ranks, tuple(LayoutEdge(a + b, a, b) for a, b in pairs))


def test_tied_barycenters_can_hide_an_improvement():
    graph = _graph("abcde", "xzy", ("ax", "az", "bx", "by", "cy", "dz", "ex"))
    best, *_, initial = graph.orderings([list(zip("abcd", "bcde")), []])
    assert initial.crossings() == 7 and best.crossings() == 6
    assert graph.layers == initial.layers


def test_small_layer_matches_exhaustive_search_under_precedence():
    rng = Random(418)
    top, bottom = "abcde", "uvwxy"
    for _ in range(40):
        pairs = [(a, b) for a in top for b in bottom if rng.random() < 0.45]
        graph = _graph(top, bottom, pairs)
        best = graph.orderings([list(zip(top, top[1:])), [("v", "x")]])[0]
        assert best.layers[1].index("v") < best.layers[1].index("x")
        optimum = min(
            replace(graph, layers=[list(top), list(row)]).crossings()
            for row in permutations(bottom)
            if row.index("v") < row.index("x")
        )
        assert best.crossings() == optimum


def test_wide_layer_uses_only_legal_improving_transpositions():
    graph = _graph("abcde", "xzy0123456789", ("ax", "az", "bx", "by", "cy", "dz", "ex"))
    orders = list(zip("abcd", "bcde"))
    assert graph.orderings([orders, []])[0].crossings() == 6
    locked = graph.orderings([orders, [("x", "z"), ("z", "y")]])[0]
    assert locked.crossings() == 7

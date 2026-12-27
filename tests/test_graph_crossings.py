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


def test_second_seed_recovers_planar_layout_for_a_shared_expression():
    ranks = {"a": 0, "b": 3, "c": 1, "d": 3, "e": 3, "f": 2}
    graph = LayerGraph.build(
        ranks,
        tuple(
            LayoutEdge(pair, *pair)
            for pair in ["ab", "ac", "cd", "ce", "cf", "fd", "fb"]
        ),
    )
    best, *_, initial = graph.orderings([[]] * 4)
    assert initial.layers == graph.layers
    assert best.crossings() == 0


def test_middle_rank_considers_both_fans_with_fixed_outer_rows():
    rows = ["abc", "defg", "hij"]
    pairs = ["ad", "af", "bd", "be", "cd", "dh", "dj", "ej", "fi", "fj", "gi", "gj"]
    graph = LayerGraph.build(
        {k: i for i, row in enumerate(rows) for k in row},
        tuple(LayoutEdge(pair, *pair) for pair in pairs),
    )
    best = graph.orderings([[("a", "b"), ("b", "c")], [], [("h", "i"), ("i", "j")]])[0]
    assert best.crossings() == 5
    assert best.layers[1] == list("fdge")


def test_changing_a_neighbor_can_unlock_a_guide_swap_on_a_later_sweep():
    ranks = dict(zip("abcdef", [0, 0, 1, 2, 2, 2]))
    pairs = ["bc", "bf", "cd", "bd", "ad", "ce", "cf"]
    graph = LayerGraph.build(ranks, tuple(LayoutEdge(p, *p) for p in pairs))
    assert graph.orderings([[], [], []])[0].crossings() == 0

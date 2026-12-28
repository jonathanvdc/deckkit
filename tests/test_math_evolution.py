from deckkit.math import MathComparison, parse_math


def test_compare_outer_atoms_moves_and_keyed_edits():
    comparison = MathComparison(
        parse_math(r"\term{a}{x^2} + y z"),
        parse_math(r"z \term{a}{x^3} + y"),
    )
    changes = comparison.changes
    assert [(c.after.key, c.kinds) for c in changes] == [
        (None, {"moved"}),
        ("a", {"edited"}),
    ]
    assert changes[0].before.path == (3,)
    assert changes[0].after.path == (0,)


def test_never_guess_between_ambiguous_repeats_or_steal_a_keyed_term():
    comparison = MathComparison(parse_math("x x"), parse_math("x"))
    assert all(c.before is None or c.after is None for c in comparison.changes)
    comparison = MathComparison(parse_math(r"\term{a}{x}"), parse_math("x"))
    assert [c.kinds for c in comparison.changes] == [{"added"}, {"removed"}]


def test_comparison_keeps_whole_atoms_and_skips_spacing_commands():
    comparison = MathComparison(None, parse_math(r"\term{a}{x+y}\quad \frac{1}{2}"))
    assert [c.after.path for c in comparison.changes] == [(0,), (2,)]
    comparison = MathComparison(parse_math("a+b"), parse_math("a"))
    assert comparison.alignment[0].after.path == ()
    assert not comparison.alignment[0].kinds

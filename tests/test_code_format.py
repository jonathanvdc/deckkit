from deckkit._line_breaks import BreakPoint, plan_rows
from deckkit.units import pt


def wrap(width, *breaks):
    return [
        (r.start, r.end, r.indent.points)
        for r in plan_rows(0, 12, breaks, pt(width), lambda a, b: pt(b - a), pt(1))
    ]


def test_choose_late_breaks_and_measure_indent_from_earlier_rows():
    breaks = [BreakPoint(4, 0, 2), BreakPoint(8, 6)]
    assert wrap(12, *breaks) == [(0, 12, 0)]
    assert wrap(8, *breaks) == [(0, 4, 0), (4, 8, 2), (8, 12, 4)]
    assert wrap(7, *breaks) == [(0, 4, 0), (4, 8, 2), (8, 12, 4)]


def test_group_breaks_together_only_when_one_is_needed():
    breaks = [BreakPoint(4, 0, 2, 1), BreakPoint(8, 0, 2, 1)]
    assert wrap(12, *breaks) == [(0, 12, 0)]
    assert wrap(10, *breaks) == [(0, 4, 0), (4, 8, 2), (8, 12, 2)]


def test_overflow_is_preserved_for_indivisible_chunks():
    assert wrap(1, BreakPoint(6, 0)) == [(0, 6, 0), (6, 12, 0)]


def test_later_break_wins_when_two_rows_fit():
    assert wrap(9, BreakPoint(4, 0), BreakPoint(8, 0)) == [(0, 8, 0), (8, 12, 0)]


def test_mixing_independent_and_grouped_breaks():
    assert wrap(
        8, BreakPoint(3, 0, group=1), BreakPoint(6, 0), BreakPoint(9, 0, group=1)
    ) == [(0, 6, 0), (6, 12, 0)]
    assert wrap(
        5, BreakPoint(3, 0, group=1), BreakPoint(6, 0), BreakPoint(9, 0, group=1)
    ) == [(0, 3, 0), (3, 6, 0), (6, 9, 0), (9, 12, 0)]


def test_measured_rows_preserve_authored_source_and_tab_positions(compiler):
    from deckkit.drawables import DrawableRichText, DrawableText
    from deckkit.views import Text

    source = "a\tword\tb"
    view = (
        Text(source, flow="verbatim")
        ._with_breaks((BreakPoint(2, 1),))
        .frame(width=pt(90))
    )
    scene = compiler.compile_view(view)
    node = next(
        n
        for n in scene.drawable.walk()
        if isinstance(n, (DrawableRichText, DrawableText))
    )
    measured = node.metadata.text_source.geometry.measured
    assert measured.logical_line_starts == (0, 2)
    assert measured.source_offsets == ((1, 2, 2, 2), (3, 4, 5, 6, 7, 7, 7, 7, 8))
    assert measured.lines[1].runs[0].x > pt(0)

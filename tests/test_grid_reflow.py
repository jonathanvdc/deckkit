import pytest

from deckkit import Deck
from deckkit.layout.policies import GridDecisions
from deckkit.units import pt
from deckkit.views import (
    ColumnWidth,
    FontSizeGroup,
    Grid,
    GridCell,
    GridRow,
    Rectangle,
    Slide,
    Text,
    fr,
)

FLEX = ColumnWidth(weight=1)
SENTENCE = "one two three four five six seven eight nine"


def scene_for(*, reflow=True, columns=(FLEX, FLEX), trace=False, height=50, width=200):
    grid = Grid(
        GridRow(Text(SENTENCE).fit_font(), Text("hello world").fit_font()),
        columns=columns,
        horizontal_spacing=pt(0),
        reflow=reflow,
    ).key("columns")
    view = (
        FontSizeGroup(grid, sizes=[pt(14), pt(16)])
        .key("fit")
        .frame(width=pt(width), height=pt(height))
    )
    return Deck([Slide(view)]).inspect(trace=trace).slide(1).state()


def example(**options):
    scene = scene_for(**options)
    return scene.layout.find(key="fit"), scene.layout.find(key="columns")


@pytest.mark.parametrize("trace", [False, True])
def test_distributed_width_before_shrinking_a_shared_font(trace):
    baseline, ordinary = example(reflow=False, trace=trace)
    fitted, grid = example(trace=trace)
    assert ordinary.decisions.initial_height is None
    assert baseline.decisions.font_size == pt(14)
    assert fitted.decisions.font_size == pt(16)
    assert not fitted.overflow
    choice = grid.decisions
    assert isinstance(choice, GridDecisions)
    assert choice.initial_height > pt(50) >= grid.bounds.height
    assert sum(choice.column_widths, pt(0)).points == pytest.approx(200)
    assert choice.initial_widths[0] < choice.column_widths[0]
    assert "Redistributed" in grid.explain()
    assert all(sample.size == pt(16) for sample in grid.font_samples())


def test_no_extra_probes_when_initial_plan_fits():
    early = scene_for(height=100, trace=True)
    ordinary = scene_for(height=100, reflow=False, trace=True)
    assert early.trace.stats == ordinary.trace.stats
    decision = early.layout.find(key="columns").decisions
    assert decision == ordinary.layout.find(key="columns").decisions
    assert decision.initial_height is None


@pytest.mark.parametrize(
    "columns",
    [(pt(150), fr(1)), (fr(3), fr(1)), (ColumnWidth(maximum=pt(150), weight=1), FLEX)],
)
def test_reflow_respects_width_constraints_and_retains_real_rejection(columns):
    fit, grid = example(columns=columns, trace=True)
    base, original = example(columns=columns, reflow=False, trace=True)
    assert fit.decisions.font_size == base.decisions.font_size
    assert fit.decisions.font_size < pt(16)
    assert grid.decisions.column_widths == original.decisions.column_widths
    assert grid.decisions.column_widths[0] <= pt(150)
    assert fit.fit.limiting_constraints


def test_reflow_can_share_a_span_across_multiple_rows():
    grid = (
        Grid(
            GridRow(GridCell(Text(SENTENCE), column_span=2), Text("hello world")),
            GridRow(None, None, Rectangle().frame(height=pt(7), width=pt(8))),
            columns=[FLEX] * 3,
            reflow=True,
            horizontal_spacing=pt(0),
            vertical_spacing=pt(3),
        )
        .key("column")
        .font(size=pt(16))
        .frame(width=pt(200), height=pt(60))
    )
    scene = Deck([Slide(grid)]).inspect().slide(1).state()
    node = scene.layout.find(key="column")
    assert not node.overflow
    assert node.decisions.initial_height > pt(60)
    assert node.bounds.height <= pt(60)


def test_impossible_height_reports_the_original_measurement():
    fit, grid = example(height=10, trace=True)
    assert fit.constraints and fit.bounds.height > pt(10)
    assert grid.decisions.column_widths == grid.decisions.initial_widths
    assert grid.decisions.initial_height == grid.bounds.height


def test_reflow_requires_bool():
    with pytest.raises(TypeError, match="reflow"):
        Grid(reflow=1)


@pytest.mark.parametrize("trace", [True, False])
def test_reflow_accepts_tight_shared_breakpoints(trace):
    fit, grid = example(width=189.072, trace=trace)
    assert fit.decisions.font_size == pt(16)
    assert tuple(w.points for w in grid.decisions.column_widths) == pytest.approx(
        (150.448, 38.624), abs=1e-6
    )
    assert grid.bounds.height <= pt(50)
    narrower, _ = example(width=189.071, trace=trace)
    assert narrower.decisions.font_size == pt(14)


def test_minimum_width_probes_do_not_force_extra_columns_for_short_offers():
    _, grid = example(width=0, height=50, trace=True)
    _, ordinary = example(width=0, height=50, trace=True, reflow=False)
    assert grid.decisions == ordinary.decisions


@pytest.mark.parametrize("height", [pt(50), None])
def test_reflow_can_repair_overflow_within_a_fixed_height_cell(height):
    def grid(reflow):
        return (
            Grid(
                GridRow(Text(SENTENCE).frame(height=pt(50)), Text("hello world")),
                columns=(FLEX, FLEX),
                horizontal_spacing=pt(0),
                reflow=reflow,
            )
            .key("columns")
            .font(size=pt(16))
            .frame(width=pt(200), height=height)
        )

    before, after = Deck([Slide(grid(False)), Slide(grid(True))]).inspect().scenes()
    assert before.layout.find(key="columns").overflow.height
    revised = after.layout.find(key="columns")
    assert not revised.overflow
    assert revised.decisions.initial_height == revised.bounds.height == pt(50)
    assert revised.decisions.initial_widths != revised.decisions.column_widths


def test_unsuccessful_row_retries_reuse_cell_searches():
    count = 20
    grid = (
        Grid(
            *(GridRow(Text(SENTENCE), Text("hello world")) for _ in range(count)),
            columns=(FLEX, FLEX),
            horizontal_spacing=pt(0),
            vertical_spacing=pt(0),
            reflow=True,
        )
        .key("grid")
        .font(size=pt(16))
        .frame(width=pt(180), height=pt(70.125 * count - 1))
    )
    scene = Deck([Slide(grid)]).inspect(trace=True).slide(1).state()
    node = scene.layout.find(key="grid")
    assert node.decisions.column_widths == node.decisions.initial_widths
    # At most three distinct bisections per cell, independent of row count.
    assert len(scene.trace.descendants(node.measurement)) < count * 2 * 3 * 55


@pytest.mark.parametrize("height", [pt(100), None])
def test_wrapping_neighbor_can_use_spare_height_to_help_a_constrained_cell(height):
    grid = (
        Grid(
            GridRow(Text(SENTENCE).frame(height=pt(50)), Text("one two three")),
            columns=(FLEX, FLEX),
            horizontal_spacing=pt(0),
            reflow=True,
        )
        .key("columns")
        .font(size=pt(16))
        .frame(width=pt(200), height=height)
    )
    scene = Deck([Slide(grid)]).inspect(trace=True).slide(1).state()
    revised = scene.layout.find(key="columns")
    assert not revised.overflow
    assert revised.decisions.initial_height == pt(50)
    assert pt(50) < revised.bounds.height <= pt(100)


@pytest.mark.parametrize("limit", [160, 120])
def test_saving_several_lines_can_pay_for_a_longer_neighboring_row(limit):
    grid = (
        Grid(
            GridRow(" ".join(["example"] * 8)),
            GridRow(None, "values values"),
            columns=[ColumnWidth(ideal=pt(100), weight=1)] * 2,
            horizontal_spacing=pt(0),
            vertical_spacing=pt(0),
            reflow=True,
        )
        .key("columns")
        .font(size=pt(16))
        .frame(width=pt(200), height=pt(limit))
    )
    node = Deck([Slide(grid)]).inspect().slide(1).state().layout.find(key="columns")
    before = node.decisions.initial_height
    assert before > pt(limit)
    if limit == 160:
        assert not node.overflow
        assert node.bounds.height <= pt(limit)
        assert node.decisions.column_widths[0] > pt(100)
        assert node.decisions.row_heights[1] > pt(30)
    else:
        assert node.bounds.height == before
        assert node.decisions.column_widths == node.decisions.initial_widths


def test_reflow_accounts_for_the_offset_to_a_larger_baseline():
    grid = (
        Grid(
            GridRow(
                Text(SENTENCE).font(size=pt(16)), Text("hello world").font(size=pt(20))
            ),
            columns=(FLEX, FLEX),
            horizontal_spacing=pt(0),
            vertical_alignment="first_baseline",
            reflow=True,
        )
        .key("columns")
        .frame(width=pt(200), height=pt(71))
    )
    node = Deck([Slide(grid)]).inspect().slide(1).state().layout.find(key="columns")
    assert node.decisions.initial_height > pt(71) >= node.bounds.height
    assert not node.overflow

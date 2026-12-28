import pytest

from deckkit.drawables import DrawableLine, DrawableRectangle, DrawableText
from deckkit.geometry import RelativePoint
from deckkit.layout import LayoutOverflow
from deckkit.units import pt
from deckkit.views import (
    ColumnWidth,
    Divider,
    Grid,
    GridCell,
    GridRow,
    HStack,
    Rectangle,
    Text,
    fr,
)
from deckkit.views.semantic import ColumnWidth as TableColumnWidth


def test_grid_normalizes_rows_cells_and_spanning_text(compiler):
    grid = Grid(
        "Heading", GridRow("Left", None), GridRow(GridCell("Note", column_span=2))
    )
    assert grid.children == (Text("Heading"), Text("Left"), None, Text("Note"))
    explicit = Grid(
        Text("Heading"),
        GridRow(Text("Left"), None),
        GridRow(GridCell(Text("Note"), column_span=2)),
    )
    assert (
        compiler.compile_view(grid).drawable == compiler.compile_view(explicit).drawable
    )
    with pytest.raises(TypeError, match="string or a View"):
        GridRow(42)


def rectangles(compiler, view):
    return [
        node.bounds
        for node in compiler.compile_view(view).drawable.walk()
        if isinstance(node, DrawableRectangle)
    ]


def test_grid_shares_tracks_across_ragged_rows(compiler):
    grid = Grid(
        GridRow(
            Rectangle().frame(width=pt(20), height=pt(12)),
            Rectangle().frame(width=pt(30), height=pt(20)),
            alignment=RelativePoint.bottom_left,
        ),
        GridRow(
            Rectangle().frame(width=pt(40), height=pt(10)),
            None,
            Rectangle().frame(width=pt(10), height=pt(10)),
        ),
        GridRow(
            None,
            GridCell(
                Rectangle().frame(width=pt(10), height=pt(10)),
                alignment=RelativePoint.top_right,
            ),
        ),
        horizontal_spacing=pt(8),
        vertical_spacing=pt(5),
    )
    first, second, third, fourth, fifth = rectangles(compiler, grid)
    assert (first.x, first.y) == (pt(0), pt(8))
    assert (second.x, second.y) == (pt(48), pt(0))
    assert (third.x, third.y) == (pt(0), pt(25))
    assert (fourth.x, fourth.y) == (pt(86), pt(25))
    assert (fifth.x, fifth.y) == (pt(68), pt(40))


def test_grid_sizes_rows_after_wrapping_and_divider_spans_all_columns(compiler):
    grid = Grid(
        GridRow(Text("Short"), Text("This label needs to wrap onto several lines")),
        Divider(),
        GridRow(None, Text("Next row")),
        columns=(pt(78), pt(105)),
        horizontal_spacing=pt(12),
        vertical_spacing=pt(6),
    )
    nodes = tuple(compiler.compile_view(grid).drawable.walk())
    left, right, next_row = (node for node in nodes if isinstance(node, DrawableText))
    (divider,) = (node for node in nodes if isinstance(node, DrawableLine))
    assert len(right.metrics.lines) > 1
    assert left.bounds.height < right.bounds.height
    assert next_row.bounds.x == right.bounds.x == pt(90)
    assert divider.bounds.width == pt(195)
    assert divider.bounds.y == right.bounds.y + right.bounds.height + pt(6)
    assert next_row.bounds.y > divider.bounds.y


def test_grid_uses_shared_weighted_width_allocation(compiler):
    assert ColumnWidth is TableColumnWidth
    grid = Grid(
        GridRow(Rectangle().frame(height=pt(8)), Rectangle().frame(height=pt(8))),
        columns=(ColumnWidth(maximum=pt(35), weight=1), ColumnWidth(weight=1)),
        horizontal_spacing=pt(10),
    ).frame(width=pt(120))
    left, right = rectangles(compiler, grid)
    assert (left.width, right.x, right.width) == (pt(35), pt(45), pt(75))


def test_fractional_columns_share_spans_and_grow_from_the_same_width(compiler):
    grid = Grid(
        Rectangle().frame(width=pt(110), height=pt(10)),
        GridRow(
            Rectangle().frame(ideal_width=pt(20), height=pt(8)),
            Rectangle().frame(height=pt(8)),
        ),
        horizontal_spacing=pt(10),
        columns=(fr(1), fr(1)),
    )
    # A non-flexible child of an HStack receives no width proposal.
    _, left, right = rectangles(compiler, HStack(grid))
    assert left.width == right.width == pt(50)
    _, left, right = rectangles(compiler, grid.frame(width=pt(150)))
    assert left.width == right.width == pt(70)
    with pytest.raises(LayoutOverflow):
        compiler.compile_view(grid.frame(width=pt(100)))


def test_grid_allocates_fractions_after_gaps_fixed_and_content_widths(compiler):
    grid = Grid(
        GridRow(*(Rectangle().frame(height=pt(8)) for _ in range(4))),
        columns=(pt(30), fr(1), ColumnWidth(ideal=pt(60), weight=1), fr(2)),
        horizontal_spacing=pt(10),
    ).frame(width=pt(300))
    assert [r.width for r in rectangles(compiler, grid)] == [
        pt(30),
        pt(60),
        pt(60),
        pt(120),
    ]


def test_grid_preserves_ratios_during_intrinsic_and_minimum_measurement(compiler):
    grid = Grid(
        GridRow(Rectangle().frame(width=pt(40), height=pt(8)), None),
        GridRow(Rectangle().frame(height=pt(8)), Rectangle().frame(height=pt(8))),
        columns=(fr(0.5), fr(1)),
        horizontal_spacing=pt(10),
    )
    _, left, right = rectangles(compiler, HStack(grid))
    assert (left.width, right.width) == (pt(40), pt(80))
    with pytest.raises(LayoutOverflow) as error:
        compiler.compile_view(grid.frame(width=pt(129)))
    assert error.value.required[0] == pt(130)

    outer = Grid(GridRow(grid), columns=(pt(160),))
    _, left, right = rectangles(compiler, outer)
    assert (left.width, right.width) == (pt(50), pt(100))


def test_exact_fractional_fit_tolerates_rounding(compiler):
    grid = Grid(
        GridRow(
            Rectangle().frame(width=pt(10.3), height=pt(8)),
            Rectangle().frame(height=pt(8)),
        ),
        columns=(fr(1), fr(2)),
        horizontal_spacing=pt(0),
    )
    from deckkit.views import ViewThatFits

    for width, expected in [(30.9, "grid"), (30.899, "fallback")]:
        choice = ViewThatFits(
            grid.key("grid"), Rectangle().key("fallback"), axes="width"
        )
        layout = compiler.compile_view(choice.frame(width=pt(width)), trace=True).layout
        assert layout.find(view_type=ViewThatFits).children[0].key == expected
        assert not layout.root.overflow
    left, right = rectangles(compiler, grid.frame(width=pt(30.9)))
    assert [left.width.points, right.width.points] == pytest.approx([10.3, 20.6])


def test_overlapping_fractional_spans_include_fixed_columns_and_gaps(compiler):
    grid = Grid(
        GridRow(GridCell(Rectangle().frame(width=pt(90), height=pt(8)), column_span=2)),
        GridRow(
            None,
            GridCell(Rectangle().frame(width=pt(110), height=pt(8)), column_span=2),
        ),
        GridRow(*(Rectangle().frame(height=pt(8)) for _ in range(3))),
        columns=(pt(20), fr(2), fr(1)),
        horizontal_spacing=pt(10),
    )
    _, _, fixed, left, right = rectangles(compiler, HStack(grid))
    assert fixed.width == pt(20)
    assert left.width.points == pytest.approx(200 / 3)
    assert right.width.points == pytest.approx(100 / 3)


def test_mixed_span_can_grow_a_content_column_to_keep_fractions_equal(compiler):
    grid = Grid(
        GridRow(
            GridCell(Rectangle().frame(width=pt(100), height=pt(8)), column_span=2)
        ),
        GridRow(*(Rectangle().frame(height=pt(8)) for _ in range(3))),
        columns=(ColumnWidth(), fr(1), fr(1)),
        horizontal_spacing=pt(0),
    )
    _, label, left, right = rectangles(compiler, grid.frame(width=pt(150)))
    assert label.width == left.width == right.width == pt(50)


def test_overlapping_mixed_spans_fit_at_an_interior_share_size(compiler):
    grid = Grid(
        GridRow(
            GridCell(Rectangle().frame(width=pt(100), height=pt(8)), column_span=2)
        ),
        GridRow(
            None, GridCell(Rectangle().frame(width=pt(60), height=pt(8)), column_span=2)
        ),
        GridRow(*(Rectangle().frame(height=pt(8)) for _ in range(4))),
        columns=(ColumnWidth(), fr(2), ColumnWidth(), fr(1)),
        horizontal_spacing=pt(0),
    )
    cells = rectangles(compiler, grid.frame(width=pt(130)))[2:]
    assert [r.width.points for r in cells] == pytest.approx([40, 60, 0, 30], abs=1e-6)
    with pytest.raises(LayoutOverflow):
        compiler.compile_view(grid.frame(width=pt(129)))


def test_grid_honors_overlapping_spans_with_a_shared_capped_column(compiler):
    grid = Grid(
        GridRow(
            GridCell(Rectangle().frame(width=pt(60), height=pt(10)), column_span=2)
        ),
        GridRow(
            None,
            GridCell(
                Rectangle().frame(width=pt(60), height=pt(10)),
                column_span=2,
            ),
        ),
        GridRow(Rectangle().frame(height=pt(8)), Rectangle().frame(height=pt(8))),
        columns=(ColumnWidth(), ColumnWidth(maximum=pt(40)), ColumnWidth()),
        horizontal_spacing=pt(10),
    ).frame(width=pt(80))
    first, second, left, middle = rectangles(compiler, grid)
    assert (first.x, first.width, second.x, second.width) == (
        pt(0),
        pt(60),
        pt(20),
        pt(60),
    )
    assert (left.width, middle.x, middle.width) == (pt(10), pt(20), pt(40))


def test_grid_can_fit_wrapped_spans_into_fixed_columns(compiler):
    grid = Grid(
        GridRow(GridCell(Text("A long heading that can wrap to fit"), column_span=2)),
        columns=(pt(52), pt(52)),
        horizontal_spacing=pt(4),
    )
    (label,) = [
        node
        for node in compiler.compile_view(grid).drawable.walk()
        if isinstance(node, DrawableText)
    ]
    assert len(label.metrics.lines) > 1
    assert label.bounds.width <= pt(108)


def test_grid_reports_an_overflow_when_span_cannot_fit(compiler):
    grid = Grid(
        GridRow(GridCell(Rectangle().frame(width=pt(75)), column_span=2)),
        columns=(pt(30), pt(30)),
        horizontal_spacing=pt(8),
    )
    with pytest.raises(LayoutOverflow):
        compiler.compile_view(grid)


def test_grid_cell_can_take_width_without_defining_it(compiler):
    # This view declares a large ideal width and accepts the column's finite width.
    flexible = Rectangle().frame(ideal_width=pt(200), height=pt(6))
    grid = Grid(
        GridRow(Rectangle().frame(width=pt(40), height=pt(10))),
        GridCell(flexible, contributes_width=False),
    )
    first, second = rectangles(compiler, grid)
    assert first.width == second.width == pt(40)


def test_nested_grid_can_wrap_within_a_parent_column(compiler):
    inner = Grid(GridRow(Text("Words that wrap inside the nested grid")))
    outer = Grid(GridRow(inner), columns=(pt(100),))
    (label,) = [
        node
        for node in compiler.compile_view(outer).drawable.walk()
        if isinstance(node, DrawableText)
    ]
    assert len(label.metrics.lines) > 1
    assert label.bounds.width <= pt(100)


def test_empty_grid_and_empty_slots(compiler):
    for grid in (Grid(), Grid(None), Grid(GridRow(None, None))):
        assert rectangles(compiler, grid) == []


def test_grid_height_explains_row_maxima_and_spacing(compiler):
    def cell(height, key):
        return Rectangle().frame(width=pt(20), height=pt(height)).key(key)

    grid = Grid(
        GridRow(cell(10, "small"), cell(25, "tall")),
        GridRow(cell(15, "last")),
        vertical_spacing=pt(8),
    )
    node = compiler.compile_view(grid, trace=True).layout.root
    first, second, gap = node.sizing.height.inputs
    assert first.controlling[0].request.key == "tall"
    assert second.controlling[0].request.key == "last"
    assert gap.extent == pt(8) and gap.label == "spacing"
    assert node.sizing.height.extent == pt(48)


def test_grid_width_traces_controlling_cells_spans_and_shares(compiler):
    def box(w, key):
        return Rectangle().frame(width=pt(w), height=pt(8)).key(key)

    view = Grid(
        GridRow(box(30, "narrow"), box(18, "right")),
        GridRow(box(40, "wide"), None),
        horizontal_spacing=pt(4),
    )
    root = compiler.compile_view(view, trace=True).layout.root
    width = next(
        line for line in root.explain().splitlines() if line.startswith("Width set")
    )
    assert "wide" in width and "narrow" not in width
    assert "wide" in root.find(key="narrow").explain()

    spanning = Grid(box(100, "banner"), GridRow(box(20, "left"), box(20, "right")))
    root = compiler.compile_view(spanning, trace=True).layout.root
    assert "banner" in root.explain()
    assert root.sizing.width.extent == pt(100)

    grid = Grid(GridRow("A", "B"), columns=(fr(1), fr(2)), horizontal_spacing=pt(0))
    layout = compiler.compile_view(grid.frame(width=pt(300)), trace=True).layout
    first, second = layout.find(view_type=Grid).children
    assert first.proposal.width.value == pt(100)
    assert second.proposal.width.value == pt(200)
    assert "300 pt frame" in first.explain()


def test_grid_reserves_a_cells_full_fitting_height(compiler):
    from deckkit.drawables import Bounds
    from deckkit.layout import LayoutPlan
    from deckkit.views import LayoutView, ViewThatFits

    class Tall(LayoutView):
        def resolve_layout(self, lookup):
            return self

        def measure(self, proposal, children, context):
            return LayoutPlan.box(
                pt(10), pt(10), fitting_bounds=Bounds(pt(0), pt(-5), pt(10), pt(50))
            )

    grid = Grid(
        GridRow(Tall()),
        GridRow(Rectangle().frame(width=pt(10), height=pt(8)).key("next")),
        vertical_spacing=pt(0),
    )
    layout = compiler.compile_view(grid, trace=True).layout
    assert layout.find(view_type=Tall).local_transform.y == pt(5)
    assert layout.root.bounds.height == pt(58)
    assert layout.find(key="next").local_transform.y == pt(50)
    choice = ViewThatFits(grid, Rectangle().key("fallback"), axes="height")
    layout = compiler.compile_view(choice.frame(height=pt(20)), trace=True).layout
    assert layout.find(view_type=ViewThatFits).children[0].key == "fallback"


def test_track_allocation_resolves_origins_and_half_open_spans():
    from deckkit.layout import LayoutDimension, ProposedSize
    from deckkit.layout.policies import TrackRequirement, resolve_tracks

    w = LayoutDimension.fixed("width", pt(50), trace=True)
    demand = TrackRequirement(0, 2, w, w)
    tracks = resolve_tracks(
        [pt(20), pt(25), fr(1)], [demand], ProposedSize(pt(100)), spacing=pt(5)
    )
    assert tracks.origin(2) == pt(55)
    assert tracks.span(0, 2).value == pt(50)
    assert tracks.span(1, 3).value == pt(75)
    assert tracks.extent.value == pt(100)
    assert tracks.span(0, 3) is tracks.extent
    with pytest.raises(IndexError):
        tracks.span(0, 4)
    with pytest.raises(ValueError, match="beyond"):
        resolve_tracks([pt(20)], [demand], ProposedSize())


def test_fractional_tracks_publish_request_relative_widths(compiler):
    from deckkit.layout import LayoutPlan
    from deckkit.layout.policies import ResolvedTracks
    from deckkit.views import LayoutView

    class FirstColumn(LayoutView):
        def resolve_layout(self, lookup):
            return self

        def measure(self, proposal, children, context):
            (child,) = children
            child.measure(proposal.replacing(width=pt(100), label="first"))
            measurement = child.measure(proposal.replacing(width=pt(100), label="slot"))
            tracks = measurement.values.require(ResolvedTracks)
            return LayoutPlan.box(tracks.span(0, 1), pt(12))

    grid = Grid(GridRow("A", "B"), columns=(fr(1), fr(1)), horizontal_spacing=pt(0))
    node = compiler.compile_view(FirstColumn(grid), trace=True).layout.root
    assert node.bounds.width == pt(50)
    terms = []

    def collect(term):
        terms.append((term.label, term.extent))
        for operand in term.inputs:
            collect(operand)

    collect(node.sizing.width)
    assert ("slot", pt(100)) in terms
    assert all(label not in ("first", "canvas") for label, _ in terms)


@pytest.mark.parametrize("trace", [False, True])
def test_minimum_mixed_span_solution_preserves_pinned_zero_tracks(trace):
    from deckkit.layout import LayoutDimension, ProposedSize
    from deckkit.layout.policies import TrackRequirement, resolve_tracks

    def demand(start, size):
        width = LayoutDimension.fixed("width", pt(size), trace=trace)
        return TrackRequirement(start, start + 2, width, width)

    tracks = resolve_tracks(
        [fr(5), ColumnWidth(), fr(2), ColumnWidth()],
        [demand(2, 3), demand(1, 1)],
        ProposedSize(width=pt(0)),
    )
    first, second, third, fourth = tracks.dimensions
    assert first.value == third.value == pt(0)
    assert second.value.points == pytest.approx(1)
    assert fourth.value.points == pytest.approx(3)


@pytest.mark.parametrize("trace", [False, True])
def test_fully_fixed_span_only_proposes_its_actual_width(compiler, trace):
    from deckkit.layout import LayoutPlan
    from deckkit.views import LayoutView

    widths = []

    class Chart(LayoutView):
        def resolve_layout(self, lookup):
            return self

        def measure(self, proposal, children, context):
            widths.append(proposal.length("width"))
            return LayoutPlan.box(pt(75), pt(10))

    grid = Grid(
        GridRow(GridCell(Chart().key("chart"), column_span=2)),
        columns=(pt(30), pt(30)),
        horizontal_spacing=pt(8),
    )
    with pytest.raises(LayoutOverflow, match="key:chart") as error:
        compiler.compile_view(grid, trace=trace)
    assert widths == [pt(68)]
    assert error.value.available[0] == pt(68)
    assert error.value.required[0] == pt(75)


@pytest.mark.parametrize("column", [pt(115), ColumnWidth(), fr(1)])
def test_rejected_minimum_probe_does_not_make_ideal_mandatory(compiler, column):
    inner = Grid(
        Rectangle().frame(ideal_width=pt(180), height=pt(10)),
        GridCell(
            Rectangle().frame(width=pt(75), height=pt(10)), contributes_width=False
        ),
    )
    outer = Grid(GridRow(inner), columns=(column,)).frame(width=pt(115))
    assert [b.width.points for b in rectangles(compiler, outer)] == pytest.approx(
        [115, 75]
    )


@pytest.mark.parametrize("value", [float("inf"), float("nan"), -1, True])
def test_weights_are_checked_before_layout(value):
    error = TypeError if isinstance(value, bool) else ValueError
    with pytest.raises(error):
        ColumnWidth(weight=value)
    with pytest.raises(error):
        Rectangle().flex(value)
    with pytest.raises(error):
        fr(value)


def test_public_track_solver_validates_direct_inputs():
    from deckkit.layout import ProposedSize
    from deckkit.layout.policies import TrackRequirement, resolve_tracks

    proposal = ProposedSize()
    width = proposal.fixed("width", pt(10), "cell")
    with pytest.raises(TypeError, match="Length"):
        resolve_tracks([1], [], proposal)
    with pytest.raises(ValueError, match="nonnegative"):
        resolve_tracks([pt(-1)], [], proposal)
    with pytest.raises(TypeError, match="TrackRequirement"):
        resolve_tracks([pt(10)], [width], proposal)
    with pytest.raises(TypeError, match="indices"):
        TrackRequirement(False, 1, width, width)
    with pytest.raises(ValueError, match="nonnegative"):
        TrackRequirement(0, 1, width - width * 2, width)


def test_extreme_weights_remain_proportional_after_a_column_is_capped():
    from deckkit.layout import ProposedSize
    from deckkit.layout.policies import resolve_tracks

    tracks = resolve_tracks(
        [
            ColumnWidth(weight=1e308, maximum=pt(20)),
            ColumnWidth(weight=1e308, maximum=pt(30)),
            ColumnWidth(weight=1e-308),
        ],
        [],
        ProposedSize(width=pt(100)),
    )
    assert [d.value for d in tracks.dimensions] == [pt(20), pt(30), pt(50)]


@pytest.mark.parametrize("trace", [False, True])
def test_actual_track_width_can_resolve_height_rejected_in_both_intrinsic_probes(
    compiler, trace
):
    from deckkit.canvas import CanvasSize, CanvasText
    from deckkit.geometry import Point
    from deckkit.views import Canvas

    def panel(context, size):
        if size.width < pt(150):
            size.require(height=pt(120), reason="Wrapped legend")
        return (CanvasText("ok", Point(pt(0), pt(0))),)

    cell = Canvas(panel, ideal_size=CanvasSize(pt(100), pt(80))).frame(height=pt(80))
    grid = Grid(GridRow(cell), columns=(fr(1),))
    view = compiler.compile_view(grid.frame(width=pt(180)), trace=trace)
    assert any(
        isinstance(n, DrawableText) and n.text == "ok" for n in view.drawable.walk()
    )
    with pytest.raises(LayoutOverflow, match="Wrapped legend"):
        compiler.compile_view(grid.frame(width=pt(100)), trace=trace)


def test_keep_together_reserves_ideal_span_and_reflows_neighbor(compiler):
    header = Text("Batch size").key("header")
    width = compiler.compile_view(header, inspect=True).layout.root.bounds.width
    grid = Grid(
        GridRow(
            GridCell(header, column_span=2, keep_together=True),
            Text("one one one one one").key("body"),
        ),
        columns=[ColumnWidth(weight=1)] * 3,
        horizontal_spacing=pt(0),
    )
    layout = compiler.compile_view(
        grid.frame(width=width + pt(75)), inspect=True
    ).layout
    assert layout.find(key="header").bounds.width == width
    assert (
        layout.find(key="body").bounds.height > layout.find(key="header").bounds.height
    )


def test_keep_together_conflicts_are_explicit(compiler):
    with pytest.raises(ValueError, match="contribute"):
        GridCell("heading", contributes_width=False, keep_together=True)
    with pytest.raises(TypeError, match="keep_together"):
        GridCell("heading", keep_together=1)
    with pytest.raises(LayoutOverflow):
        compiler.compile_view(
            Grid(GridCell("will not fit", keep_together=True), columns=[pt(10)])
        )


@pytest.mark.parametrize("trace", [False, True])
def test_grid_decisions_expose_lengths_without_measurement_state(compiler, trace):
    from deckkit.layout.policies import GridDecisions

    grid = (
        Grid(
            GridRow(Rectangle().frame(height=pt(14)), None),
            GridRow(None, Rectangle().frame(height=pt(20))),
            columns=(pt(80), fr(1)),
            horizontal_spacing=pt(8),
            vertical_spacing=pt(3),
        )
        .key("grid")
        .frame(width=pt(192))
    )
    layout = compiler.compile_view(grid, inspect=True, trace=trace).layout
    node = layout.find(key="grid")
    assert isinstance(node.decisions, GridDecisions)
    assert node.decisions.column_widths == (pt(80), pt(104))
    assert node.decisions.row_heights == (pt(14), pt(20))
    assert "Column widths 80 pt, 104 pt" in node.explain()


def test_grid_first_baseline_aligns_each_row_after_wrapping(compiler):
    grid = Grid(
        GridRow(Text("small").font(size=pt(14)), Text("large").font(size=pt(27))),
        GridRow(
            Text("wrapped text here").font(size=pt(14)), Text("next").font(size=pt(18))
        ),
        columns=(pt(70), pt(100)),
        vertical_alignment="first_baseline",
        vertical_spacing=pt(7),
    )
    scene = compiler.compile_view(grid)
    a, b, c, d = [n for n in scene.drawable.walk() if isinstance(n, DrawableText)]

    def baseline(t):
        return (t.bounds.y + t.metrics.baseline).points

    assert baseline(a) == pytest.approx(baseline(b))
    assert baseline(c) == pytest.approx(baseline(d))
    assert len(c.metrics.lines) > 1
    assert c.bounds.y >= b.bounds.y + b.bounds.height + pt(7)


def test_grid_custom_guides_reserve_both_sides_even_for_hidden_cells(compiler):
    from deckkit.views import VerticalAlignment

    guide = VerticalAlignment(lambda box: box.height / 2)

    def shape(at):
        return (
            Rectangle()
            .frame(width=pt(10), height=pt(20))
            .alignment_guide(guide, lambda _: pt(at))
        )

    grid = Grid(
        GridRow(shape(15).hidden(), None, shape(2)),
        GridRow(shape(0)),
        vertical_alignment=guide,
        vertical_spacing=pt(2),
    )
    a, b = rectangles(compiler, grid)
    assert (a.y, b.y) == (pt(13), pt(35))
    with pytest.raises(ValueError, match="vertical alignment"):
        Grid(vertical_alignment="wrong")

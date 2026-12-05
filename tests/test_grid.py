import pytest

from deckkit.drawables import DrawableLine, DrawableRectangle, DrawableText
from deckkit.geometry import RelativePoint
from deckkit.layout import LayoutOverflow
from deckkit.units import pt
from deckkit.views import ColumnWidth, Divider, Grid, GridCell, GridRow, Rectangle, Text
from deckkit.views.semantic import ColumnWidth as TableColumnWidth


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

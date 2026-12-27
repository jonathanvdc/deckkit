import pytest

from deckkit.canvas import Stroke
from deckkit.charts import Axis, Chart, ChartInsets, LinearScaleSpec, RuleMark
from deckkit.drawables import DrawableLine, DrawableText
from deckkit.units import pt


def _draw(compiler, x, y, **kwargs):
    scale = LinearScaleSpec(domain=(0, 10))
    chart = Chart(
        RuleMark(x=-1),
        x_scale=scale,
        y_scale=scale,
        x_axis=x,
        y_axis=y,
        **kwargs,
    ).frame(width=pt(180), height=pt(100))
    nodes = list(compiler.compile_view(chart).drawable.walk())
    return (
        [n for n in nodes if isinstance(n, DrawableLine)],
        [n for n in nodes if isinstance(n, DrawableText)],
    )


def test_schematic_axis_reserves_only_its_title(compiler):
    stroke = Stroke(width=pt(2))
    (x, y), (title,) = _draw(
        compiler, Axis("Time", ticks=(), line=stroke), Axis(ticks=())
    )
    assert x.bounds.x == pt(12) and x.bounds.width == pt(156)
    assert y.bounds.x == pt(12) and y.bounds.y == pt(12)
    assert x.bounds.y == y.bounds.y + y.bounds.height
    assert title.bounds.y == x.bounds.y + pt(6)
    assert title.bounds.y + title.bounds.height == pt(88)
    assert x.width == pt(2)


def test_labels_and_marks_are_independent(compiler):
    (tick,), (label,) = _draw(
        compiler,
        Axis(ticks=(5,), line=None, grid=False, tick_mark=None),
        Axis(ticks=(5,), line=None, grid=False, label_policy="none"),
    )
    assert label.text == "5"
    assert tick.bounds.width == pt(4) and tick.bounds.x == pt(12)
    assert label.bounds.center.x == pt(92)


def test_grid_only_never_measures_or_elides_hidden_labels(compiler):
    grid = Axis(
        line=None,
        label_policy="none",
        tick_mark=None,
        formatter=lambda value: pytest.fail("unused"),
        tick_count=30,
    )
    lines, labels = _draw(compiler, grid, None)
    assert not labels
    assert [line.bounds.x.points for line in lines] == pytest.approx(
        [12 + 156 * i / 20 for i in range(1, 20)]
    )
    assert all(line.bounds.height == pt(76) for line in lines)


@pytest.mark.parametrize("name", ["line", "tick_mark"])
def test_optional_strokes_reject_booleans(name):
    with pytest.raises(TypeError, match=name):
        Axis(**{name: False})


def test_heavy_axis_strokes_leave_space_for_text_and_respect_chart_edges(compiler):
    stroke = Stroke(width=pt(8), line_cap="round", dash=(pt(2), pt(1)))
    (left, right), _ = _draw(
        compiler,
        Axis(
            line=None, grid=False, tick_mark=stroke, ticks=(0, 10), label_policy="none"
        ),
        None,
        plot_insets=ChartInsets(pt(0), pt(0), pt(0), pt(0)),
    )
    assert left.width == pt(8) and left.dash == stroke.dash and left.line_cap == "round"
    assert left.start.x == pt(4) and right.start.x == pt(176)
    assert left.end.y == right.end.y == pt(96)
    (axis,), (title,) = _draw(
        compiler, None, Axis("Title", ticks=(), line=Stroke(width=pt(20)))
    )
    assert title.bounds.x + title.bounds.width == axis.bounds.x - pt(12)


def test_grid_rejects_an_unsupported_custom_stroke():
    with pytest.raises(TypeError, match="grid"):
        Axis(grid=Stroke())


@pytest.mark.parametrize("direction", ["x", "y"])
def test_corner_text_clears_the_end_of_the_other_axis(compiler, direction):
    heavy = Axis(ticks=(), line=Stroke(width=pt(20), line_cap="square"))
    label = Axis(ticks=(0,), grid=False, tick_mark=None)
    (x, y), (text,) = (
        _draw(compiler, label, heavy)
        if direction == "x"
        else _draw(compiler, heavy, label)
    )
    if direction == "x":
        assert text.bounds.y >= x.bounds.y + pt(12)
    else:
        assert text.bounds.x + text.bounds.width <= y.bounds.x - pt(12)


@pytest.mark.parametrize("direction", ["x", "y"])
@pytest.mark.parametrize("ticks", [False, True])
def test_axis_strokes_need_space_on_both_sides_of_the_baseline(
    compiler, direction, ticks
):
    from deckkit.layout import LayoutOverflow

    stroke = Stroke(width=pt(20), line_cap="round")
    heavy = (
        Axis(line=None, tick_mark=stroke, ticks=(5,), grid=False, label_policy="none")
        if ticks
        else Axis(ticks=(), line=stroke)
    )
    chart = Chart(
        RuleMark(y=0.1),
        x_axis=heavy if direction == "x" else None,
        y_axis=heavy if direction == "y" else None,
        x_scale=LinearScaleSpec(domain=(0, 10)),
        y_scale=LinearScaleSpec(domain=(0, 10)),
        plot_insets=ChartInsets(*([pt(0)] * 4)),
    )
    width, height = (180, 15) if direction == "x" else (15, 180)
    with pytest.raises(LayoutOverflow, match="no room"):
        compiler.compile_view(chart.frame(width=pt(width), height=pt(height)))


def test_heavy_baselines_do_not_cover_the_tick_marks(compiler):
    (line, tick), _ = _draw(
        compiler,
        Axis(ticks=(5,), grid=False, line=Stroke(width=pt(8)), label_policy="none"),
        None,
    )
    assert tick.end.y - (line.start.y + line.width / 2) == pt(3.5)

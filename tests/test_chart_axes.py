import pytest

from deckkit.canvas import Stroke
from deckkit.charts import Axis, Chart, LinearScaleSpec, RuleMark
from deckkit.drawables import DrawableLine, DrawableText
from deckkit.units import pt


def _draw(compiler, x, y):
    scale = LinearScaleSpec(domain=(0, 10))
    chart = Chart(
        RuleMark(x=-1),
        x_scale=scale,
        y_scale=scale,
        x_axis=x,
        y_axis=y,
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
    assert not labels and len(lines) > 15
    assert all(line.bounds.height == pt(76) for line in lines)


@pytest.mark.parametrize("name", ["line", "tick_mark"])
def test_optional_strokes_reject_booleans(name):
    with pytest.raises(TypeError, match=name):
        Axis(**{name: False})

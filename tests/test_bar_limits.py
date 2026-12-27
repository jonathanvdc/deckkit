"""Missing observations and values outside the displayed quantitative range."""

import pytest

from deckkit.charts import (
    BarMark,
    Chart,
    DataLabel,
    LinearScaleSpec,
    LogScaleSpec,
    RuleMark,
    value,
)
from deckkit.drawables import DrawableLine, DrawableRectangle, DrawableText
from deckkit.units import pt


def render(compiler, mark, **options):
    chart = Chart(mark, x_axis=None, y_axis=None, legend=None, **options).frame(
        width=pt(480), height=pt(320)
    )
    nodes = list(compiler.compile_view(chart).drawable.walk())
    return (
        [n for n in nodes if isinstance(n, DrawableRectangle)],
        [n for n in nodes if isinstance(n, DrawableText)],
    )


@pytest.mark.parametrize("horizontal", [False, True])
def test_missing_group_keeps_band_and_color_slots_without_affecting_log_domain(
    compiler, horizontal
):
    category = value("Kernel", lambda r: "A")
    amount = value("Speedup", lambda r: r[1])
    mark = BarMark(
        [("first", 2), ("absent", None), ("last", 0.5)],
        x=amount if horizontal else category,
        y=category if horizontal else amount,
        orientation="horizontal" if horizontal else "vertical",
        position="grouped",
        color=value("Engine", lambda r: r[0]),
        baseline=1,
        missing_label="×",
        key=lambda r: r[0],
        label=lambda r: f"{r[1]:g}",
    )
    x, y, color = mark.prepare().domain_contributions()
    assert (x if horizontal else y).values == (2, 0.5, 1)
    assert color.values == ("first", "absent", "last")
    scale = LogScaleSpec(base=2)
    bars, text = render(
        compiler,
        mark,
        label_policy="automatic",
        **({"x_scale": scale} if horizontal else {"y_scale": scale}),
    )
    assert [t.text for t in text if t.text != "×"] == ["2", "0.5"]
    (marker,) = [t for t in text if t.text == "×"]
    assert marker.identity.endswith(
        "key:missing:series:Speedup/group:'absent'/datum:absent"
    )
    first, last = [bar.bounds for bar in bars]
    box = marker.bounds
    if horizontal:
        assert first.y + first.height < box.y < box.y + box.height < last.y
        assert (box.x + box.width / 2).points == pytest.approx(first.x.points)
    else:
        assert first.x + first.width < box.x < box.x + box.width < last.x
        assert (box.y + box.height / 2).points == pytest.approx(last.y.points)


def test_missing_bars_default_to_gaps_and_zero_is_still_labeled(compiler):
    mark = BarMark(
        [(1, None), (2, 0), (3, 3)],
        x=value("Name", lambda r: str(r[0])),
        y=value("Amount", lambda r: r[1]),
        label=lambda r: f"{r[1]:g}",
    )
    x, y = mark.prepare().domain_contributions()
    assert x.values == ("1", "2", "3")
    assert y.values == (0, 3, 0)
    bars, labels = render(compiler, mark)
    assert len(bars) == 1
    assert [t.text for t in labels] == ["0", "3"]


def test_all_missing_values_keep_categories_and_markers_inside_plot(compiler):
    mark = BarMark(
        ["A", "B"],
        x=value("Name", str),
        y=value("Amount", lambda r: None),
        missing_label="N/A",
    )
    bars, labels = render(compiler, mark, y_scale=LinearScaleSpec(domain=(0, 10)))
    assert not bars
    assert [t.text for t in labels] == ["N/A", "N/A"]
    assert all(
        (t.bounds.y + t.bounds.height).points == pytest.approx(308) for t in labels
    )


@pytest.mark.parametrize("horizontal", [False, True])
def test_clipped_bar_stops_at_scale_limit_and_labels_original_magnitude(
    compiler, horizontal
):
    category = value("Name", str)
    amount = value("Speedup", float)
    mark = BarMark(
        [0.00023, 0.5, 2, 15.5],
        x=amount if horizontal else category,
        y=category if horizontal else amount,
        orientation="horizontal" if horizontal else "vertical",
        baseline=1,
        clipped_label=True,
        key=str,
    )
    scale = LogScaleSpec(domain=(0.5, 2), base=2)
    options = {"x_scale": scale} if horizontal else {"y_scale": scale}
    rule = RuleMark(x=1) if horizontal else RuleMark(y=1)
    chart = Chart(
        rule, mark, x_axis=None, y_axis=None, label_policy="automatic", **options
    )
    nodes = list(
        compiler.compile_view(
            chart.frame(width=pt(560), height=pt(300))
        ).drawable.walk()
    )
    (line,) = [n for n in nodes if isinstance(n, DrawableLine)]
    low, lower_limit, upper_limit, high = [
        n.bounds for n in nodes if isinstance(n, DrawableRectangle)
    ]
    labels = [n for n in nodes if isinstance(n, DrawableText)]
    assert [t.text for t in labels] == ["0.00023", "15.5"]
    assert labels[1].identity.endswith("key:label:series:Speedup/datum:15.5")
    below, above = [t.bounds for t in labels]
    if horizontal:
        assert low.x == lower_limit.x and high.width == upper_limit.width
        assert line.start.x == high.x
        assert pt(12) <= below.x < below.x + below.width < low.x
        assert high.x + high.width < above.x < above.x + above.width <= pt(548)
    else:
        assert low.height == lower_limit.height and high.y == upper_limit.y
        assert line.start.y == low.y
        assert pt(11.999) <= above.y < above.y + above.height < high.y
        assert low.y + low.height < below.y < below.y + below.height <= pt(288.001)


def test_custom_clipped_label_overrides_regular_formatter_only_beyond_limits(compiler):
    def clipped(v):
        assert v > 10
        return f"{v} ms"

    def render_step(reveal):
        mark = BarMark(
            [3, 10, 200, None],
            x=value("Name", str),
            y=value("Time", lambda v: v),
            label=lambda v: str(v) if v == 3 else None,
            clipped_label=clipped,
            missing_label="×",
            visible=lambda v: reveal or v == 3,
            key=str,
        )
        return render(
            compiler,
            mark,
            y_scale=LinearScaleSpec(domain=(0, 10)),
            label_policy="automatic",
        )

    before, before_labels = render_step(False)
    bars, labels = render_step(True)
    assert len(before) == len(before_labels) == 1
    assert before[0].bounds == bars[0].bounds
    assert {t.text for t in labels} == {"3", "200 ms", "×"}
    assert before_labels[0].bounds == next(t.bounds for t in labels if t.text == "3")


def test_out_of_range_baseline_clips_at_near_edge_and_skips_disjoint_bars(compiler):
    mark = BarMark(
        [-5, 5, 1e308, None],
        x=value("Name", str),
        y=value("Amount", lambda v: v),
        label=lambda v: f"{v:g}",
        missing_label="×",
    )
    bars, labels = render(compiler, mark, y_scale=LinearScaleSpec(domain=(1, 10)))
    assert [t.text for t in labels] == ["5", "1e+308"]
    assert all(
        (bar.bounds.y + bar.bounds.height).points == pytest.approx(308) for bar in bars
    )
    assert labels[1].bounds.y + labels[1].bounds.height < bars[1].bounds.y


def test_clipped_labels_can_be_inside_or_suppressed(compiler):
    def draw(flag):
        mark = BarMark(
            [42],
            x=value("X", str),
            y=value("Y", float),
            label=DataLabel(text=str, position="inside"),
            clipped_label=flag,
        )
        return render(compiler, mark, y_scale=LinearScaleSpec(domain=(0, 10)))

    bars, labels = draw(True)
    assert labels[0].text == "42"
    assert labels[0].bounds.y == bars[0].bounds.y + pt(4)
    assert not draw(False)[1]


@pytest.mark.parametrize("invalid", [0, -1, float("inf"), float("nan")])
def test_missing_support_preserves_log_validation(compiler, invalid):
    mark = BarMark(
        [None, invalid],
        x=value("X", str),
        y=value("Y", lambda v: v),
        baseline=1,
        clipped_label=True,
    )
    with pytest.raises(ValueError, match="positive|finite"):
        render(compiler, mark, y_scale=LogScaleSpec(domain=(0.5, 2)))


@pytest.mark.parametrize("baseline,offscreen", [(0, -1), (10, 11)])
def test_only_the_value_on_a_limit_retains_a_bar_guide(compiler, baseline, offscreen):
    mark = BarMark(
        [baseline, offscreen],
        x=value("Name", str),
        y=value("Amount", float),
        baseline=baseline,
        label=True,
        clipped_label=True,
    )
    bars, labels = render(compiler, mark, y_scale=LinearScaleSpec(domain=(0, 10)))
    assert not bars
    assert [n.text for n in labels] == [str(baseline)]

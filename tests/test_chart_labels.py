"""Automatic placement uses the final chart geometry and themed text metrics."""

from itertools import combinations

import pytest

from deckkit.charts import (
    BarMark,
    Chart,
    CompositeChartContent,
    DataLabel,
    LinearScaleSpec,
    PointMark,
    value,
)
from deckkit.drawables import (
    DrawableEllipse,
    DrawableLine,
    DrawableRectangle,
    DrawableText,
)
from deckkit.themes import ChartDataLabelTextStyle, Typography
from deckkit.units import pt


def _nodes(compiler, chart, width=340, height=200):
    return list(
        compiler.compile_view(
            chart.frame(width=pt(width), height=pt(height))
        ).drawable.walk()
    )


def _separate(a, b):
    return (
        a.x + a.width <= b.x
        or b.x + b.width <= a.x
        or a.y + a.height <= b.y
        or b.y + b.height <= a.y
    )


def test_default_keeps_fixed_anchors_and_invalid_policy_is_rejected(compiler):
    mark = PointMark(
        ["A", "B"], x=value("X", lambda _: 1), y=value("Y", lambda _: 1), label=str
    )
    chart = Chart(mark, x_axis=None, y_axis=None)
    assert chart.label_policy == "all"
    a, b = [n.bounds for n in _nodes(compiler, chart) if isinstance(n, DrawableText)]
    assert a.x == b.x and a.y == b.y
    with pytest.raises(ValueError, match="label policy"):
        Chart(mark, label_policy="stack")


def test_automatic_labels_pack_across_marks_at_plot_edge(compiler):
    def point(name, y):
        return PointMark(
            [name],
            x=value("X", lambda _: 1),
            y=value("Y", lambda _: y),
            key=str,
            label=str,
        )

    chart = Chart(
        CompositeChartContent(point("Middle", 0.99), point("Upper", 1)),
        point("Lower", 0.98),
        x_axis=None,
        y_axis=None,
        label_policy="automatic",
        x_scale=LinearScaleSpec(domain=(0, 1)),
        y_scale=LinearScaleSpec(domain=(0, 1)),
    )
    style = Typography(compiler.environment[ChartDataLabelTextStyle].font, pt(21))
    nodes = _nodes(
        compiler,
        chart.with_token(ChartDataLabelTextStyle, ChartDataLabelTextStyle.set(style)),
    )
    labels = sorted(
        (n for n in nodes if isinstance(n, DrawableText)), key=lambda t: t.bounds.y
    )
    assert [n.text for n in labels] == ["Upper", "Middle", "Lower"]
    assert len({n.bounds.x for n in labels}) == 1
    assert labels[0].bounds.y.points == pytest.approx(12)
    assert all(n.bounds.x + n.bounds.width <= pt(328.001) for n in labels)
    assert all(_separate(a.bounds, b.bounds) for a, b in combinations(labels, 2))
    assert all(
        n.identity.endswith("key:label:series:Y/datum:" + n.text) for n in labels
    )
    leaders = [n for n in nodes if isinstance(n, DrawableLine)]
    assert len(leaders) == 2
    for line in leaders:
        assert line.start.x < line.end.x < labels[0].bounds.x
        assert line.color == labels[0].color


def test_point_can_switch_sides_to_avoid_an_unlabeled_point(compiler):
    chart = Chart(
        PointMark(
            [5, 6],
            x=value("X", float),
            y=value("Y", lambda _: 0),
            label=lambda x: "Here" if x == 5 else None,
        ),
        x_scale=LinearScaleSpec(domain=(0, 10)),
        x_axis=None,
        y_axis=None,
        label_policy="automatic",
    )
    nodes = _nodes(compiler, chart)
    first, second = [n.bounds for n in nodes if isinstance(n, DrawableEllipse)]
    (label,) = [n.bounds for n in nodes if isinstance(n, DrawableText)]
    assert label.x + label.width < first.x < second.x


@pytest.mark.parametrize("horizontal", [True, False])
@pytest.mark.parametrize("amount", [1, -1])
def test_grouped_labels_stagger_and_reserve_hidden_bars(compiler, horizontal, amount):
    def draw(reveal):
        category, magnitude = (
            value("Category", lambda _: "A"),
            value("Value", lambda _: amount),
        )
        bars = BarMark(
            ["a", "b"],
            x=magnitude if horizontal else category,
            y=category if horizontal else magnitude,
            orientation="horizontal" if horizontal else "vertical",
            color=value("Series", str),
            position="grouped",
            key=str,
            label=lambda name: "Value " + name,
            visible=lambda name: reveal or name == "b",
        )
        scale = LinearScaleSpec(domain=(-4, 4))
        chart = Chart(
            bars,
            label_policy="automatic",
            x_axis=None,
            y_axis=None,
            legend=None,
            x_scale=scale if horizontal else None,
            y_scale=None if horizontal else scale,
        )
        return _nodes(
            compiler, chart, 720 if horizontal else 140, 56 if horizontal else 280
        )

    (before,) = [n for n in draw(False) if isinstance(n, DrawableText)]
    nodes = draw(True)
    a, b = [n for n in nodes if isinstance(n, DrawableText)]
    bars = [n for n in nodes if isinstance(n, DrawableRectangle)]
    assert before.bounds == b.bounds and before.identity == b.identity
    assert _separate(a.bounds, b.bounds)
    assert all(_separate(t.bounds, bar.bounds) for t in [a, b] for bar in bars)
    if horizontal:
        assert (b.bounds.x - a.bounds.x).points * amount > 0
    else:
        assert (b.bounds.y - a.bounds.y).points * amount < 0


def test_automatic_inside_labels_stay_on_their_own_bars(compiler):
    chart = Chart(
        BarMark(
            [1, 100],
            x=value("Name", str),
            y=value("Time", float),
            label=DataLabel(text=str, position="inside"),
        ),
        label_policy="automatic",
        x_axis=None,
        y_axis=None,
    )
    nodes = _nodes(compiler, chart)
    (label,) = [n for n in nodes if isinstance(n, DrawableText)]
    assert label.text == "100"
    small, large = [n.bounds for n in nodes if isinstance(n, DrawableRectangle)]
    assert _separate(small, label.bounds)
    assert (
        large.y
        < label.bounds.y
        < label.bounds.y + label.bounds.height
        < large.y + large.height
    )


def test_no_room_omits_only_labels_and_preserves_point_positions(compiler):
    def draw(label):
        chart = Chart(
            PointMark([1, 2], x=value("X", float), y=value("Y", float), label=label),
            x_axis=None,
            y_axis=None,
            label_policy="automatic",
        )
        return _nodes(compiler, chart, 130, 100)

    nodes = draw(lambda _: "Too long to fit inside the plot")
    assert not any(isinstance(n, DrawableText) for n in nodes)
    assert [n.bounds for n in nodes if isinstance(n, DrawableEllipse)] == [
        n.bounds for n in draw(None) if isinstance(n, DrawableEllipse)
    ]

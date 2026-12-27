"""Automatic placement uses the final chart geometry and themed text metrics."""

from itertools import combinations

import pytest

from deckkit.charts import (
    BarMark,
    Chart,
    CompositeChartContent,
    DataLabel,
    LinearScaleSpec,
    LineMark,
    PointMark,
    value,
)
from deckkit.drawables import (
    DrawableEllipse,
    DrawableLine,
    DrawablePath,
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


def test_direct_labels_follow_each_series_across_gaps_in_input_order(compiler):
    rows = [
        ("A", 1, 1),
        ("B", 1, 2),
        ("A", 3, 2),
        ("B", 2, None),
        ("A", 2, 3),
        ("B", 3, 4),
        ("A", 4, None),
        ("C", 4, None),
    ]
    chart = Chart(
        LineMark(
            rows,
            x=value("X", lambda r: r[1]),
            y=value("Y", lambda r: r[2]),
            color=value("Engine", lambda r: r[0]),
            label=True,
            key=lambda r: r[1],
        ),
        legend=None,
        x_axis=None,
        y_axis=None,
    )
    nodes = _nodes(compiler, chart)
    a, b = [n for n in nodes if isinstance(n, DrawableText)]
    assert (a.text, b.text) == ("A", "B")
    (path,) = [n for n in nodes if isinstance(n, DrawablePath)]
    assert a.color == path.stroke != b.color
    # One dot at the connected endpoint and one per isolated B observation.
    dots = [n for n in nodes if isinstance(n, DrawableEllipse)]
    assert len(dots) == 3
    assert sum(dot.fill == b.color for dot in dots) == 2
    assert a.bounds.x < b.bounds.x
    assert (a.bounds.y + a.bounds.height / 2).points == pytest.approx(
        path.commands[-1].point.y.points
    )
    assert b.bounds.y < a.bounds.y
    assert len({a.identity, b.identity}) == 2


@pytest.mark.parametrize(("series", "expected"), [(None, "Time"), ("Build", "Build")])
def test_direct_label_uses_series_or_axis_name_and_themed_measurement(
    compiler, series, expected
):
    chart = Chart(
        LineMark(
            [1, 2],
            x=value("X", float),
            y=value("Time", float),
            label=True,
            series=series,
        ),
        x_axis=None,
        y_axis=None,
    )
    style = Typography(compiler.environment[ChartDataLabelTextStyle].font, pt(22))
    nodes = _nodes(
        compiler,
        chart.with_token(ChartDataLabelTextStyle, ChartDataLabelTextStyle.set(style)),
    )
    (label,) = [n for n in nodes if isinstance(n, DrawableText)]
    assert label.text == expected and label.font_size == pt(22)
    assert (label.bounds.x + label.bounds.width).points == pytest.approx(328)
    assert label.bounds.y.points == pytest.approx(12)


def test_custom_direct_label_selects_last_drawn_observation(compiler):
    def render(limit):
        return _nodes(
            compiler,
            Chart(
                LineMark(
                    [(1, 1), (2, 2), (3, 3), (4, None), (5, 5)],
                    x=value("X", lambda r: r[0]),
                    y=value("Time", lambda r: r[1]),
                    label=lambda r: f"{r[1]} ms",
                    visible=lambda r: r[0] <= limit,
                    point_radius=pt(0),
                    series="Build",
                ),
                x_axis=None,
                y_axis=None,
            ),
        )

    (before,) = [n for n in render(2) if isinstance(n, DrawableText)]
    nodes = render(5)
    (after,) = [n for n in nodes if isinstance(n, DrawableText)]
    assert (before.text, after.text) == ("2 ms", "3 ms")
    assert before.identity == after.identity
    assert not any(isinstance(n, DrawableEllipse) for n in nodes)
    assert not any(isinstance(n, DrawableText) for n in render(1))


def test_direct_labels_reserve_hidden_series_during_reveals(compiler):
    def render(reveal):
        rows = [
            (name, x, y)
            for name, y in [("Long series name", 52), ("B", 50), ("C", 48)]
            for x in (1, 2)
        ]
        chart = Chart(
            LineMark(
                rows,
                x=value("X", lambda r: r[1]),
                y=value("Y", lambda r: r[2]),
                color=value("Name", lambda r: r[0]),
                key=lambda r: r[1],
                label=True,
                visible=lambda r: reveal or r[0] == "C",
            ),
            y_scale=LinearScaleSpec(domain=(0, 100)),
            legend=None,
            x_axis=None,
            y_axis=None,
            label_policy="automatic",
        )
        return _nodes(compiler, chart, width=500)

    initial = render(False)
    final = render(True)
    (first,) = [n for n in initial if isinstance(n, DrawableText)]
    assert first.text == "C"
    assert len([n for n in initial if isinstance(n, DrawableEllipse)]) == 1
    labels = [n for n in final if isinstance(n, DrawableText)]
    assert len(labels) == 3 and all(
        _separate(a.bounds, b.bounds) for a, b in combinations(labels, 2)
    )
    assert first.bounds == labels[-1].bounds and first.identity == labels[-1].identity
    assert len([n for n in final if isinstance(n, DrawableLine)]) == 2


@pytest.mark.parametrize("label", [False, None, lambda row: None])
def test_opt_out_keeps_unlabeled_line_geometry(compiler, label):
    mark = LineMark([1, 2], x=value("X", float), y=value("Y", float), label=label)
    nodes = _nodes(compiler, Chart(mark, x_axis=None, y_axis=None))
    assert not any(isinstance(n, (DrawableText, DrawableEllipse)) for n in nodes)
    (path,) = [n for n in nodes if isinstance(n, DrawablePath)]
    assert path.commands[-1].point.x == pt(326)


def test_line_rejects_invalid_label():
    with pytest.raises(TypeError, match="label"):
        LineMark([1], x=value("X", float), y=value("Y", float), label=123)


@pytest.mark.parametrize("first", [True, False])
def test_automatic_leaders_do_not_cross_labels_or_shift_them_on_reveal(compiler, first):
    data = [(0.5, 1, "A"), (0.5, 0.99, "B"), (0.5, 0.98, "D")]
    data.insert(0 if first else len(data), (0.445, 0.82, "C"))

    def render(reveal):
        points = PointMark(
            data,
            x=value("x", lambda row: row[0]),
            y=value("y", lambda row: row[1]),
            label=lambda row: row[2],
            visible=lambda row: reveal or row[2] not in "BD",
        )
        scale = LinearScaleSpec(domain=(0, 1))
        chart = Chart(
            points,
            x_axis=None,
            y_axis=None,
            x_scale=scale,
            y_scale=scale,
            label_policy="automatic",
        )
        nodes = _nodes(compiler, chart, 380, 220)
        labels = {n.text: n.bounds for n in nodes if isinstance(n, DrawableText)}
        for line in (n for n in nodes if isinstance(n, DrawableLine)):
            assert all(
                box.clip_interval(line.start, line.end) is None
                for box in labels.values()
            )
        return labels

    partial, full = render(False), render(True)
    assert partial["C"] == full["C"]
    assert partial.items() <= full.items()

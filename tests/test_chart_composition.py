"""Invariants shared by marks, scales, legends and the chart layout pass."""

import pytest

from deckkit.canvas import CanvasText
from deckkit.charts import (
    Axis,
    BandScaleSpec,
    BarMark,
    Chart,
    ChartContent,
    ChartOverflow,
    CompositeChartContent,
    DataLabel,
    IntervalMark,
    LabelRequest,
    Legend,
    LegendEntry,
    LinearScaleSpec,
    LineMark,
    LogScaleSpec,
    MarkLayout,
    MarkPlan,
    OrdinalScaleSpec,
    PointMark,
    PreparedChartContent,
    RuleMark,
    value,
)
from deckkit.drawables import (
    Bounds,
    DrawableEllipse,
    DrawableLine,
    DrawablePath,
    DrawableRectangle,
    DrawableText,
)
from deckkit.geometry import Point
from deckkit.themes import Color
from deckkit.units import pt

RED = Color("#DD0000")
BLUE = Color("#0000DD")


def draw(compiler, *marks, width=380, height=220, **opts):
    options = {
        "x_axis": None,
        "y_axis": None,
        "legend": None,
        "label_policy": "automatic",
    }
    options.update(opts)
    view = Chart(*marks, **options).frame(width=pt(width), height=pt(height))
    return list(compiler.compile_view(view).drawable.walk())


def of_type(nodes, kind):
    return [node for node in nodes if isinstance(node, kind)]


@pytest.mark.parametrize("policy", ["automatic", "all"])
def test_long_labels_cannot_reverse_diverging_bars(compiler, policy):
    mark = BarMark(
        [-1, 1],
        x=value("Amount", float),
        y=value("Row", str),
        orientation="horizontal",
        label=lambda _: "This label cannot fit in this chart",
    )
    nodes = draw(compiler, mark, width=100, label_policy=policy)
    negative, positive = of_type(nodes, DrawableRectangle)
    assert negative.bounds.x == pt(12)
    assert negative.bounds.x + negative.bounds.width == positive.bounds.x == pt(50)
    assert positive.bounds.x + positive.bounds.width == pt(88)
    if policy == "automatic":
        assert not of_type(nodes, DrawableText)


@pytest.mark.parametrize("scale", [None, BandScaleSpec(domain=(2024, 2025))])
def test_reference_inherits_integer_band_kind(compiler, scale):
    nodes = draw(
        compiler,
        RuleMark(x=2024),
        BarMark([2024, 2025], x=value("Year", int), y=value("Value", lambda _: 1)),
        x_scale=scale,
    )
    bar = of_type(nodes, DrawableRectangle)[0].bounds
    (rule,) = of_type(nodes, DrawableLine)
    assert rule.start.x == bar.x + bar.width / 2


def test_annotation_can_opt_out_of_expanding_domain(compiler):
    bars = BarMark([2], x=value("Name", str), y=value("Amount", float))
    nodes = draw(compiler, bars, RuleMark(y=5, include_in_domain=False))
    assert not of_type(nodes, DrawableLine)
    assert of_type(nodes, DrawableRectangle)[0].bounds.height == pt(196)


def test_grouped_bars_ignore_other_marks_palette_entries(compiler):
    x = value("Task", lambda _: "Build")
    y = value("Duration", lambda _: 1)
    series = value("Series", str)
    bars = BarMark(["A", "B"], x=x, y=y, color=series, position="grouped", key=x)

    def widths(color):
        nodes = draw(compiler, bars, PointMark(["Target"], x=x, y=y, color=color))
        return [(n.identity, n.bounds) for n in of_type(nodes, DrawableRectangle)]

    assert widths(None) == widths(series)
    assert len({key for key, _ in widths(series)}) == 2


def test_independent_grouping_reserves_absent_slots_and_uses_series_paint(compiler):
    mark = BarMark(
        ["A", "C"],
        x=value("Task", lambda _: "Compile"),
        y=value("Time", lambda _: 4),
        group=value("Experiment", str),
        group_domain=("C", "B", "A"),
        position="grouped",
        fill=lambda row: RED if row == "C" else BLUE,
        label=DataLabel(text=str, color="series"),
        key=lambda _: "Compile",
    )
    nodes = draw(compiler, mark)
    a, c = of_type(nodes, DrawableRectangle)
    assert c.bounds.x + c.bounds.width * 2 < a.bounds.x
    assert (
        [n.color for n in of_type(nodes, DrawableText)]
        == [a.color, c.color]
        == ["#0000DD", "#DD0000"]
    )
    with pytest.raises(ValueError, match="domain"):
        BarMark(
            ["A", "C"],
            x=value("Task", str),
            y=value("Time", lambda _: 1),
            group=value("Experiment", str),
            group_domain=("A",),
        ).prepare()


def test_lines_with_same_paint_have_distinct_runs_and_end_labels(compiler):
    rows = [("A", 1, 1), ("B", 1, 3), ("A", 2, 2), ("B", 2, 4)]
    lines = LineMark(
        rows,
        x=value("x", lambda r: r[1]),
        y=value("y", lambda r: r[2]),
        group=value("Experiment", lambda r: r[0]),
        color=value("Machine", lambda _: "CPU"),
        label=DataLabel(position="end", color=RED),
        key=lambda r: r[1],
    )
    nodes = draw(compiler, lines, legend=Legend(position="top", title=""))
    a, b = of_type(nodes, DrawablePath)
    assert a.stroke == b.stroke and a.identity != b.identity
    labels = of_type(nodes, DrawableText)
    assert [(n.text, n.color) for n in labels[:2]] == [
        ("A", "#DD0000"),
        ("B", "#DD0000"),
    ]
    assert labels[2].text == "CPU"
    assert any(
        "legend" in l.identity and l.color == a.stroke
        for l in of_type(nodes, DrawableLine)
    )


def test_label_margin_cannot_display_out_of_domain_data(compiler):
    x = value("x", float)
    y = value("y", lambda _: 0.5)
    fixed = LinearScaleSpec(domain=(0, 1))
    nodes = draw(
        compiler,
        PointMark([1.1], x=x, y=y, label=lambda _: "Outside"),
        LineMark([0, 0.8, 1.1], x=x, y=y, label=lambda x: f"Last {x}"),
        RuleMark(x=1),
        x_scale=fixed,
        y_scale=fixed,
        label_policy="all",
    )
    (rule,) = of_type(nodes, DrawableLine)
    (path,) = of_type(nodes, DrawablePath)
    (dot,) = of_type(nodes, DrawableEllipse)
    assert rule.start.x < pt(368)
    assert path.commands[-1].point.x == rule.start.x
    assert dot.bounds.x < rule.start.x
    assert [n.text for n in of_type(nodes, DrawableText)] == ["Last 0.8"]


@pytest.mark.parametrize(
    "obstacle",
    [
        RuleMark(y=0.5),
        LineMark([0, 1], x=value("x", float), y=value("y", lambda _: 0.5)),
    ],
)
def test_automatic_labels_avoid_strokes(compiler, obstacle):
    fixed = LinearScaleSpec(domain=(0, 1))
    point = PointMark(
        [0.5], x=value("x", float), y=value("y", float), label=lambda _: "Here"
    )
    nodes = draw(compiler, point, obstacle, x_scale=fixed, y_scale=fixed)
    (text,) = of_type(nodes, DrawableText)
    assert text.bounds.y + text.bounds.height < pt(110) or text.bounds.y > pt(110)


def test_hidden_and_missing_points_preserve_positions(compiler):
    def render(reveal):
        mark = PointMark(
            [(1, 1), (2, None), (3, 4)],
            x=value("x", lambda r: r[0]),
            y=value("y", lambda r: r[1]),
            label=True,
            visible=lambda r: reveal or r[0] == 1,
            key=lambda r: r[0],
        )
        return draw(compiler, mark)

    before, after = render(False), render(True)
    assert [n.text for n in of_type(after, DrawableText)] == ["1", "4"]
    for kind in (DrawableText, DrawableEllipse):
        (n,) = of_type(before, kind)
        assert n.bounds == of_type(after, kind)[0].bounds


def test_custom_content_can_measure_and_request_labels(compiler):
    class Custom(PreparedChartContent):
        def domain_contributions(self):
            return ()

        def plan(self, context):
            return MarkPlan(self.layout, labels=ChartOverflow(right=pt(100)))

        def layout(self, context):
            data = context.data_bounds
            assert data.width == context.plot_bounds.width - pt(100)
            box = Bounds(data.x + data.width, pt(70), pt(0), pt(0))
            text = CanvasText("Test", Point(box.x + pt(6), box.y))
            return MarkLayout(labels=[LabelRequest(text, box)])

    (label,) = of_type(draw(compiler, Custom()), DrawableText)
    assert label.text == "Test"


@pytest.mark.parametrize(
    "scale", [LogScaleSpec(domain=(0.5, 2)), LinearScaleSpec(domain=(0.5, 2))]
)
def test_axis_ticks_use_original_units_and_filter_to_domain(compiler, scale):
    nodes = draw(
        compiler,
        RuleMark(y=1),
        y_scale=scale,
        y_axis=Axis(ticks=(0.1, 0.75, 1, 1.25, 3)),
    )
    assert [n.text for n in of_type(nodes, DrawableText)] == ["0.75", "1", "1.25"]


def test_explicit_palette_alone_creates_no_legend(compiler):
    nodes = draw(
        compiler,
        RuleMark(x=1),
        color_scale=OrdinalScaleSpec((RED,), domain=("Unused",)),
        legend=Legend(),
    )
    assert not of_type(nodes, DrawableText)


def test_oversized_legend_entry_wraps_within_frame(compiler):
    title = "Measurements from two consecutive observations"
    legend = Legend(position="bottom", entries=(LegendEntry(title, BLUE, "line"),))
    nodes = draw(compiler, RuleMark(y=1), width=210, height=350, legend=legend)
    labels = of_type(nodes, DrawableText)
    assert len(labels) > 1 and " ".join(n.text for n in labels) == title
    assert all(
        pt(12) <= n.bounds.x and n.bounds.x + n.bounds.width <= pt(198.001)
        for n in labels
    )
    with pytest.raises(ValueError, match="Legend is too tall"):
        draw(compiler, RuleMark(y=1), width=210, height=60, legend=legend)


def test_interval_gaps_and_visibility_keep_bands_and_domains(compiler):
    def render(reveal):
        mark = IntervalMark(
            [("A", 3, 2, 4), ("B", None, None, None), ("C", 8, 6, 10)],
            category=value("Row", lambda r: r[0]),
            estimate=value("Value", lambda r: r[1]),
            lower=value("Low", lambda r: r[2]),
            upper=value("High", lambda r: r[3]),
            visible=lambda r: reveal or r[0] == "A",
        )
        magnitude, category = mark.prepare().domain_contributions()
        assert magnitude.values == (3, 2, 4, 8, 6, 10)
        assert category.values == ("A", "B", "C")
        return of_type(draw(compiler, mark), DrawableEllipse)

    (first,) = render(False)
    a, c = render(True)
    assert first.bounds == a.bounds and c.bounds.y < a.bounds.y


def test_explicit_group_domain_does_not_override_legend_order(compiler):
    rows = ["A", "B"]
    mark = BarMark(
        rows,
        x=value("Task", lambda _: "Task"),
        y=value("Value", lambda _: 1),
        position="grouped",
        color=value("Series", str),
        group_domain=("B", "A"),
    )
    nodes = draw(
        compiler,
        mark,
        legend=Legend(position="top", title=""),
        color_scale=OrdinalScaleSpec((RED, BLUE), domain=("A", "B")),
    )
    a, b = [n for n in of_type(nodes, DrawableRectangle) if "legend" not in n.identity]
    assert b.bounds.x < a.bounds.x
    assert [n.text for n in of_type(nodes, DrawableText)] == ["A", "B"]


def test_clipped_label_keeps_precision_near_limit(compiler):
    nodes = draw(
        compiler,
        BarMark(
            [1.00000001],
            x=value("Row", str),
            y=value("Value", float),
            clipped_label=DataLabel(color=RED),
        ),
        y_scale=LinearScaleSpec(domain=(0, 1)),
    )
    (label,) = of_type(nodes, DrawableText)
    assert (label.text, label.color) == ("1.00000001", "#DD0000")


def test_default_ticks_keep_distinct_numeric_values_and_integer_categories(compiler):
    observations = range(1000000, 1000005)
    points = PointMark(observations, x=value("x", int), y=value("y", int))

    def labels(mark, **options):
        nodes = draw(compiler, mark, width=800, **options)
        return [n.text for n in of_type(nodes, DrawableText)]

    assert labels(points, x_axis=Axis()) == list(map(str, observations))
    assert labels(points, x_axis=Axis(formatter=lambda _: "tick")) == ["tick"] * 5
    assert labels(
        points, x_axis=Axis(tick_count=2), x_scale=LinearScaleSpec(domain=(1, 9))
    ) == ["1", "9"]
    bars = BarMark(
        [20260101, 20260102], x=value("day", int), y=value("count", lambda _: 1)
    )
    assert labels(bars, x_axis=Axis()) == ["20260101", "20260102"]


@pytest.mark.parametrize("scale", [None, BandScaleSpec(domain=(2024, 2025))])
def test_positions_follow_shared_integer_bands(compiler, scale):
    years = (2024, 2025)
    x = value("Year", int)
    y = value("Result", lambda year: 1)
    nodes = draw(
        compiler,
        LineMark(years, x=x, y=y),
        PointMark(years, x=x, y=y),
        BarMark(years, x=x, y=y),
        x_scale=scale,
    )
    centers = [
        r.bounds.x + r.bounds.width / 2 for r in of_type(nodes, DrawableRectangle)
    ]
    assert [
        p.bounds.x + p.bounds.width / 2 for p in of_type(nodes, DrawableEllipse)
    ] == centers
    (line,) = of_type(nodes, DrawablePath)
    assert [c.point.x for c in line.commands] == centers


def test_reference_behind_bars_does_not_reorder_categories(compiler):
    bars = BarMark(
        ["Jan", "Feb", "Mar"], x=value("Month", str), y=value("Sales", lambda _: 1)
    )
    nodes = draw(compiler, RuleMark(x="Mar"), bars)
    first, second, last = of_type(nodes, DrawableRectangle)
    assert first.bounds.x < second.bounds.x < last.bounds.x
    (rule,) = of_type(nodes, DrawableLine)
    assert rule.start.x == last.bounds.x + last.bounds.width / 2


@pytest.mark.parametrize("mark_type", [LineMark, BarMark, PointMark])
@pytest.mark.parametrize("missing", [True, False])
def test_color_domain_covers_all_series_even_if_not_drawn(compiler, mark_type, missing):
    mark = mark_type(
        ["known", "absent"],
        x=value("x", lambda _: 1),
        y=value("y", lambda row: None if row == "absent" and missing else 1),
        visible=lambda row: missing or row == "known",
        color=value("series", str),
    )
    with pytest.raises(ValueError, match="color domain.*'absent'"):
        draw(compiler, mark, color_scale=OrdinalScaleSpec((RED,), domain=("known",)))


def test_nested_marks_prepare_once_per_render(compiler):
    events = []

    class Spec(ChartContent):
        def prepare(self):
            events.append("prepare")
            return Snapshot()

    class Snapshot(PreparedChartContent):
        def domain_contributions(self):
            events.append("domains")
            return ()

        def plan(self, context):
            events.append("measure")
            return MarkPlan(self.layout)

        def layout(self, context):
            events.append("layout")
            return MarkLayout()

    spec = CompositeChartContent(CompositeChartContent(Spec()), RuleMark(x=0))
    for _ in range(2):
        draw(compiler, spec)
    assert events == ["prepare", "domains", "measure", "layout"] * 2


@pytest.mark.parametrize("kind", [PointMark, BarMark, LineMark])
def test_position_and_color_channels_run_once_per_row_per_render(compiler, kind):
    from collections import Counter

    calls = Counter()

    def channel(name):
        def get(row):
            calls[name] += 1
            return row[name]

        return value(name, get)

    data = [{"x": 0, "y": 1, "color": "a"}, {"x": 1, "y": 2, "color": "a"}]
    mark = kind(
        data, x=channel("x"), y=channel("y"), color=channel("color"), label=True
    )
    assert not calls
    for n in range(1, 3):
        draw(compiler, mark)
        assert calls == {"x": 2 * n, "y": 2 * n, "color": 2 * n}


def test_grouped_bar_slots_and_paints_follow_updated_rows(compiler):
    rows = [["A", 1], ["B", 2]]
    bars = BarMark(
        rows,
        x=value("task", lambda _: "compile"),
        y=value("duration", lambda row: row[1]),
        color=value("series", lambda row: row[0]),
        group_domain=("A", "B"),
        position="grouped",
    )
    colors = OrdinalScaleSpec((RED, BLUE), domain=("A", "B"))
    before = of_type(draw(compiler, bars, color_scale=colors), DrawableRectangle)
    rows[0][0], rows[1][0] = "B", "A"
    after = of_type(draw(compiler, bars, color_scale=colors), DrawableRectangle)
    assert [(b.bounds.x, b.color) for b in before] == [
        (b.bounds.x, b.color) for b in reversed(after)
    ]


def test_mutable_series_use_current_categories_for_paths_and_labels(compiler):
    rows = [["A", 0], ["B", 0], ["A", 1], ["B", 1]]
    mark = LineMark(
        rows,
        x=value("x", lambda r: r[1]),
        y=value("y", lambda r: 1 if r[0] == "A" else 2),
        color=value("series", lambda r: r[0]),
        label=True,
        series="timings",
    )
    colors = OrdinalScaleSpec((RED, BLUE), domain=("A", "B"))
    for expected in [("A", "B"), ("B", "A")]:
        nodes = draw(compiler, mark, color_scale=colors)
        assert [(t.text, t.color) for t in of_type(nodes, DrawableText)] == [
            (k, {"A": "#DD0000", "B": "#0000DD"}[k]) for k in expected
        ]
        assert len(of_type(nodes, DrawablePath)) == 2
        for path, key in zip(of_type(nodes, DrawablePath), expected):
            assert f"group:{key!r}" in path.identity
        for row in rows:
            row[0] = "A" if row[0] == "B" else "B"


def test_interval_preparation_captures_bounds_and_visibility(compiler):
    row = ["cpu", 1, 2, 3, True]
    mark = IntervalMark(
        [row],
        category=value("resource", lambda r: r[0]),
        lower=value("lower", lambda r: r[1]),
        estimate=value("median", lambda r: r[2]),
        upper=value("upper", lambda r: r[3]),
        visible=lambda r: r[4],
    )
    snapshot = mark.prepare()
    row[:] = ["memory", 4, 5, 6, False]
    x, y = snapshot.domain_contributions()
    assert x.values == (2, 1, 3) and y.values == ("cpu",)
    assert of_type(draw(compiler, snapshot), DrawableEllipse)
    assert not of_type(draw(compiler, mark), DrawableEllipse)


def test_inline_annotation_samples_a_clipped_chart_path(compiler):
    from deckkit.annotations import Annotated, InlinePath, Label, PathAnchor
    from deckkit.views import Rectangle

    line = LineMark(
        [0, 2], x=value("x", float), y=value("y", lambda _: 0.5), series="Test"
    )
    plot = Chart(
        line,
        x_axis=None,
        y_axis=None,
        x_scale=LinearScaleSpec(domain=(0, 1)),
        y_scale=LinearScaleSpec(domain=(0, 1)),
    ).key("plot")
    view = Annotated(
        plot.frame(width=pt(380), height=pt(220)),
        Label(
            PathAnchor.descendant("plot", "series:Test/run:0"),
            Rectangle().frame(width=pt(10), height=pt(10)),
            placement=InlinePath(padding=pt(0)),
        ),
    )
    nodes = list(compiler.compile_view(view).drawable.walk())
    first, last = of_type(nodes, DrawablePath)
    assert [c.point.x for c in first.commands] == [pt(14), pt(185)]
    assert [c.point.x for c in last.commands] == [pt(195), pt(366)]


def test_annotation_targets_measured_edge_of_chart_label(compiler):
    from deckkit.annotations import Anchor, Annotated, Label
    from deckkit.geometry import RelativePoint
    from deckkit.views import Rectangle

    point = PointMark(
        [1],
        x=value("x", float),
        y=value("y", float),
        label=lambda _: "Locate me",
        key=str,
    )
    plot = Chart(
        point, x_axis=None, y_axis=None, x_scale=LinearScaleSpec(domain=(0, 1))
    ).key("plot")
    view = Annotated(
        plot.frame(width=pt(380), height=pt(220)),
        Label(
            Anchor.descendant("plot", "label:series:y/datum:1", RelativePoint.right),
            Rectangle().frame(width=pt(4), height=pt(4)),
        ),
    )
    nodes = list(compiler.compile_view(view).drawable.walk())
    (text,) = of_type(nodes, DrawableText)
    (marker,) = of_type(nodes, DrawableRectangle)
    assert marker.bounds.center.x == text.bounds.x + text.bounds.width


def test_automatic_labels_avoid_curved_custom_marks(compiler):
    from deckkit.canvas import MoveTo, Path, QuadraticTo

    class Curve(PreparedChartContent):
        def domain_contributions(self):
            return ()

        def plan(self, context):
            return MarkPlan(self.layout)

        def layout(self, context):
            start = Point(pt(15), pt(80))
            control = Point(pt(190), pt(140))
            end = Point(pt(365), pt(80))
            path = Path((MoveTo(start), QuadraticTo(control, end)))
            text = CanvasText(
                "On the curve", Point(pt(130), pt(110)), vertical_alignment="center"
            )
            return MarkLayout(
                [path], [LabelRequest(text, Bounds(pt(120), pt(110), pt(0), pt(0)))]
            )

    (label,) = of_type(draw(compiler, Curve()), DrawableText)
    assert not label.bounds.contains(Bounds(pt(190), pt(110), pt(0), pt(0)))


def test_each_tick_is_formatted_once_per_render(compiler):
    calls = []

    def format_tick(n):
        calls.append(n)
        return str(n)

    axis = Axis(ticks=(0, 1, 2), formatter=format_tick)
    mark = PointMark([0, 1, 2], x=value("x", float), y=value("y", float))
    for n in range(1, 3):
        draw(compiler, mark, x_axis=axis, y_axis=axis)
        assert calls == [0, 1, 2] * (2 * n)


@pytest.mark.parametrize("channel", ["x", "y"])
def test_automatic_numeric_ticks_respect_final_distances(compiler, channel):
    data = [1_000_000, 1_000_004]
    points = PointMark(data, x=value("x", int), y=value("y", int))
    nodes = draw(compiler, points, height=116, **{f"{channel}_axis": Axis()})
    ticks = of_type(nodes, DrawableText)
    assert 2 <= len(ticks) < 5
    assert all(Bounds(pt(0), pt(0), pt(380), pt(116)).contains(t.bounds) for t in ticks)
    assert (ticks[0].text, ticks[-1].text) == ("1000000", "1000004")
    assert all(
        a.bounds.intersection(b.bounds) is None for a, b in zip(ticks, ticks[1:])
    )


def test_chart_reports_exhausted_plot_area(compiler):
    mark = PointMark(
        [1, 2], x=value("x", int), y=value("y", int), color=value("series", str)
    )
    with pytest.raises(ValueError, match="no room for the plot"):
        draw(
            compiler,
            mark,
            x_axis=Axis(title="time"),
            legend=Legend(position="top"),
            width=400,
            height=120,
        )


def test_tick_overhangs_leave_room_for_a_right_legend(compiler):
    points = PointMark(
        [1_000_000, 1_000_004],
        x=value("x", int),
        y=value("y", int),
        color=value("group", lambda _: "A"),
    )
    nodes = draw(compiler, points, x_axis=Axis(), legend=Legend(title=""))
    ticks = [t for t in of_type(nodes, DrawableText) if "legend" not in t.identity]
    assert len(ticks) >= 2
    assert all(
        t.bounds.x + t.bounds.width
        <= min(n.bounds.x for n in nodes if "legend" in n.identity)
        for t in ticks
    )


def test_corner_ticks_do_not_collide_across_axes(compiler):
    from itertools import combinations

    points = PointMark(
        [(1_000_000, 0), (1_000_004, 5)],
        x=value("x", lambda r: r[0]),
        y=value("y", lambda r: r[1]),
    )
    nodes = draw(compiler, points, x_axis=Axis(), y_axis=Axis())
    labels = of_type(nodes, DrawableText)
    assert all(
        Bounds(pt(0), pt(0), pt(380), pt(220)).contains(t.bounds) for t in labels
    )
    for a, b in combinations(labels, 2):
        assert a.bounds.intersection(b.bounds) is None


@pytest.mark.parametrize("kind", [PointMark, LineMark])
def test_mark_plans_reuse_selected_label_and_radius(compiler, kind):
    radii = []
    labels = []

    def text(n):
        labels.append(n)
        return str(n)

    def radius(n):
        radii.append(n)
        return pt(3)

    mark = kind(
        [0, 1, 2],
        x=value("x", float),
        y=value("y", float),
        label=text,
        **({"radius": radius} if kind is PointMark else {}),
    )
    for n in range(1, 3):
        draw(compiler, mark, x_scale=LinearScaleSpec(domain=(0, 1)))
        assert labels == ([0, 1] if kind is PointMark else [1]) * n
        assert radii == ([0, 1] if kind is PointMark else []) * n


def test_bar_label_selection_runs_once_and_only_for_eligible_rows(compiler):
    normal = []
    clipped = []
    mark = BarMark(
        [None, -1, 1, 5, 10],
        x=value("x", str),
        y=value("y", lambda row: row),
        label=lambda row: normal.append(row) or str(row),
        clipped_label=lambda row: clipped.append(row) or str(row),
    )
    for n in range(1, 3):
        draw(
            compiler,
            mark,
            y_scale=LinearScaleSpec(domain=(0.5, 2)),
            x_scale=BandScaleSpec(domain=("None", "-1", "1", "5")),
        )
        assert normal == [1] * n and clipped == [5] * n


def test_legend_breaks_oversized_words_only_at_grapheme_boundaries():
    from deckkit.charts.legends import _wrap

    assert _wrap("a 40\u00a0MB b", lambda part: len(part) <= 3) == (
        "a",
        "40\u00a0MB",
        "b",
    )
    for limit in (0, 5):
        assert _wrap("  40\u00a0MB", lambda part, limit=limit: len(part) <= limit) == (
            "40\u00a0MB",
        )
    assert _wrap(" abc", lambda part: len(part) <= 3) == ("abc",)
    assert _wrap(" abc", lambda part: len(part) <= 4) == (" abc",)
    assert _wrap("\u00a0abc", lambda part: len(part) <= 3) == ("\u00a0abc",)
    label = "é✍️👩‍💻"
    assert _wrap(label, lambda part: len(part) <= 3) == ("é", "✍️", "👩‍💻")
    assert _wrap("foo bar  baz", lambda part: len(part) <= 6) == ("foo", "bar", "baz")
    assert _wrap("é", lambda part: len(part) == 1) == ("é",)


def test_ideal_probe_resolves_chart_anchors_before_final_layout(compiler):
    from deckkit.annotations import Annotated, Label, PathAnchor
    from deckkit.views import ViewThatFits

    mark = LineMark([1, 2], x=value("x", int), y=value("y", int), series="Test")
    annotated = Annotated(
        Chart(mark).key("plot").frame(height=pt(180)),
        Label(PathAnchor.descendant("plot", "series:Test/run:0"), "Label"),
    )
    view = ViewThatFits(annotated, "fallback", measurement="ideal").frame(
        width=pt(400), height=pt(180)
    )
    nodes = compiler.compile_view(view).drawable.walk()
    assert any(isinstance(n, DrawableText) and n.text == "Label" for n in nodes)


@pytest.mark.parametrize("trace", [False, True])
@pytest.mark.parametrize("height", [24, 25, 45, 90])
def test_fitting_rejects_blank_or_exhausted_charts(compiler, height, trace):
    from deckkit.views import ViewThatFits

    points = PointMark([1, 2], x=value("x", int), y=value("y", int))
    view = ViewThatFits(Chart(points), "fallback").frame(
        width=pt(400), height=pt(height)
    )
    nodes = list(compiler.compile_view(view, trace=trace).drawable.walk())
    assert bool(of_type(nodes, DrawableEllipse)) == (height == 90)
    assert any(n.text == "fallback" for n in of_type(nodes, DrawableText)) == (
        height != 90
    )


def test_grid_can_probe_an_annotated_chart_at_zero_width(compiler):
    from deckkit.annotations import Annotated, Label, PathAnchor
    from deckkit.views import Grid, GridRow, fr

    mark = LineMark([1, 2], x=value("x", int), y=value("y", int), series="Test")
    annotated = Annotated(
        Chart(mark).key("plot").frame(height=pt(180)),
        Label(PathAnchor.descendant("plot", "series:Test/run:0"), "Label"),
    )
    grid = Grid(GridRow(annotated), columns=(fr(1),)).frame(width=pt(400))
    nodes = compiler.compile_view(grid).drawable.walk()
    assert any(isinstance(n, DrawableText) and n.text == "Label" for n in nodes)


@pytest.mark.parametrize("width,height", [(40, 300), (210, 60)])
def test_legend_fit_failures_select_the_next_chart(compiler, width, height):
    from deckkit.views import ViewThatFits

    legend = Legend(
        position="top", entries=(LegendEntry("Long legend with a wrapped swatch", RED),)
    )
    view = ViewThatFits(Chart(RuleMark(x=1), legend=legend), "x").frame(
        width=pt(width), height=pt(height)
    )
    assert [
        n.text
        for n in compiler.compile_view(view).drawable.walk()
        if isinstance(n, DrawableText)
    ] == ["x"]


def test_grid_can_reflow_a_tall_legend_at_the_actual_column_width(compiler):
    from deckkit.views import Grid, GridRow, fr

    points = PointMark(
        range(10),
        x=value("x", int),
        y=value("y", int),
        color=value("series", lambda i: f"European country {i}"),
    )
    chart = Chart(points, legend=Legend(position="top")).frame(height=pt(280))
    grid = Grid(GridRow(chart), columns=(fr(1),)).frame(width=pt(900))
    nodes = compiler.compile_view(grid).drawable.walk()
    assert any(
        isinstance(n, DrawableText) and n.text == "European country 9" for n in nodes
    )


@pytest.mark.parametrize("channel", ["x", "y"])
def test_axis_titles_participate_in_fitting(compiler, channel):
    from deckkit.views import ViewThatFits

    axis = Axis(title="This mandatory axis label is too long to fit")
    chart = Chart(RuleMark(x=1), **{channel + "_axis": axis})
    view = ViewThatFits(chart, "fallback").frame(width=pt(180), height=pt(160))
    nodes = list(compiler.compile_view(view).drawable.walk())
    assert [t.text for t in of_type(nodes, DrawableText)] == ["fallback"]


@pytest.mark.parametrize("height", [182, 238, 300])
def test_long_vertical_title_and_rotated_x_ticks_share_a_corner(compiler, height):
    from itertools import combinations

    points = PointMark(range(8), x=value("x", lambda n: -30000 + n), y=value("y", int))
    nodes = draw(
        compiler,
        points,
        width=550,
        height=height,
        x_axis=Axis(title="Time", label_rotation=-45),
        y_axis=Axis(title="Compilation cost"),
    )
    labels = of_type(nodes, DrawableText)
    assert any(t.text == "Compilation cost" for t in labels)
    for a, b in combinations(labels, 2):
        assert a.bounds.intersection(b.bounds) is None


@pytest.mark.parametrize("count", [10, 11, 12])
def test_reserved_corner_cannot_be_reassigned_by_rounding(count):
    from deckkit import Compiler
    from deckkit.themes import ClarityTheme

    compiler = Compiler(ClarityTheme())
    mark = PointMark([0, 1], x=value("X", float), y=value("Y", float))
    nodes = draw(
        compiler,
        mark,
        x_axis=Axis(ticks=(0,), formatter=lambda x: "X" * count),
        y_axis=Axis(ticks=(1,), formatter=lambda y: "W" * 6, label_rotation=90),
        width=180,
        height=95,
    )
    assert all(t.bounds.y >= pt(-1e-6) for t in of_type(nodes, DrawableText))


def _custom_layout_nodes(compiler, layout, **options):
    class Custom(PreparedChartContent):
        def domain_contributions(self):
            return ()

        def plan(self, context):
            return MarkPlan(lambda final: layout)

    return draw(compiler, Custom(), **options)


@pytest.mark.parametrize("policy", ["all", "automatic"])
@pytest.mark.parametrize("state", ["visible", "hidden", "cropped", "absent"])
def test_custom_inside_label_follows_its_own_path(compiler, policy, state):
    from deckkit.canvas import CanvasItem, LineTo, MoveTo, Path

    box = Bounds(pt(40), pt(30), pt(160), pt(110))
    points = [
        Point(pt(x), pt(y)) for x, y in [(10, 10), (250, 10), (250, 170), (10, 170)]
    ]
    mark = Path(
        (MoveTo(points[0]), *(LineTo(p) for p in points[1:])), fill=RED, stroke=None
    )
    clip = {"cropped": box, "absent": Bounds(pt(300), pt(0), pt(50), pt(200))}.get(
        state
    )
    item = CanvasItem(mark, clip=clip, visible=state != "hidden")
    text = CanvasText(
        "In", box.center, horizontal_alignment="center", vertical_alignment="center"
    )
    layout = MarkLayout([item], [LabelRequest(text, mark, "inside")])
    nodes = _custom_layout_nodes(compiler, layout, label_policy=policy)
    assert bool(of_type(nodes, DrawableText)) == (state in ("visible", "cropped"))


@pytest.mark.parametrize("extra", ["none", "coincident", "missing", "ambiguous"])
def test_inside_label_only_ignores_the_selected_mark_instance(compiler, extra):
    from deckkit.canvas import Rect

    box = Bounds(pt(40), pt(30), pt(160), pt(110))
    mark = Rect(box)
    text = CanvasText("A", box.center)
    marks = {
        "none": [mark],
        "coincident": [mark, Rect(box)],
        "missing": [Rect(box)],
        "ambiguous": [mark, mark],
    }
    layout = MarkLayout(marks[extra], [LabelRequest(text, mark, "inside")])
    if extra in ("missing", "ambiguous"):
        with pytest.raises(ValueError, match="LabelRequest"):
            _custom_layout_nodes(compiler, layout)
    else:
        assert bool(of_type(_custom_layout_nodes(compiler, layout), DrawableText)) == (
            extra == "none"
        )


@pytest.mark.parametrize("kind", ["path", "ellipse", "rect"])
def test_filled_shape_obstacle_includes_its_border(compiler, kind):
    from deckkit.canvas import Ellipse, LineTo, MoveTo, Path, Rect, Stroke

    points = [Point(pt(x), pt(y)) for x, y in [(0, 0), (100, 0), (100, 100), (0, 100)]]
    text = CanvasText("X", Point(pt(106), pt(50)))

    def place(width):
        mark = Path(
            (MoveTo(points[0]), *(LineTo(p) for p in points[1:])),
            fill=BLUE,
            stroke=Stroke(width=pt(width)),
        )
        if kind != "path":
            mark = (Rect if kind == "rect" else Ellipse)(
                mark.anchor_bounds, fill=BLUE, stroke=mark.stroke
            )
        layout = MarkLayout(
            [mark], [LabelRequest(text, Bounds(pt(90), pt(50), pt(10), pt(10)))]
        )
        return of_type(_custom_layout_nodes(compiler, layout), DrawableText)

    assert place(1)
    assert not place(40)


@pytest.mark.parametrize("policy", ["all", "automatic"])
def test_collision_only_obstacles_cannot_own_labels(compiler, policy):
    from deckkit.canvas import Rect

    symbol = Rect(Bounds(pt(20), pt(20), pt(100), pt(100)))
    request = LabelRequest(CanvasText("A", Point(pt(130), pt(70))), symbol)
    with pytest.raises(ValueError, match="missing from the mark layout"):
        _custom_layout_nodes(
            compiler, MarkLayout([], [request], [symbol]), label_policy=policy
        )
    nodes = _custom_layout_nodes(
        compiler, MarkLayout([symbol], [request], [symbol]), label_policy=policy
    )
    assert of_type(nodes, DrawableText)


@pytest.mark.parametrize("kind", ["box", "line", "triangle"])
@pytest.mark.parametrize("lower", [80, 90])
def test_stacked_leader_starts_on_the_clipped_owner(compiler, kind, lower):
    from deckkit.canvas import CanvasItem, Line, LineTo, MoveTo, Path, Rect

    a = Rect(Bounds(pt(30), pt(30), pt(80), pt(120)))
    start = Point(pt(110), pt(30))
    end = Point(pt(30), pt(150))
    if kind == "line":
        a = Line(start, end)
    if kind == "triangle":
        a = Path(
            (MoveTo(Point(pt(30), pt(30))), LineTo(start), LineTo(end)),
            fill=BLUE,
            stroke=None,
        )
    b = Rect(Bounds(pt(30), pt(lower), pt(80), pt(10)))
    clip = Bounds(pt(30), pt(30), pt(80), pt(25))
    layout = MarkLayout(
        [CanvasItem(a, clip=clip), b],
        [
            LabelRequest(
                CanvasText(
                    text,
                    Point(pt(120), obj.anchor_bounds.center.y),
                    vertical_alignment="center",
                ),
                obj,
            )
            for obj, text in [(a, "First"), (b, "Second")]
        ],
    )
    nodes = _custom_layout_nodes(compiler, layout)
    leaders = [n for n in of_type(nodes, DrawableLine) if n.end.x == pt(118)]
    first, second = sorted(leaders, key=lambda n: n.start.y)
    assert first.start.x.points == pytest.approx(
        110 if kind == "box" else 110 - 80 * 25 / 120
    )
    assert first.start.y == pt(55)
    assert first.end.y < second.end.y


@pytest.mark.parametrize("delta", [0, 1e-7])
def test_stroke_coincident_with_the_clip_edge_still_protects_labels(compiler, delta):
    from deckkit.canvas import CanvasItem, Line, Stroke

    x = pt(100 + delta)
    rule = Line(Point(x, pt(20)), Point(x, pt(110)), Stroke(width=pt(40)))
    mark = CanvasItem(rule, clip=Bounds(pt(20), pt(15), pt(80), pt(100)))
    text = CanvasText("X", Point(pt(106), pt(50)))
    request = LabelRequest(text, Bounds(pt(90), pt(50), pt(10), pt(10)))
    nodes = _custom_layout_nodes(compiler, MarkLayout([mark], [request]))
    assert of_type(nodes, DrawableLine)
    assert not of_type(nodes, DrawableText)


def test_extra_obstacles_can_protect_the_label_margin(compiler):
    from deckkit.canvas import Rect, Stroke

    class Custom(PreparedChartContent):
        def domain_contributions(self):
            return ()

        def plan(self, context):
            mark = Rect(
                Bounds(pt(250), pt(30), pt(60), pt(130)), stroke=Stroke(width=pt(40))
            )
            text = CanvasText("X", Point(pt(316), pt(60)))
            request = LabelRequest(text, Bounds(pt(300), pt(60), pt(10), pt(10)))
            return MarkPlan(
                lambda final: MarkLayout([], [request], [mark]),
                labels=ChartOverflow(right=pt(120)),
            )

    assert not of_type(draw(compiler, Custom()), DrawableText)


@pytest.mark.parametrize("count", [1, 2])
def test_legend_fits_whole_entries_within_point_tolerance(compiler, count):
    label = "Start 40\u00a0MB"

    def legend(n):
        return Legend(
            position="bottom",
            entries=tuple(LegendEntry(label, color) for color in (RED, BLUE)[:n]),
        )

    wide = draw(compiler, RuleMark(y=1), legend=legend(1), width=800)
    (word,) = of_type(wide, DrawableText)
    # Two chart insets, one swatch and gap per entry, and inter-entry gaps.
    available = 24 + count * (word.content_bounds.width.points + 18) + (count - 1) * 20
    tight = draw(
        compiler, RuleMark(y=1), legend=legend(count), width=available - 1e-8, height=90
    )
    labels = of_type(tight, DrawableText)
    assert len(labels) == count
    assert len({text.bounds.y for text in labels}) == 1


def test_right_legend_wraps_at_the_same_threshold_as_its_fit_check(compiler):
    legend = Legend(entries=(LegendEntry("Start 40\u00a0MB", RED),))

    def labels(width):
        return of_type(
            draw(compiler, RuleMark(y=1), legend=legend, width=width), DrawableText
        )

    (label,) = labels(800)
    threshold = 24 + (label.content_bounds.width.points + 18) / 0.75
    assert len(labels(threshold - 0.8e-6)) == 1
    assert len(labels(threshold - 1.2e-6)) == 2


def test_legend_does_not_reject_a_ligature_that_fits_when_its_prefix_does_not():
    from deckkit.charts.legends import _wrap

    # A standalone lam can be wider than a joined lam-alef.
    assert _wrap("بلام", lambda text: text in {"ب", "بلا", "لا", "م"}) == ("بلا", "م")
    assert _wrap("لام", lambda text: text in {"لا", "م"}) == ("لا", "م")

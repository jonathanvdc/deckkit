import pytest

from deckkit.backends import svg
from deckkit.canvas import Rect, Stroke
from deckkit.charts import (
    Axis,
    BandScaleSpec,
    BarMark,
    Chart,
    ChartInsets,
    CompositeChartContent,
    DataLabel,
    DomainContribution,
    IntervalMark,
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
    nice_ticks,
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
from deckkit.theme import (
    AccentColor,
    ChartDataLabelTextStyle,
    ChartLegendTextStyle,
    ChartSecondaryColor,
    ChartTickTextStyle,
    Color,
    Typography,
)
from deckkit.units import pt


class SampleContent(PreparedChartContent):
    def __init__(self, key: str):
        self.key = key

    def domain_contributions(self):
        return (DomainContribution.quantitative("x", (1, 2)),)

    def plan(self, context):
        return MarkPlan(self.layout)

    def layout(self, context):
        return MarkLayout([Rect(Bounds(pt(0), pt(0), pt(1), pt(1)), key=self.key)])


def test_linear_scale_infers_expands_and_reverses_domains():
    scale = LinearScaleSpec(include_zero=True).resolve((2, 6), (pt(100), pt(0)))

    assert scale.domain == (0, 6)
    assert scale(0) == pt(100)
    assert scale(3) == pt(50)
    assert scale(6) == pt(0)
    assert LinearScaleSpec().infer_domain((4, 4)) == (3.8, 4.2)


def test_linear_scale_expands_to_nice_domain_and_plans_round_ticks():
    scale = LinearScaleSpec().resolve((18, 54), (pt(0), pt(100)))

    assert scale.domain == (10, 60)
    assert nice_ticks(scale.domain) == (10, 20, 30, 40, 50, 60)
    assert nice_ticks((6.2, 16.8)) == (8, 10, 12, 14, 16)


def test_linear_scale_rejects_invalid_values_and_domains():
    with pytest.raises(ValueError, match="ordered"):
        LinearScaleSpec(domain=(2, 1)).infer_domain(())
    with pytest.raises(ValueError, match="finite"):
        LinearScaleSpec().infer_domain((float("nan"),))


def test_band_scale_preserves_order_and_applies_padding():
    scale = BandScaleSpec[str](padding_inner=0.2, padding_outer=0.1).resolve(
        ("b", "a", "b", "c"), (pt(0), pt(300))
    )

    assert scale.domain == ("b", "a", "c")
    assert scale.step == pt(100)
    assert scale.bandwidth == pt(80)
    assert scale("b") == pt(10)
    assert scale.center("a") == pt(150)
    with pytest.raises(KeyError):
        scale("missing")


def test_ordinal_scale_cycles_outputs_over_inferred_domain():
    scale = OrdinalScaleSpec[str, str](("red", "blue")).resolve(("a", "b", "c"))

    assert scale("a") == "red"
    assert scale("b") == "blue"
    assert scale("c") == "red"


def test_chart_content_composes_domains_and_canvas_elements():
    content = CompositeChartContent(SampleContent("a"), SampleContent("b"))

    assert [item.values for item in content.prepare().domain_contributions()] == [
        (1, 2),
        (1, 2),
    ]


def test_value_encoding_extracts_typed_values():
    encoding = value("Amount", lambda row: row["amount"])

    assert encoding({"amount": 42}) == 42
    assert encoding.label == "Amount"


def test_chart_resolves_scales_in_final_frame_and_clips_content(compiler):
    observed = []

    class RecordingContent(PreparedChartContent):
        def domain_contributions(self):
            return (
                DomainContribution.categorical("x", ("a", "b")),
                DomainContribution.quantitative("y", (10, 20)),
            )

        def plan(self, context):
            return MarkPlan(self.layout)

        def layout(self, context):
            observed.append(context)
            return MarkLayout([Rect(context.plot_bounds, key="plot")])

    compiled = compiler.compile_view(
        Chart(RecordingContent(), x_axis=None, y_axis=None).frame(
            width=pt(200), height=pt(100)
        )
    )

    context = observed[-1]
    assert context.plot_bounds == Bounds(pt(12), pt(12), pt(176), pt(76))
    assert context.x_scale.domain == ("a", "b")
    assert context.y_scale.domain == (10, 20)
    assert any(node.identity.endswith("key:plot") for node in compiled.drawable.walk())


def test_chart_rejects_mixed_domain_kinds(compiler):
    class MixedContent(PreparedChartContent):
        def domain_contributions(self):
            return (
                DomainContribution.categorical("x", ("a",)),
                DomainContribution.quantitative("x", (1,)),
            )

        def plan(self, context):
            return MarkPlan(self.layout)

        def layout(self, context):
            return MarkLayout()

    with pytest.raises(ValueError, match="mixes"):
        compiler.compile_view(
            Chart(MixedContent()).frame(width=pt(100), height=pt(100))
        )


def test_chart_axes_measure_labels_and_lower_outside_plot_clip(compiler):
    observed = []

    class AxisContent(PreparedChartContent):
        def domain_contributions(self):
            return (
                DomainContribution.categorical("x", ("First", "Second")),
                DomainContribution.quantitative("y", (0, 100)),
            )

        def plan(self, context):
            return MarkPlan(self.layout)

        def layout(self, context):
            observed.append(context)
            return MarkLayout()

    compiled = compiler.compile_view(
        Chart(AxisContent(), x_axis=Axis(title="Category"), y_axis=Axis()).frame(
            width=pt(240), height=pt(140)
        )
    )
    markup = svg.render(compiled.drawable)

    assert observed[-1].plot_bounds.x > pt(12)
    assert observed[-1].plot_bounds.height < pt(116)
    assert "First" in markup
    assert "Category" in markup
    assert (
        f'font-size="{compiler.environment[ChartTickTextStyle].size.points}"' in markup
    )


@pytest.mark.parametrize("angle", [-45, 45, 90])
def test_rotated_ticks_fit_between_plot_and_axis_titles(compiler, angle):
    labels = ("Parse sources", "Emit")
    chart = Chart(
        PointMark(labels, x=value("X", str), y=value("Y", str)),
        x_axis=Axis(
            title="Horizontal", label_rotation=angle, label_policy="all", grid=False
        ),
        y_axis=Axis(
            title="Vertical", label_rotation=angle, label_policy="all", grid=False
        ),
    ).frame(width=pt(640), height=pt(520))
    nodes = list(compiler.compile_view(chart).drawable.walk())
    lines = [n.bounds for n in nodes if isinstance(n, DrawableLine)]
    bottom = max(lines, key=lambda b: b.width).y
    left = max(lines, key=lambda b: b.height).x
    text = [n for n in nodes if isinstance(n, DrawableText)]
    x_title = next(n.bounds for n in text if n.text == "Horizontal")
    y_title = next(n.bounds for n in text if n.text == "Vertical")
    for label in labels:
        y_tick, x_tick = sorted(
            (n.bounds for n in text if n.text == label), key=lambda b: b.x
        )
        assert x_tick.y.points == pytest.approx(bottom.points + 6)
        assert x_tick.y + x_tick.height < x_title.y
        assert (y_tick.x + y_tick.width).points == pytest.approx(left.points - 6)
        assert y_title.x + y_title.width < y_tick.x
    assert (x_title.y + x_title.height).points == pytest.approx(520 - 12)
    assert y_title.x.points == pytest.approx(12)


def test_point_mark_lowers_styled_points_with_stable_keys(compiler):
    data = (
        {"id": "a", "x": 1, "y": 4},
        {"id": "b", "x": 2, "y": 7},
    )
    mark = PointMark(
        data,
        x=value("X", lambda row: row["x"]),
        y=value("Revenue", lambda row: row["y"]),
        fill=lambda row: Color("#ff0000") if row["id"] == "a" else Color("#0000ff"),
        radius=lambda row: pt(4 if row["id"] == "a" else 3),
        key=lambda row: row["id"],
    )
    compiled = compiler.compile_view(
        Chart(mark, x_axis=None, y_axis=None).frame(width=pt(200), height=pt(100))
    )
    points = [
        node for node in compiled.drawable.walk() if isinstance(node, DrawableEllipse)
    ]

    assert [point.fill for point in points] == ["#FF0000", "#0000FF"]
    assert points[0].bounds.width == pt(8)
    assert points[0].identity.endswith("key:series:Revenue/datum:a")
    assert points[1].identity.endswith("key:series:Revenue/datum:b")


def test_point_mark_insets_scale_range_for_rendered_radius(compiler):
    mark = PointMark(
        ({"x": 0, "y": 0}, {"x": 10, "y": 10}),
        x=value("X", lambda row: row["x"]),
        y=value("Y", lambda row: row["y"]),
        radius=pt(6),
    )
    compiled = compiler.compile_view(
        Chart(
            mark,
            x_scale=LinearScaleSpec(domain=(0, 10)),
            y_scale=LinearScaleSpec(domain=(0, 10)),
            x_axis=None,
            y_axis=None,
        ).frame(width=pt(100), height=pt(100))
    )

    points = [
        node for node in compiled.drawable.walk() if isinstance(node, DrawableEllipse)
    ]
    assert len(points) == 2
    assert points[0].bounds.x == pt(12)
    assert points[1].bounds.x + points[1].bounds.width == pt(88)


def test_point_labels_fit_at_the_plot_edges_and_follow_their_points(compiler):
    mark = PointMark(
        (0, 5, 10),
        x=value("X", float),
        y=value("Y", float),
        radius=lambda n: pt(4 + n),
        fill=lambda n: Color("#52647C") if n == 0 else AccentColor,
        key=str,
        label=lambda n: {0: "Start", 10: "Final measurement"}.get(n),
    )
    style = Typography(compiler.environment[ChartDataLabelTextStyle].font, pt(26))
    chart = (
        Chart(CompositeChartContent(mark), x_axis=None, y_axis=None)
        .with_token(ChartDataLabelTextStyle, ChartDataLabelTextStyle.set(style))
        .frame(width=pt(600), height=pt(220))
    )
    nodes = list(compiler.compile_view(chart).drawable.walk())
    first, _, last = [n for n in nodes if isinstance(n, DrawableEllipse)]
    start, end = [n for n in nodes if isinstance(n, DrawableText)]
    assert (start.text, end.text) == ("Start", "Final measurement")
    for label, point in ((start, first), (end, last)):
        assert label.font_size == pt(26)
        assert label.color == point.fill
        assert label.bounds.x > point.bounds.x + point.bounds.width
        assert (label.bounds.y + label.bounds.height / 2).points == pytest.approx(
            (point.bounds.y + point.bounds.height / 2).points
        )
    assert end.identity.endswith("key:label:series:Y/datum:10")
    assert (end.bounds.x + end.bounds.width).points == pytest.approx(600 - 12)
    assert end.bounds.y.points == pytest.approx(12)
    assert (start.bounds.y + start.bounds.height).points == pytest.approx(220 - 12)


def test_point_mark_rejects_non_callable_label():
    with pytest.raises(TypeError, match="callable"):
        PointMark([1], x=value("X", float), y=value("Y", float), label="name")


def test_color_encoding_resolves_series_colors_and_measured_legend(compiler):
    data = (
        {"series": "Debug", "x": 1, "y": 2},
        {"series": "Release", "x": 2, "y": 3},
    )
    mark = PointMark(
        data,
        x=value("X", lambda row: row["x"]),
        y=value("Y", lambda row: row["y"]),
        color=value("Configuration", lambda row: row["series"]),
    )
    compiled = compiler.compile_view(
        Chart(mark, x_axis=None, y_axis=None).frame(width=pt(240), height=pt(100))
    )
    points = [
        node for node in compiled.drawable.walk() if isinstance(node, DrawableEllipse)
    ]
    markup = svg.render(compiled.drawable)

    assert points[0].fill != points[1].fill
    assert "Configuration" in markup
    assert "Debug" in markup
    assert "Release" in markup


@pytest.mark.parametrize(
    ("orientation", "expected_count"),
    (("vertical", 2), ("horizontal", 2)),
)
def test_bar_mark_lowers_vertical_and_horizontal_bars(
    compiler, orientation, expected_count
):
    data = (
        {"name": "A", "amount": 4},
        {"name": "B", "amount": 7},
    )
    if orientation == "vertical":
        mark = BarMark(
            data,
            x=value("Name", lambda row: row["name"]),
            y=value("Amount", lambda row: row["amount"]),
            key=lambda row: row["name"],
        )
    else:
        mark = BarMark(
            data,
            x=value("Amount", lambda row: row["amount"]),
            y=value("Name", lambda row: row["name"]),
            orientation="horizontal",
            key=lambda row: row["name"],
        )
    compiled = compiler.compile_view(
        Chart(mark, x_axis=None, y_axis=None).frame(width=pt(200), height=pt(100))
    )
    bars = [
        node for node in compiled.drawable.walk() if isinstance(node, DrawableRectangle)
    ]

    assert len(bars) == expected_count
    assert all(bar.bounds.width > pt(0) and bar.bounds.height > pt(0) for bar in bars)
    assert bars[0].identity.endswith("key:series:Amount/datum:A")


@pytest.mark.parametrize("horizontal", [False, True])
def test_direct_bar_labels_respect_explicit_axis_omission(compiler, horizontal):
    amount = value("Time", lambda row: row[1])
    category = value("Pass", lambda row: row[0])
    mark = BarMark(
        [("Parse", 10), ("Emit", 20)],
        x=amount if horizontal else category,
        y=category if horizontal else amount,
        orientation="horizontal" if horizontal else "vertical",
        label=lambda row: f"{row[1]} ms",
        fill=lambda row: AccentColor if row[0] == "Emit" else ChartSecondaryColor,
    )
    assert Chart(mark).x_axis == Chart(mark).y_axis == Axis()
    chart = Chart(
        mark,
        x_axis=None if horizontal else Axis(grid=False),
        y_axis=Axis(grid=False) if horizontal else None,
    )
    compiled = compiler.compile_view(chart.frame(width=pt(480), height=pt(240)))
    nodes = list(compiled.drawable.walk())
    assert {n.text for n in nodes if isinstance(n, DrawableText)} == {
        "Parse",
        "Emit",
        "10 ms",
        "20 ms",
    }
    assert [n.color for n in nodes if isinstance(n, DrawableRectangle)] == [
        compiler.environment[ChartSecondaryColor].hex,
        compiler.environment[AccentColor].hex,
    ]

    scale = BandScaleSpec(padding_inner=0.05)
    options = {"y_scale": scale} if horizontal else {"x_scale": scale}
    explicit = Chart(mark, x_axis=Axis(), y_axis=Axis(), **options)
    assert explicit.x_axis == explicit.y_axis == Axis()
    assert (explicit.y_scale if horizontal else explicit.x_scale) is scale


def test_unlabeled_and_multi_mark_charts_keep_both_axes():
    x, y = value("Category", str), value("Value", float)
    plain = BarMark([1, 2], x=x, y=y)
    labeled = BarMark([1, 2], x=x, y=y, label=str)
    for chart in (Chart(plain), Chart(labeled, plain)):
        assert chart.x_axis == chart.y_axis == Axis()


def test_bar_mark_lowers_optional_data_labels(compiler):
    mark = BarMark(
        ({"name": "A", "amount": 40},),
        x=value("Name", lambda row: row["name"]),
        y=value("Amount", lambda row: row["amount"]),
        label=lambda row: f"{row['amount']} ms",
    )
    compiled = compiler.compile_view(
        Chart(mark, x_axis=None, y_axis=None).frame(width=pt(160), height=pt(100))
    )

    assert any(
        isinstance(node, DrawableText) and node.text == "40 ms"
        for node in compiled.drawable.walk()
    )


@pytest.mark.parametrize("orientation", ["horizontal", "vertical"])
def test_bar_labels_reserve_measured_space_in_composite_chart(compiler, orientation):
    amount = value("Time", lambda row: row)
    category = value("Pass", lambda row: str(row))
    horizontal = orientation == "horizontal"
    mark = BarMark(
        [38, 120000, 54],
        x=amount if horizontal else category,
        y=category if horizontal else amount,
        orientation=orientation,
        label=lambda row: f"{row:,} ms",
    )
    style = Typography(compiler.environment[ChartDataLabelTextStyle].font, pt(26))
    chart = (
        Chart(CompositeChartContent(mark), x_axis=None, y_axis=None)
        .with_token(ChartDataLabelTextStyle, ChartDataLabelTextStyle.set(style))
        .frame(width=pt(480), height=pt(200))
    )
    nodes = list(compiler.compile_view(chart).drawable.walk())
    label = next(
        n.bounds
        for n in nodes
        if isinstance(n, DrawableText) and n.text == "120,000 ms"
    )
    bars = [n.bounds for n in nodes if isinstance(n, DrawableRectangle)]
    if horizontal:
        bar = max(bars, key=lambda b: b.width)
        assert label.x.points == pytest.approx((bar.x + bar.width + pt(4)).points)
        assert (label.x + label.width).points == pytest.approx(480 - 12)
    else:
        bar = max(bars, key=lambda b: b.height)
        assert (label.y + label.height + pt(4)).points == pytest.approx(bar.y.points)
        assert label.y.points == pytest.approx(12)


def test_band_axis_automatically_skips_overlapping_labels(compiler):
    categories = tuple(
        {"name": f"Long category {index}", "amount": index + 1} for index in range(8)
    )
    mark = BarMark(
        categories,
        x=value("Name", lambda row: row["name"]),
        y=value("Amount", lambda row: row["amount"]),
    )
    compiled = compiler.compile_view(
        Chart(mark, y_axis=None).frame(width=pt(180), height=pt(100))
    )
    labels = [
        node
        for node in compiled.drawable.walk()
        if isinstance(node, DrawableText) and node.text.startswith("Long category")
    ]

    assert 0 < len(labels) < len(categories)


def test_log_scale_infers_powers_and_spaces_ratios_evenly():
    scale = LogScaleSpec().resolve((0.2, 54), (pt(300), pt(0)))
    assert scale.domain == (0.1, 100)
    assert scale.ticks() == (0.1, 1, 10, 100)
    assert [scale(v).points for v in scale.ticks()] == pytest.approx([300, 200, 100, 0])
    assert LogScaleSpec(nice=False).infer_domain((2, 7)) == (2, 7)
    assert LogScaleSpec().infer_domain(()) == (1, 10)
    assert LogScaleSpec(base=2).infer_domain((8,)) == (4, 16)
    assert LogScaleSpec().infer_domain((1e-15, 1e5)) == (1e-15, 1e5)


def test_log_ticks_respect_base_tick_count_and_explicit_domains():
    wide = LogScaleSpec(domain=(1e-15, 1e5)).resolve((), (pt(0), pt(400)))
    assert wide.ticks(6) == (1e-15, 1e-10, 1e-5, 1, 1e5)
    narrow = LogScaleSpec(domain=(3, 4)).resolve((), (pt(0), pt(200)))
    assert narrow.ticks() == (3, 4)
    binary = LogScaleSpec(base=2).resolve([1, 31], (pt(0), pt(50)))
    assert binary.ticks(6) == (1, 2, 4, 8, 16, 32)
    assert binary(4).points == pytest.approx(20)


@pytest.mark.parametrize("base", [-2, 0, 1, float("inf"), float("nan")])
def test_invalid_log_base(base):
    with pytest.raises(ValueError, match="base"):
        LogScaleSpec(base=base)


@pytest.mark.parametrize("invalid", [0, -1, float("inf"), float("nan")])
def test_log_scales_validate_domains_and_data_even_with_explicit_limits(invalid):
    with pytest.raises(ValueError, match="finite|positive"):
        LogScaleSpec(domain=(invalid, 10)).infer_domain(())
    spec = LogScaleSpec(domain=(1, 10))
    with pytest.raises(ValueError, match="finite|positive"):
        spec.infer_domain([invalid])
    with pytest.raises(ValueError, match="finite|positive"):
        spec.resolve((), (pt(0), pt(10)))(invalid)


@pytest.mark.parametrize("domain", [(10, 1), (2, 2)])
def test_log_domains_must_increase(domain):
    with pytest.raises(ValueError, match="increasing"):
        LogScaleSpec(domain=domain).infer_domain(())


def test_log_axis_formatter_receives_untransformed_values(compiler):
    chart = Chart(
        PointMark([1, 10, 100], x=value("X", float), y=value("Y", float)),
        x_scale=LogScaleSpec(),
        y_scale=LogScaleSpec(),
        x_axis=Axis(formatter=lambda v: f"{v:g}×"),
        y_axis=None,
    )
    nodes = list(
        compiler.compile_view(
            chart.frame(width=pt(400), height=pt(300))
        ).drawable.walk()
    )
    assert [n.text for n in nodes if isinstance(n, DrawableText)] == [
        "1×",
        "10×",
        "100×",
    ]
    a, b, c = [n.bounds for n in nodes if isinstance(n, DrawableEllipse)]
    assert (b.x - a.x).points == pytest.approx((c.x - b.x).points)
    assert (a.y - b.y).points == pytest.approx((b.y - c.y).points)


def test_log_chart_rejects_a_zero_baseline_or_a_categorical_axis(compiler):
    bar = BarMark([1, 2], x=value("Group", str), y=value("Value", float))
    with pytest.raises(ValueError, match="baseline"):
        compiler.compile_view(
            Chart(bar, y_scale=LogScaleSpec()).frame(width=pt(240), height=pt(200))
        )
    with pytest.raises(TypeError, match="does not match"):
        compiler.compile_view(
            Chart(bar, x_scale=LogScaleSpec()).frame(width=pt(240), height=pt(200))
        )


@pytest.mark.parametrize("horizontal", [False, True])
def test_grouped_bars_share_slots_across_categories_and_builds(compiler, horizontal):
    rows = [("A", "new", 3), ("A", "old", 20), ("B", "new", 4)]
    categories = value("Category", lambda r: r[0])
    amounts = value("Amount", lambda r: r[2])
    colors = OrdinalScaleSpec(
        (Color("#aaaaaa"), Color("#aa0000")), domain=("old", "new")
    )

    def render(show_old):
        mark = BarMark(
            rows,
            x=amounts if horizontal else categories,
            y=categories if horizontal else amounts,
            orientation="horizontal" if horizontal else "vertical",
            color=value("Version", lambda r: r[1]),
            position="grouped",
            visible=lambda r: show_old or r[1] == "new",
            label=lambda r: str(r[2]),
            group_domain=("old", "new"),
            key=lambda r: r[0],
        )
        bands = {"y_scale" if horizontal else "x_scale": BandScaleSpec()}
        chart = Chart(
            mark, x_axis=None, y_axis=None, legend=None, color_scale=colors, **bands
        )
        return list(
            compiler.compile_view(
                chart.frame(width=pt(424), height=pt(424))
            ).drawable.walk()
        )

    first = render(False)
    last = render(True)
    assert {
        n.identity: n.bounds
        for n in first
        if isinstance(n, (DrawableRectangle, DrawableText))
    } == {
        n.identity: n.bounds
        for n in last
        if isinstance(n, (DrawableRectangle, DrawableText)) and "old" not in n.identity
    }
    a_new, a_old, b_new = [n for n in last if isinstance(n, DrawableRectangle)]
    assert [a_new.color, a_old.color, b_new.color] == ["#AA0000", "#AAAAAA", "#AA0000"]

    def band(b):
        return (b.y, b.height) if horizontal else (b.x, b.width)

    start, width = band(a_new.bounds)
    old_start, old_width = band(a_old.bounds)
    other_start, other_width = band(b_new.bounds)
    assert [old_width.points, other_width.points] == pytest.approx([width.points] * 2)
    assert old_start + width < start
    assert abs((start - other_start).points) == pytest.approx(200)
    for bar, label in zip(
        (a_new, a_old, b_new), [n for n in last if isinstance(n, DrawableText)]
    ):
        x, w = band(bar.bounds)
        u, v = band(label.bounds)
        assert (u + v / 2).points == pytest.approx((x + w / 2).points)


@pytest.mark.parametrize("horizontal", [False, True])
def test_rule_and_diverging_log_bars_share_a_baseline(compiler, horizontal):
    amount, category = value("Speedup", float), value("Kernel", str)
    mark = BarMark(
        [0.1, 10],
        x=amount if horizontal else category,
        y=category if horizontal else amount,
        orientation="horizontal" if horizontal else "vertical",
        baseline=1,
        label=DataLabel(
            text=str, color=lambda v: Color("#aa0000") if v < 1 else AccentColor
        ),
    )
    scale = LogScaleSpec(domain=(0.1, 10))
    options = {"x_scale": scale} if horizontal else {"y_scale": scale}
    rule = RuleMark(
        x=1 if horizontal else None,
        y=None if horizontal else 1,
        stroke=Stroke(AccentColor, pt(2), dash=(pt(3), pt(2))),
        key="parity",
    )
    chart = Chart(mark, rule, x_axis=None, y_axis=None, **options)
    nodes = list(
        compiler.compile_view(
            chart.frame(width=pt(480), height=pt(320))
        ).drawable.walk()
    )
    (line,) = [n for n in nodes if isinstance(n, DrawableLine)]
    assert line.identity.endswith("key:parity")
    assert line.width == pt(2) and line.dash == (pt(3), pt(2))
    below, above = [n.bounds for n in nodes if isinstance(n, DrawableRectangle)]
    low, high = [n for n in nodes if isinstance(n, DrawableText)]
    assert low.color == "#AA0000"
    if horizontal:
        assert line.bounds.height == pt(296)
        assert line.start.x == above.x == below.x + below.width
        assert low.bounds.x + low.bounds.width < below.x
        assert high.bounds.x > above.x + above.width
    else:
        assert line.bounds.width == pt(456)
        assert line.start.y == below.y == above.y + above.height
        assert low.bounds.y > below.y + below.height
        assert high.bounds.y + high.bounds.height < above.y


def test_rule_can_align_to_a_band_and_extend_a_numeric_domain(compiler):
    chart = Chart(
        BarMark([2], x=value("Category", str), y=value("Value", float)),
        RuleMark(x="2"),
        RuleMark(y=4),
        x_axis=None,
        y_axis=None,
    )
    nodes = list(
        compiler.compile_view(
            chart.frame(width=pt(224), height=pt(124))
        ).drawable.walk()
    )
    vertical, horizontal = [n for n in nodes if isinstance(n, DrawableLine)]
    (bar,) = [n.bounds for n in nodes if isinstance(n, DrawableRectangle)]
    assert vertical.start.x == bar.x + bar.width / 2
    assert horizontal.start.y == pt(12)
    assert bar.height == pt(50)


def test_rule_requires_one_position_and_grouped_bars_require_color():
    with pytest.raises(ValueError, match="exactly one"):
        RuleMark()
    with pytest.raises(ValueError, match="exactly one"):
        RuleMark(x=1, y=1)
    with pytest.raises(ValueError, match="color"):
        BarMark([1], x=value("X", str), y=value("Y", float), position="grouped")


@pytest.mark.parametrize("values", [(1e308,), (1e-322,), (1.0, 1.0000000000002)])
def test_log_domain_rounding_preserves_extreme_and_close_values(values):
    scale = LogScaleSpec().resolve(values, (pt(0), pt(100)))
    lo, hi = scale.domain
    assert 0 < lo <= min(values) <= max(values) <= hi
    assert (scale(lo), scale(hi)) == (pt(0), pt(100))
    assert all(lo <= tick <= hi for tick in scale.ticks())


def test_inside_labels_use_the_value_end_of_each_bar(compiler):
    bars = BarMark(
        [-1, 1],
        x=value("Name", str),
        y=value("Amount", float),
        label=DataLabel(text=str, position="inside"),
    )
    chart = Chart(bars, x_axis=None, y_axis=None)
    nodes = list(
        compiler.compile_view(
            chart.frame(width=pt(224), height=pt(224))
        ).drawable.walk()
    )
    low, high = [n.bounds for n in nodes if isinstance(n, DrawableText)]
    assert low.y + low.height == pt(208)
    assert high.y == pt(16)


def test_rules_outside_explicit_domain_stay_out_of_label_space(compiler):
    chart = Chart(
        BarMark(
            [10],
            x=value("Kernel", str),
            y=value("Speedup", float),
            baseline=1,
            label=str,
        ),
        RuleMark(y=11),
        y_scale=LogScaleSpec(domain=(1, 10)),
        x_axis=None,
        y_axis=None,
    )
    nodes = compiler.compile_view(
        chart.frame(width=pt(200), height=pt(200))
    ).drawable.walk()
    assert not any(isinstance(n, DrawableLine) for n in nodes)


def test_legend_defaults_to_right_and_rejects_unknown_position():
    assert Legend("Pass").position == "right"
    with pytest.raises(ValueError, match="Legend position"):
        Legend(position="inside")


@pytest.mark.parametrize("position", ["top", "bottom"])
def test_horizontal_legend_preserves_plot_width_and_clears_axes(compiler, position):
    mark = PointMark(
        (0, 1),
        x=value("X", float),
        y=value("Y", float),
        color=value("Build", lambda i: ("Debug", "Release")[i]),
    )

    def draw(legend):
        chart = Chart(
            mark,
            x_axis=Axis(title="Duration"),
            y_axis=None,
            legend=legend,
            plot_insets=ChartInsets(left=pt(30), right=pt(10)),
        ).frame(width=pt(500), height=pt(230))
        return list(compiler.compile_view(chart).drawable.walk())

    nodes = draw(Legend(position=position))
    labels = {n.text: n.bounds for n in nodes if isinstance(n, DrawableText)}
    points = [
        n
        for n in nodes
        if isinstance(n, DrawableEllipse) and "key:legend" not in n.identity
    ]
    swatches = [
        n
        for n in nodes
        if isinstance(n, DrawableEllipse) and "key:legend" in n.identity
    ]
    assert [s.fill for s in swatches] == [p.fill for p in points]
    assert [p.bounds.x for p in points] == [
        p.bounds.x for p in draw(None) if isinstance(p, DrawableEllipse)
    ]
    title, debug, release = (labels[name] for name in ("Build", "Debug", "Release"))
    assert title.y == debug.y == release.y
    assert title.x + title.width < debug.x < debug.x + debug.width < release.x
    assert ((title.x + release.x + release.width) / 2).points == pytest.approx(260)
    if position == "top":
        assert title.y.points == pytest.approx(12)
        assert title.y + title.height < points[-1].bounds.y
    else:
        assert labels["Duration"].y + labels["Duration"].height < title.y
        assert (title.y + title.height).points == pytest.approx(230 - 12)


@pytest.mark.parametrize("position", ["top", "bottom"])
def test_wrapped_legend_centers_each_row_and_stays_fixed_during_reveals(
    compiler, position
):
    names = ("Alpha", "Bravo", "Delta", "Gamma", "Echo")
    style = Typography(compiler.environment[ChartLegendTextStyle].font, pt(20))

    def draw(count):
        chart = Chart(
            BarMark(
                range(len(names)),
                x=value("X", lambda i: "A"),
                y=value("Y", lambda i: i + 1),
                color=value("Series", lambda i: names[i]),
                position="grouped",
                visible=lambda i: i < count,
                key=str,
            ),
            x_axis=None,
            y_axis=None,
            legend=Legend(position=position, title=""),
        ).with_token(ChartLegendTextStyle, ChartLegendTextStyle.set(style))
        return list(
            compiler.compile_view(
                chart.frame(width=pt(250), height=pt(330))
            ).drawable.walk()
        )

    def legend(nodes):
        return [(n.identity, n.bounds) for n in nodes if "key:legend:" in n.identity]

    nodes = draw(len(names))
    assert legend(nodes) == legend(draw(1))
    labels = [n for n in nodes if isinstance(n, DrawableText)]
    assert tuple(n.text for n in labels) == names
    swatches = [
        n
        for n in nodes
        if isinstance(n, DrawableRectangle) and "key:legend:" in n.identity
    ]
    bars = [n for n in nodes if isinstance(n, DrawableRectangle) and n not in swatches]
    assert len(swatches) == len(bars) == len(names)
    rows = {}
    for swatch, label in zip(swatches, labels):
        box = swatch.bounds
        b = label.bounds
        assert (box.y + box.height / 2).points == pytest.approx(
            (b.y + b.height / 2).points
        )
        assert pt(12) <= box.x < b.x < b.x + b.width <= pt(238)
        rows.setdefault(b.y, []).append((box.x, b.x + b.width))
    assert len(rows) > 1
    for row in rows.values():
        assert ((row[0][0] + row[-1][1]) / 2).points == pytest.approx(125)
    if position == "top":
        assert max(rows) + labels[-1].bounds.height < min(n.bounds.y for n in bars)
    else:
        assert min(rows) > max(n.bounds.y + n.bounds.height for n in bars)


def test_explicit_entries_supply_legend_without_a_color_channel(compiler):
    colors = (Color("#0000FF"), Color("#FF0000"))
    chart = Chart(
        LineMark(
            [1, 2], x=value("X", float), y=value("Y", float), stroke=Stroke(colors[0])
        ),
        x_axis=None,
        y_axis=None,
        legend=Legend(
            title="Phase",
            position="bottom",
            entries=(LegendEntry("First", colors[0]), LegendEntry("Next", colors[1])),
        ),
    ).frame(width=pt(380), height=pt(180))
    nodes = list(compiler.compile_view(chart).drawable.walk())
    assert [n.text for n in nodes if isinstance(n, DrawableText)] == [
        "Phase",
        "First",
        "Next",
    ]
    assert [n.color for n in nodes if isinstance(n, DrawableRectangle)] == [
        "#0000FF",
        "#FF0000",
    ]


def test_line_color_groups_interleaved_observations_in_input_order(compiler):
    rows = [("B", 2, 10), ("A", 1, 70), ("B", 1, 30), ("A", 2, 40)]
    mark = LineMark(
        rows,
        x=value("Run", lambda r: r[1]),
        y=value("Time", lambda r: r[2]),
        color=value("Engine", lambda r: r[0]),
        key=lambda r: r[1],
        stroke=Stroke(
            width=pt(3),
            dash=(pt(2), pt(4)),
            opacity=0.6,
            line_cap="round",
            line_join="bevel",
        ),
    )
    _, _, color = mark.prepare().domain_contributions()
    assert color == DomainContribution.categorical(
        "color", ("B", "A", "B", "A"), label="Engine", symbol="line"
    )
    chart = Chart(
        mark,
        x_axis=None,
        y_axis=None,
        legend=Legend(position="top"),
        color_scale=OrdinalScaleSpec(
            (Color("#FF0000"), Color("#0000FF")), domain=("A", "B")
        ),
    )
    nodes = list(
        compiler.compile_view(
            chart.frame(width=pt(400), height=pt(200))
        ).drawable.walk()
    )
    assert [n.text for n in nodes if isinstance(n, DrawableText)] == [
        "Engine",
        "A",
        "B",
    ]
    paths = [n for n in nodes if isinstance(n, DrawablePath)]
    assert len(paths) == 2
    by_color = {path.stroke: path for path in paths}
    a, b = by_color["#FF0000"], by_color["#0000FF"]
    assert a.commands[0].point.x < a.commands[1].point.x
    assert b.commands[0].point.x > b.commands[1].point.x
    assert a.bounds.y + a.bounds.height < b.bounds.y
    for path in paths:
        assert len(path.commands) == 2
        assert path.stroke_width == pt(3)
        assert path.dash == (pt(2), pt(4))
        assert path.stroke_opacity == 0.6
        assert (path.line_cap, path.line_join) == ("round", "bevel")


@pytest.mark.parametrize("hidden", [False, True])
def test_line_gaps_are_local_to_each_category(compiler, hidden):
    mark = LineMark(
        [
            ("A", 1, 2),
            ("B", 1, 1),
            ("A", 2, 5 if hidden else None),
            ("B", 2, 2),
            ("A", 3, 4),
            ("B", 3, 3),
            ("A", 4, 6),
        ],
        x=value("Run", lambda r: r[1]),
        y=value("Time", lambda r: r[2]),
        color=value("Engine", lambda r: r[0]),
        visible=lambda r: not hidden or r[:2] != ("A", 2),
        key=lambda r: r[1],
        stroke=Stroke(opacity=0.7),
    )
    chart = Chart(mark, x_axis=None, y_axis=None)
    nodes = list(
        compiler.compile_view(
            chart.frame(width=pt(400), height=pt(200))
        ).drawable.walk()
    )
    a, b = [n for n in nodes if isinstance(n, DrawablePath)]
    (dot,) = [n for n in nodes if isinstance(n, DrawableEllipse)]
    assert len(a.commands) == 2 and len(b.commands) == 3
    assert dot.fill == a.stroke != b.stroke
    assert dot.fill_opacity == a.stroke_opacity == 0.7
    assert dot.bounds.x < a.bounds.x
    assert len({a.identity, b.identity, dot.identity}) == 3
    assert dot.identity.endswith("/vertex:1") and b.identity.endswith("/run:1")
    assert a.identity.endswith("/run:3")


def test_color_grouped_lines_keep_scales_styles_and_keys_across_reveals(compiler):
    def render(show_all):
        mark = LineMark(
            [("A", 1, 10), ("B", 1, 1), ("A", 2, 19), ("B", 2, 2)],
            x=value("X", lambda r: r[1]),
            y=value("Y", lambda r: r[2]),
            color=value("Series", lambda r: r[0]),
            stroke=lambda r: Stroke(width=pt(10 if r[0] == "A" else 2)),
            visible=lambda r: show_all or r[0] == "B",
            key=lambda r: r[1],
        )
        # A repeating palette must still yield distinct series.
        chart = Chart(
            mark,
            x_axis=None,
            y_axis=None,
            color_scale=OrdinalScaleSpec((Color("#00AA00"),)),
            y_scale=LogScaleSpec(),
            legend=Legend(position="bottom", title=""),
        ).frame(width=pt(300), height=pt(200))
        nodes = list(compiler.compile_view(chart).drawable.walk())
        return (
            [n for n in nodes if isinstance(n, DrawablePath)],
            [(n.text, n.bounds) for n in nodes if isinstance(n, DrawableText)],
        )

    (before,), labels = render(False)
    (a, b), after = render(True)
    assert labels == after and [name for name, _ in labels] == ["A", "B"]
    assert a.identity != b.identity == before.identity
    assert before.commands == b.commands
    assert a.stroke == b.stroke == "#00AA00"
    assert a.stroke_width == pt(10) and b.stroke_width == pt(2)
    assert a.commands[0].point.x == pt(12 + 5)


def test_line_mark_rejects_invalid_channel_and_style_inputs(compiler):
    args = {"x": value("X", float), "y": value("Y", float)}
    with pytest.raises(TypeError, match="color"):
        LineMark([1], color=str, **args)
    with pytest.raises(TypeError, match="visible"):
        LineMark([1], visible=False, **args)
    with pytest.raises(TypeError, match="Stroke"):
        compiler.compile_view(Chart(LineMark([1], stroke=lambda r: pt(1), **args)))


@pytest.mark.parametrize(
    "domain",
    [
        (0.3, 0.6),
        (0.0, 0.1 + 0.2),
        (1e-15, 5e-15),
        (1.7e12, 1.7e12 + 1),
        (1.0, 1.0000000000000002),
    ],
)
def test_nice_domains_enclose_even_narrow_or_rounded_values(domain):
    from decimal import localcontext

    with localcontext() as ctx:
        ctx.prec = 4
        lower, upper = LinearScaleSpec().infer_domain(domain)
        ticks = nice_ticks((lower, upper))
    assert lower <= domain[0] < domain[1] <= upper
    assert len(ticks) >= 2
    assert list(ticks) == sorted(set(ticks))
    assert all(lower <= v <= upper for v in ticks)
    assert nice_ticks((0.3, 0.6))[-1] == 0.6


def test_rounding_axis_limits_cannot_drop_a_point(compiler):
    chart = Chart(
        PointMark([0, 0.1 + 0.2], x=value("x", float), y=value("y", float)),
        x_axis=None,
        y_axis=None,
    )
    scene = compiler.compile_view(chart.frame(width=pt(320), height=pt(200)))
    assert (
        len([n for n in scene.drawable.walk() if isinstance(n, DrawableEllipse)]) == 2
    )


@pytest.mark.parametrize("count", [True, 1, 2.5, float("inf")])
def test_tick_counts_must_be_integers(count):
    with pytest.raises(ValueError, match="tick count"):
        Axis(tick_count=count)
    with pytest.raises(ValueError, match="tick count"):
        LinearScaleSpec(tick_count=count)
    with pytest.raises(ValueError, match="tick count"):
        nice_ticks((0, 1), count)


@pytest.mark.parametrize(
    "observations",
    [
        (-1e308, 1e308),
        (1.7976931348623157e308,),
        (-1.7976931348623157e308,),
        (5e-324,),
        (5e-324, 1.5e-323),
    ],
)
def test_extreme_linear_scales_map_both_limits_to_finite_endpoints(observations):
    from math import isfinite

    scale = LinearScaleSpec().resolve(observations, (pt(100), pt(0)))
    low, high = scale.domain
    assert isfinite(low) and isfinite(high)
    assert low <= min(observations) <= max(observations) <= high
    assert scale(low) == pt(100) and scale(high) == pt(0)
    assert all(low <= tick <= high for tick in nice_ticks(scale.domain))


def test_subnormal_log_domain_expands_even_when_base_rounds_to_the_same_value():
    scale = LogScaleSpec(base=1.0000000000000002, nice=False).resolve(
        [5e-324], (pt(0), pt(1))
    )
    assert scale.domain[0] < scale.domain[1]
    assert len(scale.ticks()) == 2


def test_categorical_scales_index_their_domain_once():
    comparisons = 0

    class Key(int):
        __hash__ = int.__hash__

        def __eq__(self, other):
            nonlocal comparisons
            comparisons += 1
            return super().__eq__(other)

    keys = tuple(map(Key, range(100)))
    band = BandScaleSpec().resolve(keys, (pt(0), pt(100)))
    palette = OrdinalScaleSpec(keys).resolve(keys)
    for i in range(len(keys)):
        assert i in band and band.center(i) == pt(i + 0.5)
        assert i in palette and palette(i) == i
    assert comparisons < 10 * len(keys)


@pytest.mark.parametrize("padding", [float("nan"), float("inf")])
def test_band_scale_requires_finite_outer_padding(padding):
    with pytest.raises(ValueError, match="outer padding"):
        BandScaleSpec(padding_outer=padding)


@pytest.mark.parametrize("spec", [LinearScaleSpec, LogScaleSpec])
def test_reversed_range_keeps_the_exact_chart_endpoint(spec):
    limits = pt(193.838), pt(26.162)
    scale = spec(domain=(1, 2)).resolve((), limits)
    assert (scale(1), scale(2)) == limits


@pytest.mark.parametrize(
    "mark,channels",
    [
        (LineMark, ("x", "y", "group", "color")),
        (BarMark, ("x", "y", "group", "color")),
        (PointMark, ("x", "y", "color")),
        (IntervalMark, ("category", "estimate", "lower", "upper")),
    ],
)
def test_channels_require_labeled_accessors_at_construction(mark, channels):
    valid = {key: value(key, float) for key in channels}
    for key in channels:
        with pytest.raises(TypeError, match=rf"{key} channel.*value\("):
            mark([1], **{**valid, key: float})


def test_prepared_lines_retain_values_without_re_evaluating_channels(compiler):
    from deckkit.charts import ChartContext, LinearScale, LineMark, value
    from deckkit.drawables.chart import LinePlot
    from deckkit.geometry import Bounds
    from deckkit.views import Canvas

    calls = []
    prepared = LineMark(
        [2, 4],
        x=value("n", lambda n: n),
        y=value("Cost", lambda n: calls.append(n) or n * 2),
    ).prepare()

    def scene(canvas, size):
        scale = LinearScale((0, 10), (pt(0), pt(160)))
        context = ChartContext(
            canvas, Bounds(pt(0), pt(0), size.width, size.height), scale, scale
        )
        plan = prepared.plan(context)
        plot = plan.plot_data(context)
        assert isinstance(plot, LinePlot)
        (series,) = plot.series
        assert series.name == "Cost" and series.points == ((2, 4), (4, 8))
        return plan.layout(context).elements

    compiler.compile_view(Canvas(scene))
    assert calls == [2, 4]


def test_data_label_units_apply_to_default_and_custom_text_and_preserve_omissions():
    from deckkit.charts import DataLabel

    label = DataLabel(prefix="≈", suffix="×")
    assert label.resolve_text(1, lambda: "10") == "≈10×"
    custom = DataLabel(text=lambda n: str(n) if n else None, suffix=" ms")
    assert custom.resolve_text(7, lambda: "value") == "7 ms"
    assert custom.resolve_text(0, lambda: "value") is None
    with pytest.raises(TypeError, match="strings"):
        DataLabel(suffix=2)


@pytest.mark.parametrize("kind", [BarMark, PointMark, LineMark])
def test_affixes_wrap_mark_labels_and_preserve_invalid_text_errors(compiler, kind):
    from enum import Enum

    class Units(str, Enum):
        MULTIPLE = "×"

    def labels(spec):
        chart = Chart(
            kind(
                [1, 2],
                x=value("x", lambda i: i),
                y=value("Gain", lambda i: i),
                label=spec,
            ),
            x_axis=None,
            y_axis=None,
        )
        return [
            node.text
            for node in compiler.compile_view(chart).drawable.walk()
            if isinstance(node, DrawableText)
        ]

    assert labels(DataLabel(prefix="≈", suffix=Units.MULTIPLE)) == (
        ["≈Gain×"] if kind is LineMark else ["≈1×", "≈2×"]
    )
    assert labels(DataLabel(text=lambda n: "two" if n == 2 else None, suffix="!")) == [
        "two!"
    ]
    with pytest.raises(TypeError, match="string or None"):
        labels(DataLabel(text=lambda _: False, suffix="!"))


def test_custom_line_label_does_not_format_an_opaque_group(compiler):
    class Key:
        def __str__(self):
            raise AssertionError("Unused default")

    group = Key()
    view = Chart(
        LineMark(
            [1, 2],
            x=value("n", float),
            y=value("y", float),
            group=value("id", lambda _: group),
            label=DataLabel(text=lambda _: "Series", suffix="!"),
        ),
        x_axis=None,
        y_axis=None,
    )
    assert any(
        isinstance(d, DrawableText) and d.text == "Series!"
        for d in compiler.compile_view(view).drawable.walk()
    )


def test_hidden_custom_bar_label_skips_unused_number_formatting(compiler):
    class Number(float):
        def __str__(self):
            raise AssertionError("Unused default")

    chart = Chart(
        BarMark(
            [1],
            x=value("n", str),
            y=value("value", Number),
            label=DataLabel(text=lambda _: None, suffix=" ms"),
        ),
        x_axis=None,
        y_axis=None,
    )
    assert not any(
        isinstance(n, DrawableText)
        for n in compiler.compile_view(chart).drawable.walk()
    )


def test_literal_line_titles_keep_their_string_value_with_affixes(compiler):
    from enum import Enum

    class Heading(str, Enum):
        GAIN = "Gain"

    chart = Chart(
        LineMark(
            [1, 2],
            x=value("n", float),
            y=value(Heading.GAIN, float),
            label=DataLabel(suffix="×"),
        ),
        x_axis=None,
        y_axis=None,
    )
    assert [
        n.text
        for n in compiler.compile_view(chart).drawable.walk()
        if isinstance(n, DrawableText)
    ] == ["Gain×"]


def test_bar_plan_reuses_fill_across_final_layouts(compiler):
    from deckkit.charts import ChartContext, LinearScale
    from deckkit.views import Canvas

    def scene(canvas, size):
        calls = []
        content = BarMark(
            [1, 3, 7],
            x=value("x", str),
            y=value("y", float),
            fill=lambda n: calls.append(n) or AccentColor,
        ).prepare()
        context = ChartContext(
            canvas,
            Bounds(pt(0), pt(0), size.width, size.height),
            BandScaleSpec().resolve(["1", "3"], (pt(0), size.width)),
            LinearScale((0, 3), (size.height, pt(0))),
        )
        plan = content.plan(context)
        assert plan.layout(context).elements == plan.layout(context).elements
        assert calls == [1, 3]
        return plan.layout(context).elements

    compiler.compile_view(Canvas(scene))

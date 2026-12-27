import pytest

from deckkit.annotations import Anchor, Annotated, Label, PathAnchor
from deckkit.charts import BarMark, Chart, LineMark, PointMark, value
from deckkit.drawables import DrawableText
from deckkit.units import pt


def _texts(compiler, mark, anchor, **kwargs):
    view = (
        Chart(mark, x_axis=None, y_axis=None, **kwargs)
        .frame(width=pt(500), height=pt(300))
        .key("chart")
    )
    result = compiler.compile_view(
        Annotated(
            view, Label(anchor, "Follows"), Label(anchor, "Override", visible=True)
        )
    )
    return {
        n.text: n.bounds for n in result.drawable.walk() if isinstance(n, DrawableText)
    }


@pytest.mark.parametrize("kind", [PointMark, BarMark, LineMark])
def test_labels_inherit_whole_mark_visibility(compiler, kind):
    def plot(show):
        mark = kind(
            [1, 2],
            x=value("x", str),
            y=value("y", float),
            series="Cost",
            key=str,
            visible=lambda _: show,
        )
        if kind is LineMark:
            anchor = PathAnchor.descendant("chart", "series:Cost/run:1")
        else:
            anchor = Anchor.descendant("chart", "series:Cost/datum:1")
        return _texts(compiler, mark, anchor)

    hidden = plot(False)
    shown = plot(True)
    assert hidden.keys() == {"Override"}
    assert hidden["Override"] == shown["Override"]
    assert shown["Follows"].center == shown["Override"].center


@pytest.mark.parametrize("kind", ["box", "line"])
def test_fully_clipped_custom_mark_does_not_obstruct_data_labels(compiler, kind):
    from deckkit.canvas import CanvasItem, Line, Rect, Stroke
    from deckkit.charts import MarkLayout, MarkPlan, PreparedChartContent
    from deckkit.geometry import Bounds, Point

    class Panel(PreparedChartContent):
        def domain_contributions(self):
            return ()

        def plan(self, ctx):
            return MarkPlan(self.layout)

        def layout(self, ctx):
            area = ctx.plot_bounds
            panel = (
                Rect(area, key="panel")
                if kind == "box"
                else Line(
                    Point(area.x, area.center.y),
                    Point(area.x + area.width, area.center.y),
                    stroke=Stroke(width=pt(150)),
                    key="panel",
                )
            )
            return MarkLayout(
                [CanvasItem(panel, clip=Bounds(pt(0), pt(0), pt(1), pt(1)))]
            )

    point = PointMark(
        [1], x=value("x", float), y=value("y", float), label=lambda _: "Point"
    )
    chart = Chart(
        Panel(), point, x_axis=None, y_axis=None, label_policy="automatic"
    ).frame(width=pt(400), height=pt(220))
    text = [
        n.text
        for n in compiler.compile_view(chart).drawable.walk()
        if isinstance(n, DrawableText)
    ]
    assert text == ["Point"]


@pytest.mark.parametrize("policy", ["all", "automatic"])
def test_hidden_data_labels_hold_their_positions_and_reserve_space_for_callouts(
    compiler, policy
):
    from deckkit.annotations import Beside
    from deckkit.charts import LinearScaleSpec

    scale = LinearScaleSpec(domain=(0, 2))

    def plot(show):
        point = PointMark(
            [1],
            x=value("x", float),
            y=value("y", float),
            label=lambda _: "Internal",
            key=str,
            series="Cost",
            visible=lambda _: show,
        )
        key = "series:Cost/datum:1"
        internal = _texts(
            compiler,
            point,
            Anchor.descendant("chart", f"label:{key}"),
            x_scale=scale,
            y_scale=scale,
            label_policy=policy,
        )
        view = (
            Chart(
                point,
                x_scale=scale,
                y_scale=scale,
                x_axis=None,
                y_axis=None,
                label_policy=policy,
            )
            .frame(width=pt(500), height=pt(300))
            .key("chart")
        )
        label = Label(
            Anchor.descendant("chart", key),
            "External",
            placement=Beside("right"),
            visible=True,
        )
        (external,) = [
            n.bounds
            for n in compiler.compile_view(Annotated(view, label)).drawable.walk()
            if isinstance(n, DrawableText) and n.text == "External"
        ]
        return internal, external

    hidden, before = plot(False)
    shown, after = plot(True)
    assert before == after
    assert hidden.keys() == {"Override"}
    assert (
        shown["Internal"].center == shown["Follows"].center == hidden["Override"].center
    )


def test_omitted_data_label_suppresses_dependent_annotation(compiler):
    point = PointMark(
        [1],
        x=value("x", float),
        y=value("y", float),
        key=str,
        series="Cost",
        label=lambda _: "Long" * 100,
    )
    view = Chart(point, x_axis=None, y_axis=None, label_policy="automatic").key("chart")
    caption = Label(Anchor.descendant("chart", "label:series:Cost/datum:1"), "Missing")
    result = compiler.compile_view(Annotated(view, caption))
    assert not any(isinstance(n, DrawableText) for n in result.drawable.walk())


@pytest.mark.parametrize("width", [317, 318, 319])
def test_inside_label_never_collides_with_its_own_clipped_bar(compiler, width):
    from deckkit.charts import BandScaleSpec, DataLabel

    bars = BarMark(
        [1, 2],
        x=value("x", str),
        y=value("y", float),
        label=DataLabel(position="inside"),
    )
    chart = Chart(
        bars,
        x_axis=None,
        y_axis=None,
        legend=None,
        label_policy="automatic",
        x_scale=BandScaleSpec(padding_outer=0),
    ).frame(width=pt(width), height=pt(220))
    assert [
        n.text
        for n in compiler.compile_view(chart).drawable.walk()
        if isinstance(n, DrawableText)
    ] == ["1", "2"]


@pytest.mark.parametrize("policy", ["all", "automatic"])
def test_unused_leader_is_a_known_unavailable_attachment(compiler, policy):
    from deckkit.charts import SeriesKeys

    point = PointMark(
        [1], x=value("x", float), y=value("Count", float), key=str, label=True
    )
    caption = Label(
        Anchor.descendant("plot", SeriesKeys("Count").datum(1, part="leader")),
        "Missing",
    )
    view = Annotated(Chart(point, label_policy=policy).key("plot"), caption)
    assert not any(
        isinstance(n, DrawableText) and n.text == "Missing"
        for n in compiler.compile_view(view).drawable.walk()
    )


@pytest.mark.parametrize("kind", [BarMark, PointMark])
def test_filtered_data_retains_unavailable_keys_without_styling_the_filtered_row(
    compiler, kind
):
    from deckkit.charts import BandScaleSpec, SeriesKeys

    names = SeriesKeys("Cost")
    calls = []

    def fill(n):
        from deckkit.themes import Color

        assert n == 1
        return Color("#123456")

    mark = kind(
        [1, 2],
        x=value("Band", str),
        y=value("Cost", float),
        key=lambda n: calls.append(n) or n,
        label=True,
        fill=fill,
    )
    view = Chart(
        mark, x_axis=None, y_axis=None, x_scale=BandScaleSpec(domain=("1",))
    ).key("plot")
    result = compiler.compile_view(
        Annotated(
            view,
            *[
                Label(Anchor.descendant("plot", names.datum(2, part=part)), "Filtered")
                for part in ("mark", "label")
            ],
        )
    )
    assert not any(
        isinstance(n, DrawableText) and n.text == "Filtered"
        for n in result.drawable.walk()
    )
    assert calls == [1, 2]


def test_missing_interval_and_zero_caps_are_unavailable(compiler):
    from deckkit.charts import IntervalMark, SeriesKeys

    mark = IntervalMark(
        [1, 2],
        category=value("group", str),
        estimate=value("Time", lambda x: None if x == 1 else 4.0),
        lower=value("lower", lambda _: 3.0),
        upper=value("upper", lambda _: 5.0),
        key=str,
        cap_length=pt(0),
    )
    parts = (
        SeriesKeys("Time").datum(1, part="estimate"),
        SeriesKeys("Time").datum(2, part="upper"),
    )
    scene = compiler.compile_view(
        Annotated(
            Chart(mark).key("plot"),
            *[Label(Anchor.descendant("plot", part), "Hidden") for part in parts],
        )
    )
    assert not any(
        isinstance(n, DrawableText) and n.text == "Hidden"
        for n in scene.drawable.walk()
    )


@pytest.mark.parametrize("prior", [True, False])
def test_hidden_run_retains_its_path_even_with_visible_missing_values(compiler, prior):
    from deckkit.charts import SeriesKeys

    def build(show):
        mark = LineMark(
            range(1 if prior else 3, 6),
            x=value("x", float),
            y=value("Cost", lambda n: None if n == 3 else float(n)),
            key=str,
            series="Cost",
            label=True,
            visible=lambda n: show or n <= 3,
        )
        path = PathAnchor.descendant("chart", SeriesKeys("Cost").run(4))
        return _texts(compiler, mark, path)

    assert "Follows" not in build(False)
    assert "Follows" in build(True)


@pytest.mark.parametrize("mode", ["filtered", "missing", "joined"])
def test_an_observation_that_no_longer_starts_a_run_suppresses_path_callouts(
    compiler, mode
):
    from deckkit.charts import BandScaleSpec, SeriesKeys

    mark = LineMark(
        [1, 2, 3],
        x=value("x", str),
        y=value("Cost", lambda i: None if i == 1 and mode == "missing" else float(i)),
        key=str,
    )
    domain = ("2", "3") if mode == "filtered" else ("1", "2", "3")
    plot = Chart(mark, x_scale=BandScaleSpec(domain=domain)).key("plot")
    key = SeriesKeys("Cost").run(2 if mode == "joined" else 1)
    caption = Label(PathAnchor.descendant("plot", key), "Inactive")
    assert not any(
        isinstance(n, DrawableText) and n.text == "Inactive"
        for n in compiler.compile_view(Annotated(plot, caption)).drawable.walk()
    )


@pytest.mark.parametrize("policy", ["automatic", "all"])
@pytest.mark.parametrize("values", [(-1, 0), (1, 2), (0.4, 0.4)])
@pytest.mark.parametrize("radius", [0, 3])
def test_markerless_label_requires_a_nonempty_visible_stroke(
    compiler, policy, values, radius
):
    from deckkit.charts import LinearScaleSpec, SeriesKeys

    scale = LinearScaleSpec(domain=(0, 1))
    mark = LineMark(
        values,
        x=value("x", float),
        y=value("Cost", lambda x: 0.5),
        series="cpu",
        point_radius=pt(radius),
        label=True,
    )
    label = Anchor.descendant("chart", SeriesKeys("cpu").end(part="label"))
    plot = Chart(
        mark,
        x_axis=None,
        y_axis=None,
        x_scale=scale,
        y_scale=scale,
        label_policy=policy,
    ).key("chart")
    drawing = compiler.compile_view(Annotated(plot, Label(label, "Follows"))).drawable
    captions = [n.text for n in drawing.walk() if isinstance(n, DrawableText)]
    assert ("cpu" in captions) == bool(radius)
    assert ("Follows" in captions) == bool(radius)


def test_mark_can_declare_a_hidden_guide_without_drawing_a_symbol(compiler):
    from deckkit.charts import MarkLayout, MarkPlan, PreparedChartContent
    from deckkit.layout import LocalAnchor

    class Guides(PreparedChartContent):
        def domain_contributions(self):
            return ()

        def plan(self, context):
            layout = MarkLayout(
                anchors={
                    "spot": LocalAnchor(
                        context.data_bounds, visible=False, obstacle=False
                    )
                }
            )
            layout.declare(["spot", "absent"])
            return MarkPlan(lambda ctx: layout)

    labels = _texts(compiler, Guides(), Anchor.descendant("chart", "spot"))
    assert labels.keys() == {"Override"}


@pytest.mark.parametrize("policy", ["all", "automatic"])
def test_zero_bar_is_a_baseline_guide_with_conditional_label(compiler, policy):
    from deckkit.charts import SeriesKeys

    def chart(reveal):
        mark = BarMark(
            [0, 1],
            x=value("x", str),
            y=value("Amount", float),
            visible=lambda n: bool(n) or reveal,
            label=str,
            key=str,
        )
        return _texts(
            compiler,
            mark,
            Anchor.descendant("chart", SeriesKeys("Amount").datum(0)),
            label_policy=policy,
        )

    shown, hidden = chart(True), chart(False)
    assert "0" in shown and "0" not in hidden
    assert "Follows" in shown and "Follows" not in hidden
    assert shown["Override"] == hidden["Override"]

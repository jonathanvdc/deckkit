"""Per-connection styling, discontinuities and stable line attachments."""

import pytest

from deckkit.annotations import Annotated, Label, PathAnchor
from deckkit.canvas import Stroke
from deckkit.charts import Chart, LineMark, LineSegment, SeriesKeys, value
from deckkit.drawables import DrawableEllipse, DrawablePath, DrawableText
from deckkit.themes import Color
from deckkit.units import pt

BLUE = Color("#0000CC")
RED = Color("#CC0000")


def line(segment, **opts):
    return LineMark(
        range(5),
        x=value("Time", float),
        y=value("Cost", float),
        series="CPU",
        key=lambda i: 100 + i,
        stroke=Stroke(BLUE, pt(3)),
        segment=segment,
        **opts,
    )


def draw(compiler, mark, *args, **kwargs):
    chart = (
        Chart(mark, x_axis=None, y_axis=None, legend=None, **kwargs)
        .frame(width=pt(500), height=pt(300))
        .key("plot")
    )
    drawing = compiler.compile_view(Annotated(chart, *args) if args else chart).drawable
    return (
        [n for n in drawing.walk() if isinstance(n, DrawablePath)],
        [n for n in drawing.walk() if isinstance(n, DrawableText)],
        [n for n in drawing.walk() if isinstance(n, DrawableEllipse)],
    )


def test_segment_change_joins_at_shared_point_and_uses_terminal_color(compiler):
    seen = []

    def segment(a, b):
        seen.append((a, b))
        return (
            LineSegment()
            if a < 2
            else LineSegment(Stroke(RED, pt(12), dash=(pt(4), pt(2))))
        )

    paths, labels, markers = draw(compiler, line(segment, label=True))
    assert seen == [(0, 1), (1, 2), (2, 3), (3, 4)]
    first, second = paths
    assert len(first.commands) == len(second.commands) == 3
    assert first.commands[-1].point == second.commands[0].point
    assert first.stroke == BLUE.hex
    assert second.stroke == labels[0].color == markers[0].fill == RED.hex
    assert second.dash == (pt(4), pt(2))
    assert first.bounds.x == pt(12 + 6)
    assert second.bounds.y >= pt(12 + 6)


def test_segment_breaks_isolate_rows_without_dropping_them(compiler):
    def segment(a, b):
        return None if 2 in (a, b) else LineSegment()

    paths, _, dots = draw(compiler, line(segment))
    assert len(paths) == 2 and len(dots) == 1
    assert (
        paths[0].commands[-1].point.x
        < dots[0].bounds.center.x
        < paths[1].commands[0].point.x
    )
    assert not draw(compiler, line(segment, point_radius=pt(0)))[2]


@pytest.mark.parametrize("reveal", [False, True])
def test_segment_reveal_keeps_same_keys_for_identical_paint(compiler, reveal):
    mark = line(
        lambda a, b: LineSegment(visible=a < 2 or reveal, starts_run=a == 2),
        label=lambda i: f"At {i}",
        point_radius=pt(0),
    )
    key = SeriesKeys("CPU").run(102)
    caption = Label(PathAnchor.descendant("plot", key), "Second")
    paths, labels, _ = draw(compiler, mark, caption)
    assert len(paths) == 1 + int(reveal)
    assert len(paths[0].commands) == 3
    assert {n.text for n in labels} == ({"At 4", "Second"} if reveal else {"At 2"})


def test_segment_selectors_work_locally_with_groups_and_gaps(compiler):
    rows = [("A", 0), ("B", 0), ("A", 1), ("B", 1), ("A", 2), ("A", 3)]
    calls = []

    def select(a, b):
        calls.append((a, b))
        return LineSegment(Stroke(RED, pt(5)))

    mark = LineMark(
        rows,
        x=value("x", lambda r: r[1]),
        y=value("y", lambda r: None if r[1] == 2 else r[1]),
        color=value("group", lambda r: r[0]),
        segment=select,
    )
    paths, _, dots = draw(compiler, mark)
    assert calls == [(rows[0], rows[2]), (rows[1], rows[3])]
    assert len(paths) == 2 and len(dots) == 1
    assert all(p.stroke_width == pt(5) for p in paths)
    assert len({p.stroke for p in paths}) == 2


def test_invalid_segment_specification(compiler):
    with pytest.raises(TypeError, match="segment"):
        line(False)
    with pytest.raises(TypeError, match="LineSegment"):
        draw(compiler, line(lambda a, b: Stroke()))
    with pytest.raises(TypeError, match="LineSegment"):
        LineSegment(stroke="red")
    with pytest.raises(TypeError, match="LineSegment"):
        LineSegment(visible=1)


def test_an_isolated_observation_does_not_reserve_the_unused_base_stroke(compiler):
    mark = LineMark(
        range(5),
        x=value("x", float),
        y=value("y", float),
        stroke=Stroke(BLUE, pt(300)),
        segment=lambda a, b: None if a == 0 else LineSegment(Stroke(RED, pt(2))),
    )
    paths, _, dots = draw(compiler, mark)
    assert paths[0].bounds.y == pt(14)
    assert dots[0].bounds.x == pt(12)


@pytest.mark.parametrize("segment", [False, True])
def test_partial_markerless_reveal_still_reserves_its_future_label(compiler, segment):
    from deckkit.charts import PointMark

    def render(reveal):
        seen = []

        def select(a, b):
            seen.append((a, b))
            return LineSegment(Stroke(RED, pt(10)))

        plot = Chart(
            LineMark(
                [0, 1],
                x=value("x", float),
                y=value("y", lambda i: 0.5),
                label=lambda i: "final",
                point_radius=pt(0),
                visible=lambda i: i <= reveal,
                segment=select if segment else None,
            ),
            PointMark([1], x=value("x", float), y=value("y", lambda i: 0.25)),
            x_axis=None,
            y_axis=None,
            legend=None,
        )
        nodes = list(
            compiler.compile_view(
                plot.frame(width=pt(380), height=pt(220))
            ).drawable.walk()
        )
        (dot,) = [n for n in nodes if isinstance(n, DrawableEllipse)]
        assert any(isinstance(n, DrawableText) for n in nodes) == (reveal == 1)
        assert seen == ([(0, 1)] if segment else [])
        return dot.bounds

    assert render(-1) == render(0) == render(1)


@pytest.mark.parametrize("radius", [0, 3])
def test_marker_at_clip_boundary_uses_the_remaining_stroke(compiler, radius):
    from deckkit.charts import LinearScaleSpec

    mark = line(
        lambda a, b: LineSegment() if a < 2 else LineSegment(Stroke(RED, pt(3))),
        label=True,
        point_radius=pt(radius),
    )
    paths, labels, dots = draw(compiler, mark, x_scale=LinearScaleSpec(domain=(0, 2)))
    assert len(paths) == 1
    assert paths[0].stroke == labels[0].color == BLUE.hex
    assert all(dot.fill == BLUE.hex for dot in dots)


@pytest.mark.parametrize("radius", [0, 3])
def test_repeated_terminal_sample_on_a_visible_stroke_supplies_label(compiler, radius):
    mark = LineMark(
        [(0, "first"), (1, "previous"), (1, "final")],
        x=value("x", lambda r: r[0]),
        y=value("y", lambda r: 0.5),
        label=lambda r: r[1],
        point_radius=pt(radius),
    )
    assert [n.text for n in draw(compiler, mark)[1]] == ["final"]


def test_markerless_label_checks_the_final_data_area(compiler):
    from deckkit.charts import LinearScaleSpec

    scale = LinearScaleSpec(domain=(0, 1))
    mark = LineMark(
        [-1, 2.3e-9],
        x=value("x", float),
        y=value("y", lambda x: 0.5),
        label=lambda x: "Longer Label",
        point_radius=pt(0),
    )
    assert draw(compiler, mark, x_scale=scale, y_scale=scale) == ([], [], [])


def test_path_caption_suppresses_when_a_gap_leaves_only_a_dot(compiler):
    from deckkit.annotations import Anchor

    keys = SeriesKeys("CPU")
    dot = Label(Anchor.descendant("plot", keys.vertex(100)), "Dot")
    path = Label(PathAnchor.descendant("plot", keys.run(100)), "Path")
    _, labels, markers = draw(
        compiler, line(lambda a, b: None if a == 0 else LineSegment()), dot, path
    )
    assert len(markers) == 1
    assert [n.text for n in labels] == ["Dot"]


@pytest.mark.parametrize("visible", [True, False])
def test_a_stroke_outside_the_domain_reserves_no_inset(compiler, visible):
    from deckkit.charts import LinearScaleSpec

    def first(width):
        mark = line(
            lambda a, b: (
                LineSegment(Stroke(RED, pt(width)), visible=visible)
                if a >= 1
                else LineSegment()
            ),
            point_radius=pt(0),
        )
        paths, _, _ = draw(compiler, mark, x_scale=LinearScaleSpec(domain=(0, 1)))
        assert len(paths) == 1
        return paths[0].bounds

    assert first(148) == first(3)


@pytest.mark.parametrize("radius", [0, 3])
@pytest.mark.parametrize("positions", [(0, 1, 1, 2), (0, 1 - 2.2e-9, 2)])
def test_coincident_samples_across_style_changes_keep_both_incident_edges(
    compiler, radius, positions
):
    from deckkit.charts import LinearScaleSpec

    mark = LineMark(
        enumerate(positions),
        x=value("x", lambda p: p[1]),
        y=value("Y", lambda p: 0.5),
        stroke=Stroke(BLUE, pt(2)),
        segment=lambda a, b: (
            LineSegment() if a[0] == 0 else LineSegment(Stroke(RED, pt(2)))
        ),
        point_radius=pt(radius),
        label=lambda p: f"idx{p[0]}",
    )
    paths, labels, dots = draw(compiler, mark, x_scale=LinearScaleSpec(domain=(0, 1)))
    assert len(paths) == 1
    assert [n.text for n in labels] == [f"idx{len(positions) - 2}"]
    assert labels[0].color == BLUE.hex
    assert all(n.fill == BLUE.hex for n in dots)


@pytest.mark.parametrize("visible", [True, False])
@pytest.mark.parametrize("points", [[(0, 0.5), (1, 2), (2, 0.7)], [(1, 0.5), (1, 0.5)]])
def test_path_attachment_requires_one_nonempty_continuous_arc(
    compiler, points, visible
):
    from deckkit.charts import LinearScaleSpec

    mark = LineMark(
        points,
        x=value("x", lambda r: r[0]),
        y=value("y", lambda r: r[1]),
        series="CPU",
        segment=lambda a, b: LineSegment(visible=visible),
        point_radius=pt(0),
    )
    caption = Label(PathAnchor.descendant("plot", SeriesKeys("CPU").run()), "Nowhere")
    paths, labels, _ = draw(
        compiler, mark, caption, y_scale=LinearScaleSpec(domain=(0, 1))
    )
    assert not labels
    assert bool(paths) == (visible and len(points) == 3)


@pytest.mark.parametrize("later", [True, False])
def test_observation_anchors_keep_shared_bend_visible_during_segment_reveal(
    compiler, later
):
    from deckkit.annotations import Anchor

    mark = line(
        lambda a, b: LineSegment(visible=later or a < 2, starts_run=a == 2),
        point_radius=pt(0),
    )
    keys = SeriesKeys("CPU")
    captions = [
        Label(Anchor.descendant("plot", keys.vertex(100 + i)), str(i)) for i in range(5)
    ]
    paths, labels, dots = draw(compiler, mark, *captions)
    assert [n.text for n in labels] == list("01234" if later else "012")
    assert labels[2].bounds.center == paths[0].commands[-1].point
    assert not dots


@pytest.mark.parametrize("radius", [0, 3])
def test_vertex_guides_follow_missing_clipped_isolated_and_repeated_observations(
    compiler, radius
):
    from deckkit.annotations import Anchor
    from deckkit.charts import LinearScaleSpec

    values = [(-1, 1), (1, 1), (1, 1), (2, 2), (3, None), (4, 2)]
    mark = LineMark(
        values,
        x=value("x", lambda r: r[0]),
        y=value("y", lambda r: r[1]),
        series="Cost",
        label=True,
        point_radius=pt(radius),
    )
    captions = [
        Label(Anchor.descendant("plot", SeriesKeys("Cost").vertex(i)), str(i))
        for i in range(len(values))
    ]
    _, labels, _ = draw(
        compiler, mark, *captions, x_scale=LinearScaleSpec(domain=(0, 5))
    )
    assert {n.text for n in labels} == set("1235" if radius else "123") | {"Cost"}


def test_vertex_and_end_share_the_clipped_marker_bounds(compiler):
    from deckkit.annotations import Anchor
    from deckkit.geometry import RelativePoint

    keys = SeriesKeys("CPU")
    mark = line(None, label=True, point_radius=pt(10))
    view = (
        Chart(mark, x_axis=None, y_axis=None)
        .frame(width=pt(200), height=pt(40))
        .key("plot")
    )
    labels = [
        Label(Anchor.descendant("plot", part, RelativePoint.top), text)
        for part, text in [(keys.vertex(104), "Vertex"), (keys.end(), "End")]
    ]
    drawing = compiler.compile_view(Annotated(view, *labels)).drawable
    positions = {
        n.text: n.bounds.center for n in drawing.walk() if isinstance(n, DrawableText)
    }
    assert positions["Vertex"] == positions["End"]


@pytest.mark.parametrize("count", [3, 4])
def test_markerless_observation_retains_a_future_connection(compiler, count):
    from deckkit.annotations import Anchor

    def render(reveal):
        mark = LineMark(
            range(count),
            x=value("x", float),
            y=value("y", float),
            series="CPU",
            point_radius=pt(0),
            visible=lambda i: i < 2 or reveal,
        )
        anchor = Anchor.descendant("plot", SeriesKeys("CPU").vertex(2))
        _, labels, _ = draw(
            compiler,
            mark,
            Label(anchor, "At point"),
            Label(anchor, "Reserve", visible=True),
        )
        return {n.text: n.bounds for n in labels}

    before, after = render(False), render(True)
    assert before.keys() == {"Reserve"}
    assert before["Reserve"].center == after["At point"].center


@pytest.mark.parametrize("direction,painted", [(-1, True), (1, False)])
def test_subpixel_legs_use_one_rule_for_vertices_paths_and_labels(
    compiler, direction, painted
):
    from deckkit.annotations import Anchor
    from deckkit.charts import LinearScaleSpec

    delta = 1.8e-9
    x = (0.5, 0.5 + direction * delta, 0.5 + (1 if direction < 0 else 2) * delta)
    names = SeriesKeys("test")
    mark = LineMark(
        x,
        x=value("x", float),
        y=value("y", lambda r: 0.5),
        label=True,
        series=names.name,
        point_radius=pt(0),
    )
    captions = [
        Label(Anchor.descendant("plot", names.vertex(i)), str(i)) for i in range(3)
    ]
    captions.append(Label(PathAnchor.descendant("plot", names.run()), "path"))
    scale = LinearScaleSpec(domain=(0, 1))
    paths, labels, _ = draw(compiler, mark, *captions, x_scale=scale, y_scale=scale)
    assert bool(paths) == painted
    assert {n.text for n in labels} == (
        {"test", "path", "1", "2"} if painted else set()
    )


def test_final_insets_can_move_a_direct_label_to_the_previous_stroke(compiler):
    from deckkit.charts import LinearScaleSpec

    scale = LinearScaleSpec(domain=(0, 1))
    calls = []
    mark = LineMark(
        enumerate((0.3, 0.7, -1, 2.3e-9)),
        x=value("x", lambda r: r[1]),
        y=value("y", lambda r: 0.5),
        point_radius=pt(0),
        series="S",
        label=lambda r: calls.append(r[0]) or f"Longer Label {r[0]}",
    )
    paths, labels, _ = draw(compiler, mark, x_scale=scale, y_scale=scale)
    assert paths
    assert [n.text for n in labels] == ["Longer Label 1"]
    assert calls == [3, 1]


def test_omitted_direct_label_reselects_when_the_final_inset_changes_the_endpoint(
    compiler,
):
    from deckkit.charts import LinearScaleSpec

    scale = LinearScaleSpec(domain=(0, 1))
    mark = LineMark(
        enumerate((0.3, 0.7, -1, 2.3e-9)),
        x=value("x", lambda r: r[1]),
        y=value("y", lambda r: 0.5),
        point_radius=pt(0),
        series="S",
        label=lambda r: "show" if r[0] == 1 else None,
        stroke=Stroke(width=pt(60)),
    )
    assert [n.text for n in draw(compiler, mark, x_scale=scale, y_scale=scale)[1]] == [
        "show"
    ]


def test_longer_replacement_direct_label_stays_inside_the_plot(compiler):
    from deckkit.charts import LinearScaleSpec

    scale = LinearScaleSpec(domain=(0, 1))
    mark = LineMark(
        enumerate((0.3, 1, -1, 2.3e-9)),
        x=value("x", lambda r: r[1]),
        y=value("y", lambda r: 0.5),
        point_radius=pt(0),
        series="S",
        label=lambda r: "Short" if r[0] == 3 else "A much longer fallback",
    )
    paths, labels, _ = draw(compiler, mark, x_scale=scale, y_scale=scale)
    assert [n.text for n in labels] == ["A much longer fallback"]
    assert (
        pt(12)
        <= labels[0].bounds.x
        < labels[0].bounds.x + labels[0].bounds.width
        < paths[0].commands[1].point.x
    )
    assert labels[0].bounds.y + labels[0].bounds.height < paths[0].commands[1].point.y


@pytest.mark.parametrize("xs", [(1e16, 0.5), (-1e16, 0.5), (-1e16, 1e16)])
def test_outlier_clips_symmetrically_even_when_visible_fractions_round_together(
    compiler, xs
):
    from deckkit.charts import LinearScaleSpec

    scale = LinearScaleSpec(domain=(0, 1))

    def render(data):
        mark = LineMark(
            data,
            x=value("x", float),
            y=value("y", lambda r: 0.5),
            point_radius=pt(0),
            label=True,
        )
        paths, labels, _ = draw(compiler, mark, x_scale=scale, y_scale=scale)
        assert len(paths) == 1
        assert len(labels) == int(0.5 in xs)
        return [c.point for c in paths[0].commands]

    forward = render(xs)
    assert forward == render(xs[::-1])[::-1]
    assert forward[0] != forward[1]

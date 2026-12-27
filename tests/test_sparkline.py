from dataclasses import replace
from xml.etree import ElementTree

import pytest
from pptx import Presentation
from pptx.enum.shapes import MSO_SHAPE_TYPE

from deckkit import CompiledDeck
from deckkit.backends import pptx, svg
from deckkit.canvas import Stroke
from deckkit.charts import Chart, LinearScaleSpec, LineMark, value
from deckkit.drawables import (
    DrawableEllipse,
    DrawableLine,
    DrawablePath,
    PathLine,
    PathMove,
)
from deckkit.layout import ProposedSize
from deckkit.themes import Color
from deckkit.units import pt
from deckkit.views.semantic import Sparkline


def test_line_mark_keeps_missing_positions_and_keys_each_visible_run(compiler):
    track = LineMark(
        [(0, None), (1, 3), (2, 5), (3, None), (4, 7), (5, 8), (6, None), (7, 4)],
        x=value("Position", lambda row: row[0]),
        y=value("Value", lambda row: row[1]),
        series="timings",
        key=lambda row: f"sample-{row[0]}",
    )
    x, y = track.prepare().domain_contributions()
    assert x.values == tuple(range(8))
    assert y.values == (3, 5, 7, 8, 4)

    scene = compiler.compile_view(
        Chart(track, x_axis=None, y_axis=None).frame(width=pt(180), height=pt(65))
    ).drawable
    paths = [node for node in scene.walk() if isinstance(node, DrawablePath)]
    dot = next(node for node in scene.walk() if isinstance(node, DrawableEllipse))
    assert [node.identity.split("/key:")[-1] for node in (*paths, dot)] == [
        "series:timings/run:sample-1",
        "series:timings/run:sample-4",
        "series:timings/vertex:sample-7",
    ]
    assert all(len(node.commands) == 2 for node in paths)
    assert paths[0].bounds.x > pt(14)
    assert paths[0].bounds.x + paths[0].bounds.width < paths[1].bounds.x < dot.bounds.x


def test_line_mark_uses_category_centers_in_caller_order(compiler):
    mark = LineMark(
        [("May", 4), ("March", 1), ("April", 2)],
        x=value("Month", lambda row: row[0]),
        y=value("Timing", lambda row: row[1]),
    )
    scene = compiler.compile_view(
        Chart(
            mark,
            x_axis=None,
            y_axis=None,
            y_scale=LinearScaleSpec(domain=(0, 4)),
        ).frame(width=pt(180), height=pt(65))
    ).drawable
    trend = next(node for node in scene.walk() if isinstance(node, DrawablePath))
    start, middle, end = trend.commands
    assert isinstance(start, PathMove)
    assert isinstance(middle, PathLine) and isinstance(end, PathLine)
    assert start.point.x < middle.point.x < end.point.x
    assert start.point.y < end.point.y < middle.point.y


def test_sparklines_share_a_domain_and_keep_reference_styling(compiler):
    token = Sparkline.style_token

    def compile_trend(values, reference=0, domain=(0, 10)):
        return compiler.compile_view(
            Sparkline(values, domain=domain, reference=reference)
            .style(height=pt(24))
            .with_token(
                token,
                token.derive(
                    lambda style: replace(
                        style, reference_stroke=Stroke(Color("#87998A"), pt(1))
                    )
                ),
            )
            .frame(width=pt(110))
        ).drawable

    scenes = [compile_trend([0, 5, 7]), compile_trend([3, 5, 10])]
    paths = [
        next(n for n in scene.walk() if isinstance(n, DrawablePath)) for scene in scenes
    ]
    references = [
        next(n for n in scene.walk() if isinstance(n, DrawableLine)) for scene in scenes
    ]
    assert paths[0].commands[1] == paths[1].commands[1]
    assert references[0].start.y == references[1].start.y
    assert references[0].color == "#87998A"
    assert not any(
        isinstance(n, DrawableLine)
        for n in compile_trend([1, 2], reference=-0.01).walk()
    )
    inferred = compile_trend([1, 2], reference=0, domain=None)
    reference = next(n for n in inferred.walk() if isinstance(n, DrawableLine))
    assert (
        reference.start.y
        > next(n for n in inferred.walk() if isinstance(n, DrawablePath)).bounds.y
    )


def test_sparkline_uses_ideal_width_and_stretches_when_allocated_width(compiler):
    trend = Sparkline([1, 2, 3]).style(ideal_width=pt(58), height=pt(20))
    compiled = compiler.compile_view(trend)
    natural = compiler.layout_engine.measure(compiled.expanded_tree, ProposedSize())
    allocated = compiler.layout_engine.measure(
        compiled.expanded_tree, ProposedSize(width=pt(98))
    )
    assert (natural.bounds.width, natural.bounds.height) == (pt(58), pt(20))
    assert (allocated.bounds.width, allocated.bounds.height) == (pt(98), pt(20))
    narrow = compiler.layout_engine.measure(
        compiled.expanded_tree, ProposedSize(width=pt(1))
    )
    assert narrow.bounds.width == pt(1)
    assert not any(
        isinstance(n, (DrawablePath, DrawableEllipse)) for n in narrow.walk()
    )


def test_sparse_sparklines_and_flat_trends_export(compiler, tmp_path):
    dot = compiler.compile_view(Sparkline([None, 5, None]).frame(width=pt(40)))
    marker = next(n for n in dot.drawable.walk() if isinstance(n, DrawableEllipse))
    assert (marker.bounds.x + marker.bounds.width / 2).points == pytest.approx(20)
    for values in ([], [None, None]):
        empty = compiler.compile_view(Sparkline(values)).drawable
        assert not any(
            isinstance(n, (DrawableEllipse, DrawablePath)) for n in empty.walk()
        )

    flat = compiler.compile_view(Sparkline([4, 4, 4], reference=4).frame(width=pt(72)))
    assert "<path" in svg.render(flat.drawable)
    pptx.render(CompiledDeck.from_views(flat, dot), tmp_path / "sparklines.pptx")
    slides = Presentation(tmp_path / "sparklines.pptx").slides
    assert [shape.shape_type for shape in slides[0].shapes] == [
        MSO_SHAPE_TYPE.AUTO_SHAPE,
        MSO_SHAPE_TYPE.FREEFORM,
    ]
    assert len(slides[1].shapes) == 1
    ElementTree.fromstring(svg.render(dot.drawable))


def test_sparkline_rejects_invalid_scale_input():
    with pytest.raises(ValueError, match="finite or None"):
        Sparkline([float("nan")])
    with pytest.raises(ValueError, match="ordered"):
        Sparkline([2], domain=(5, 1))
    with pytest.raises(ValueError, match="reference must be finite"):
        Sparkline([2], reference=float("inf"))

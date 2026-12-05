from xml.etree import ElementTree

import pytest
from pptx import Presentation

from deckkit import CompiledDeck
from deckkit.backends import pptx, svg
from deckkit.canvas import Stroke
from deckkit.charts import Chart, IntervalMark, LinearScaleSpec, value
from deckkit.drawables import DrawableEllipse, DrawableLine, DrawableRectangle
from deckkit.layout import ProposedSize
from deckkit.themes import Color
from deckkit.units import pt
from deckkit.views.semantic import BulletBand, BulletGraph, EstimateInterval
from examples.compact_tables import latency_estimates, service_levels


def test_bullet_graph_positions_band_actual_and_target_on_one_scale(compiler):
    graph = BulletGraph(
        78,
        target=85,
        domain=(0, 100),
        bands=(BulletBand(70, Color("#DDE4DD")), BulletBand(100, Color("#EEEFEF"))),
    ).style(target_stroke=Stroke(Color("#126258"), pt(1)))
    scene = compiler.compile_view(graph.frame(width=pt(120))).drawable
    track, first, second, actual = [
        node for node in scene.walk() if isinstance(node, DrawableRectangle)
    ]
    target = next(node for node in scene.walk() if isinstance(node, DrawableLine))
    assert first.bounds.x == actual.bounds.x == track.bounds.x
    assert first.bounds.x + first.bounds.width == second.bounds.x
    assert first.bounds.width / track.bounds.width == pytest.approx(0.7)
    assert actual.bounds.width / track.bounds.width == pytest.approx(0.78)
    assert (target.start.x - track.bounds.x) / track.bounds.width == pytest.approx(0.85)
    assert target.color == "#126258"
    assert target.start.y < actual.bounds.y


def test_bullet_graph_negative_values_start_at_zero(compiler):
    def bars(actual):
        shape = BulletGraph(actual, target=0, domain=(-50, 50)).frame(width=pt(100))
        return tuple(compiler.compile_view(shape).drawable.walk())

    negative = bars(-30)
    actual = next(node for node in negative if node.identity.endswith("/key:actual"))
    target = next(node for node in negative if isinstance(node, DrawableLine))
    assert actual.bounds.x < target.start.x
    assert actual.bounds.x + actual.bounds.width == target.start.x == pt(50)
    assert not any(node.identity.endswith("/key:actual") for node in bars(0))


def test_estimates_share_positions_on_shared_domain(compiler):
    def positions(lower, upper):
        chart = EstimateInterval(24, lower, upper, domain=(0, 120)).frame(width=pt(130))
        nodes = tuple(compiler.compile_view(chart).drawable.walk())
        dot = next(node for node in nodes if isinstance(node, DrawableEllipse))
        interval = next(
            node
            for node in nodes
            if isinstance(node, DrawableLine) and node.identity.endswith("/interval")
        )
        return dot.bounds.x + dot.bounds.width / 2, interval.bounds.width

    narrow = positions(21, 27)
    wide = positions(18, 45)
    assert narrow[0] == wide[0]
    assert narrow[1] < wide[1]


def test_interval_mark_supports_vertical_charts_and_a_collapsed_interval(compiler):
    mark = IntervalMark(
        [("A", 3, 2, 6), ("B", 5, 5, 5)],
        category=value("Category", lambda row: row[0]),
        estimate=value("Estimate", lambda row: row[1]),
        lower=value("Lower", lambda row: row[2]),
        upper=value("Upper", lambda row: row[3]),
        key=lambda row: row[0],
        orientation="vertical",
    )
    category, magnitude = mark.domain_contributions()[1], mark.domain_contributions()[0]
    assert category.channel == "x" and category.values == ("A", "B")
    assert magnitude.channel == "y" and magnitude.values == (3, 2, 6, 5, 5, 5)
    chart = Chart(
        mark, x_axis=None, y_axis=None, y_scale=LinearScaleSpec(domain=(0, 8))
    ).frame(width=pt(120), height=pt(68))
    nodes = tuple(compiler.compile_view(chart).drawable.walk())
    first, second = [n for n in nodes if isinstance(n, DrawableEllipse)]
    interval = next(n for n in nodes if n.identity.endswith("/datum:A/interval"))
    assert interval.bounds.width == pt(0) < interval.bounds.height
    assert first.bounds.x < second.bounds.x
    assert second.bounds.y < first.bounds.y
    assert not any(n.identity.endswith("/datum:B/interval") for n in nodes)


@pytest.mark.parametrize(
    "view",
    [BulletGraph(20, target=30, domain=(0, 100)), EstimateInterval(20, 15, 35)],
)
def test_compact_views_have_an_ideal_size_and_grow_to_the_offered_width(compiler, view):
    expanded = compiler.compile_view(
        view.style(ideal_width=pt(81), height=pt(21))
    ).expanded_tree
    natural = compiler.layout_engine.measure(expanded, ProposedSize())
    offered = compiler.layout_engine.measure(expanded, ProposedSize(width=pt(130)))
    assert (natural.bounds.width, natural.bounds.height) == (pt(81), pt(21))
    assert (offered.bounds.width, offered.bounds.height) == (pt(130), pt(21))


def test_compact_views_reject_invalid_input():
    with pytest.raises(ValueError, match="include zero"):
        BulletGraph(20, target=25, domain=(10, 100))
    with pytest.raises(ValueError, match="within its domain"):
        BulletGraph(20, target=110, domain=(0, 100))
    with pytest.raises(ValueError, match="band bounds must increase"):
        BulletGraph(
            20,
            target=25,
            domain=(0, 100),
            bands=(BulletBand(50, Color("#DDDDDD")), BulletBand(49, Color("#BDBDBD"))),
        )
    with pytest.raises(ValueError, match="lower bound"):
        EstimateInterval(20, 30, 15)


def test_compact_views_export_inside_tables(compiler, tmp_path):
    slides = [
        compiler.compile_view(table.frame(width=pt(590)))
        for table in (service_levels(), latency_estimates())
    ]
    for slide in slides:
        ElementTree.fromstring(svg.render(slide.drawable))
    path = tmp_path / "compact.pptx"
    pptx.render(CompiledDeck.from_views(*slides), path)
    presentation = Presentation(path)
    assert len(presentation.slides) == 2
    assert all(
        not any(shape.has_table for shape in slide.shapes)
        for slide in presentation.slides
    )

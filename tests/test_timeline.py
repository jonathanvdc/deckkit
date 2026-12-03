from xml.etree import ElementTree

import pytest

from deckkit import CompiledDeck
from deckkit.backends import pptx, svg
from deckkit.drawables import (
    DrawableEllipse,
    DrawableRectangle,
    DrawableRichText,
    DrawableText,
)
from deckkit.geometry import RelativePoint
from deckkit.themes import AccentColor, CaptionTextStyle, Color
from deckkit.units import pt
from deckkit.views import Rectangle, Spacer, Text, VStack, unbounded
from deckkit.views.semantic import Timeline, TimelineEvent


def test_timeline_wraps_descendants_and_aligns_markers_with_the_first_line(compiler):
    timeline = Timeline(
        TimelineEvent("May 13", "Feedback review and accessibility checks."),
        TimelineEvent("May 13", Text("Updated onboarding goes live.").key("details")),
    )
    wide = compiler.compile_view(timeline.frame(width=pt(640))).drawable
    narrow = compiler.compile_view(timeline.frame(width=pt(160))).drawable
    wide_text = next(node for node in wide.walk() if isinstance(node, DrawableRichText))
    narrow_text = next(
        node for node in narrow.walk() if isinstance(node, DrawableRichText)
    )
    assert len(wide_text.metrics.lines) == 1
    assert len(narrow_text.metrics.lines) > 1
    assert narrow_text.bounds.width <= pt(160)

    rail = next(node for node in narrow.walk() if isinstance(node, DrawableRectangle))
    markers = [node for node in narrow.walk() if isinstance(node, DrawableEllipse)]
    assert len(markers) == 2
    for marker in markers:
        assert (marker.bounds.x + marker.bounds.width / 2).points == pytest.approx(
            (rail.bounds.x + rail.bounds.width / 2).points
        )
    first_line = narrow_text.metrics.lines[0]
    cap_heights = [
        run.metrics.cap_height
        for run in first_line.runs
        if run.metrics.cap_height is not None
    ]
    center = (
        first_line.baseline - max(cap_heights) / 2
        if cap_heights
        else first_line.height / 2
    )
    assert (markers[0].bounds.y + markers[0].bounds.height / 2).points == pytest.approx(
        (narrow_text.bounds.y + center).points
    )
    details = next(
        node
        for node in narrow.walk()
        if isinstance(node, DrawableText) and "key:details:" in node.identity
    )
    assert details.bounds.y > markers[1].bounds.y
    assert details.bounds.x == narrow_text.bounds.x


def test_timeline_fills_height_with_even_gaps_and_keeps_its_minimum(compiler):
    events = (
        TimelineEvent("May 6", "Pilot opens."),
        TimelineEvent("May 13", "Collect feedback.\nReview accessibility findings."),
        TimelineEvent("May 20", "Release."),
    )
    compact = Timeline(*events)
    expanded = Timeline(*events, fill_height=True)
    compact_layout = compiler.compile_view(compact).drawable.children[0]
    filled_layout = compiler.compile_view(
        VStack(
            Spacer(pt(40)),
            expanded.flex()
            .frame(max_width=unbounded, alignment=RelativePoint.top_left)
            .key("allocated"),
            spacing=pt(0),
        ).frame(width=pt(400), height=pt(340))
    ).drawable
    rail = next(
        node for node in filled_layout.walk() if isinstance(node, DrawableRectangle)
    )
    assert rail.bounds.y.points == pytest.approx(40)
    assert rail.bounds.height.points == pytest.approx(300)
    allocated = next(
        node for node in filled_layout.walk() if "key:allocated:" in node.identity
    )
    assert allocated.bounds.width == pt(400)

    def gaps(layout):
        rows = [node for node in layout.walk() if isinstance(node, DrawableRichText)]
        assert len(rows) == 3
        return [
            (right.bounds.y - left.bounds.y - left.bounds.height).points
            for left, right in zip(rows, rows[1:])
        ]

    expanded_gaps = gaps(filled_layout)
    assert expanded_gaps[0] == pytest.approx(expanded_gaps[1])
    assert expanded_gaps[0] > gaps(compact_layout)[0]
    too_short = compiler.compile_view(
        expanded.frame(height=pt(10), alignment=RelativePoint.top_left)
    ).drawable
    assert gaps(too_short) == pytest.approx(gaps(compact_layout))


def test_timeline_exports_themed_markers_rail_and_editable_labels(compiler, tmp_path):
    from pptx import Presentation
    from pptx.enum.shapes import MSO_SHAPE

    timeline = (
        Timeline(
            TimelineEvent("May 6", "Pilot opens."),
            TimelineEvent("May 13", "Release."),
        )
        .with_token(AccentColor, AccentColor.set(Color("#913520")))
        .style(
            rail_width=pt(14),
            rail_color=Color("#506070"),
            label_color=Color("#305080"),
            label_font=CaptionTextStyle,
        )
    )
    compiled = compiler.compile_view(timeline)
    rendered = svg.render(compiled.drawable)
    ElementTree.fromstring(rendered)
    assert "#913520" in rendered
    assert "#506070" in rendered
    assert "#305080" in rendered

    path = tmp_path / "timeline.pptx"
    pptx.render(CompiledDeck.from_views(compiled), path)
    shapes = Presentation(path).slides[0].shapes
    rail, first_dot, first_text, second_dot, second_text = shapes
    assert rail.width == 14 * 12700
    assert first_dot.auto_shape_type == second_dot.auto_shape_type == MSO_SHAPE.OVAL
    assert first_text.text == "May 6 Pilot opens."
    assert second_text.text == "May 13 Release."
    label_runs = [
        run
        for run in first_text.text_frame.paragraphs[0].runs
        if str(run.font.color.rgb) == "305080"
    ]
    assert "".join(run.text for run in label_runs) == "May 6"


def test_empty_and_single_event_timelines(compiler):
    empty = compiler.compile_view(Timeline()).drawable.children[0]
    assert empty.bounds.width == empty.bounds.height == pt(0)

    single = compiler.compile_view(
        Timeline(
            TimelineEvent("Today", Rectangle().frame(width=pt(32), height=pt(18))),
            fill_height=True,
        ).frame(height=pt(180))
    ).drawable
    assert sum(isinstance(node, DrawableEllipse) for node in single.walk()) == 1
    assert sum(isinstance(node, DrawableRectangle) for node in single.walk()) == 1
    assert next(
        node for node in single.walk() if isinstance(node, DrawableEllipse)
    ).bounds.y < pt(22)

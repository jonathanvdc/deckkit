"""Check the geometry and builds of the rendered examples."""

from textwrap import dedent

import pytest
from pptx import Presentation
from pptx.enum.text import PP_ALIGN

from deckkit import Compiler, Deck
from deckkit.backends.pptx_animation import PptxBehaviorKind, plan_slide
from deckkit.drawables import (
    DrawableConnector,
    DrawableEllipse,
    DrawableLine,
    DrawableRectangle,
    DrawableText,
)
from deckkit.themes import AccentColor, ChartGridColor
from deckkit.units import pt
from examples.api_sketch import (
    CanvasSlide,
    ComparisonSlide,
    PipelineSlide,
    ScatterChartSlide,
)
from examples.render import gallery_deck
from examples.showcase import (
    CodeWithResult,
    Layout,
    References,
    TimingsTable,
    Walkthrough,
    showcase_deck,
)


@pytest.mark.parametrize("width", [720, 960])
def test_comparison_uses_one_time_scale(width):
    theme = gallery_deck().theme
    view = Compiler(theme, width=pt(width)).compile_view(ComparisonSlide())
    segments = [d for d in view.drawable.walk() if isinstance(d, DrawableRectangle)]
    durations = [38, 72, 118, 54, 38, 118, 54]
    scale = segments[0].bounds.width.points / durations[0]
    assert [s.bounds.width.points for s in segments] == pytest.approx(
        [ms * scale for ms in durations]
    )
    accent = theme.token_resolver()[AccentColor].to_hex()
    assert [s for s in segments if s.color == accent] == [segments[1]]
    labels = [d.text for d in view.drawable.walk() if isinstance(d, DrawableText)]
    assert "282 ms" in labels and "210 ms" in labels
    assert labels.count("Emit") == 2


@pytest.mark.parametrize("width", [720, 960])
def test_pipeline_moves_highlight_without_moving_stages(width):
    theme = gallery_deck().theme
    slide = Compiler(theme, width=pt(width)).compile_slide(PipelineSlide())
    accent = theme.token_resolver()[AccentColor].to_hex()
    examples = ("return 2 + 3", "Return(Add(2, 3))", "return 5")
    assert len(slide.states) == len(examples)
    positions = []
    for step, state in enumerate(slide.states):
        stages = [d for d in state.drawable.walk() if isinstance(d, DrawableRectangle)]
        assert len(stages) == 3
        assert [s for s in stages if s.color == accent] == [stages[step]]
        positions.append([s.bounds for s in stages])
        text = [d.text for d in state.drawable.walk() if isinstance(d, DrawableText)]
        assert [line for line in text if line in examples] == [examples[step]]
    assert positions[0] == positions[1] == positions[2]


@pytest.mark.parametrize("width", [720, 960])
def test_canvas_peak_follows_the_highest_visible_run(width):
    theme = gallery_deck().theme
    slide = Compiler(theme, width=pt(width)).compile_slide(CanvasSlide())
    opening, revealed = slide.states
    positions = []
    for state, count, expected in ((opening, 2, "Peak 68%"), (revealed, 4, "Peak 91%")):
        nodes = list(state.drawable.walk())
        points = [
            d
            for d in nodes
            if isinstance(d, DrawableEllipse) and "key:point:" in d.identity
        ]
        assert len(points) == count
        positions.append(
            [
                (p.bounds.x + p.bounds.width / 2, p.bounds.y + p.bounds.height / 2)
                for p in points
            ]
        )
        labels = [d for d in nodes if isinstance(d, DrawableText)]
        assert sum(d.text == "Pending" for d in labels) == 4 - count
        (peak,) = [d for d in labels if d.text.startswith("Peak ")]
        assert peak.text == expected
        highest = min(points, key=lambda p: p.bounds.y)
        assert (
            peak.color == highest.fill == theme.token_resolver()[AccentColor].to_hex()
        )
        assert peak.bounds.y + peak.bounds.height < highest.bounds.y
        assert (peak.bounds.x + peak.bounds.width / 2).points == pytest.approx(
            (highest.bounds.x + highest.bounds.width / 2).points
        )
    assert positions[0] == positions[1][:2]


def test_canvas_replaces_the_previous_peak_without_overlapping_labels(gallery_compiler):
    slide = gallery_compiler.compile_slide(CanvasSlide())
    (build,) = slide.animation.builds
    (planned,) = plan_slide(slide).builds
    changes = {}
    for effect, behavior in zip(build.effects, planned.behaviors):
        for endpoint in (effect.before, effect.after):
            if endpoint and isinstance(endpoint.drawable, DrawableText):
                changes[endpoint.drawable.text] = behavior.kind
    assert changes["Peak 68%"] == PptxBehaviorKind.DISAPPEAR
    assert changes["68%"] == changes["Peak 91%"] == PptxBehaviorKind.FADE_IN


@pytest.mark.parametrize("width", [720, 960])
def test_scatter_labels_each_series_at_its_rightmost_point(width):
    theme = gallery_deck().theme
    view = Compiler(theme, width=pt(width)).compile_view(ScatterChartSlide())
    nodes = list(view.drawable.walk())
    points = [d for d in nodes if isinstance(d, DrawableEllipse)]
    labels = [d for d in nodes if isinstance(d, DrawableText)]
    assert len(points) == 6
    assert not any(d.text == "Configuration" for d in labels)
    for name in ("Debug", "Release"):
        (label,) = [d for d in labels if d.text == name]
        series = [p for p in points if f"datum:{name}:" in p.identity]
        last = max(series, key=lambda p: p.bounds.x)
        assert label.color == last.fill
        assert last.bounds.x + last.bounds.width < label.bounds.x
        assert label.bounds.x + label.bounds.width <= pt(width)
        assert (label.bounds.y + label.bounds.height / 2).points == pytest.approx(
            (last.bounds.y + last.bounds.height / 2).points
        )
    grid = theme.token_resolver()[ChartGridColor].to_hex()
    lines = [d for d in nodes if isinstance(d, DrawableLine) and d.color == grid]
    assert len(lines) == 4
    assert all(line.start.y == line.end.y for line in lines)


def test_reflow_connector_follows_the_chart_rules():
    view = Compiler(showcase_deck().theme).compile_slide(Layout()).initial
    nodes = list(view.drawable.walk())
    (arrow,) = [d for d in nodes if isinstance(d, DrawableConnector)]
    left, right = [
        d.bounds
        for d in nodes
        if isinstance(d, DrawableRectangle) and d.bounds.height == pt(2)
    ]
    short, wrapped = [
        d.bounds
        for d in nodes
        if isinstance(d, DrawableText) and d.text.startswith("Compile time")
    ]
    assert wrapped.height == short.height * 2
    assert right.y - left.y == wrapped.height - short.height
    assert arrow.dash and arrow.end_marker == "arrow"
    assert (arrow.start.x, arrow.start.y) == (left.x + left.width, left.y)
    assert (arrow.end.x, arrow.end.y) == (right.x, right.y)


def test_comparison_exports_as_one_editable_powerpoint_table(tmp_path):
    deck = Deck([TimingsTable()], theme=showcase_deck().theme)
    path = tmp_path / "timings.pptx"
    deck.write_pptx(path)
    (table,) = [
        shape.table for shape in Presentation(path).slides[0].shapes if shape.has_table
    ]
    assert [[cell.text for cell in row.cells] for row in table.rows] == [
        ["Compiler pass", "Before (ms)", "After (ms)", "Saved (ms)"],
        ["Parse", "38", "38", "—"],
        ["Lower", "72", "0", "72"],
        ["Optimize", "118", "118", "—"],
        ["Emit", "54", "54", "—"],
        ["Total", "282", "210", "72"],
    ]
    widths = [column.width.pt for column in table.columns]
    assert sum(widths) == pytest.approx(852)
    assert widths[1:] == pytest.approx([widths[0] / 1.5] * 3)
    assert table.cell(2, 0).fill.type != table.cell(1, 0).fill.type
    for row in table.rows:
        assert all(
            row.cells[i].text_frame.paragraphs[0].alignment == PP_ALIGN.RIGHT
            for i in (1, 2, 3)
        )


def test_cited_claim_keeps_a_gutter_before_the_numbered_figure():
    view = Compiler(showcase_deck().theme).compile_slide(References()).initial
    labels = {n.text: n for n in view.drawable.walk() if isinstance(n, DrawableText)}
    claim = [
        labels[text]
        for text in (
            "Compile time fell",
            "26%",
            "from 282 ms to 210 ms.",
            "[1]",
            "See Figure 1 for details.",
        )
    ]
    assert labels["26%"].font_size > labels["Compile time fell"].font_size
    assert (
        max(n.bounds.x + n.bounds.width for n in claim) + pt(40)
        <= labels["Figure 1"].bounds.x
    )
    assert any(text.startswith("[1] DeckKit showcase.") for text in labels)


def test_walkthrough_listings_fit_their_panels():
    deck = showcase_deck()
    compiler = Compiler(deck.theme)
    for slide in deck:
        if not isinstance(slide, (Walkthrough, CodeWithResult)):
            continue
        view = compiler.compile_view(slide)
        listing = next(d for d in view.drawable.walk() if "key:listing:" in d.identity)
        panel = listing.bounds
        lines = [d for d in listing.walk() if isinstance(d, DrawableText)]
        source = dedent(slide.source).strip().splitlines()
        assert [d.text for d in lines] == source
        for line in lines:
            bounds = line.bounds
            assert bounds.x + bounds.width <= panel.x + panel.width - pt(8), line.text
            assert bounds.y + bounds.height <= panel.y + panel.height - pt(8), line.text
        if isinstance(slide, CodeWithResult):
            caption = next(
                d
                for d in view.drawable.walk()
                if isinstance(d, DrawableText) and d.text == slide.caption
            )
            assert panel.y + panel.height + pt(12) <= caption.bounds.y

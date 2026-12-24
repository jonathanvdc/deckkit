"""Check the geometry and builds of the rendered examples."""

from textwrap import dedent

import pytest

from deckkit import Compiler
from deckkit.drawables import (
    DrawableEllipse,
    DrawableLine,
    DrawableRectangle,
    DrawableText,
)
from deckkit.themes import AccentColor, ChartGridColor
from deckkit.units import pt
from examples.api_sketch import ComparisonSlide, PipelineSlide, ScatterChartSlide
from examples.render import gallery_deck
from examples.showcase import CodeWithResult, Walkthrough, showcase_deck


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

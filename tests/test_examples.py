"""Check the geometry and builds of the rendered examples."""

import pytest

from deckkit import Compiler
from deckkit.drawables import DrawableRectangle, DrawableText
from deckkit.themes import AccentColor
from deckkit.units import pt
from examples.api_sketch import ComparisonSlide, PipelineSlide
from examples.render import gallery_deck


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

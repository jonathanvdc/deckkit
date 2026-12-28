import pytest

from deckkit import Deck
from deckkit.drawables import DrawableRichText
from deckkit.themes import SpanStyle
from deckkit.units import pt
from deckkit.views import Slide, Text, TextSpan


def scripts():
    return Text.compose(
        "x", TextSpan.superscript("2", key="power"), TextSpan.subscript("i")
    ).font(size=pt(20))


def test_script_metrics_keep_distinct_baselines_and_anchors(compiler):
    scene = compiler.compile_view(scripts(), inspect=True)
    block = next(n for n in scene.drawable.walk() if isinstance(n, DrawableRichText))
    (line,) = block.metrics.lines
    x, square, i = line.runs
    assert [r.font_size for r in line.runs] == [pt(20), pt(13), pt(13)]
    assert [r.rise for r in line.runs] == [pt(0), pt(6), pt(-5)]
    assert (
        scene.inspect().layout.find(view_type=Text).anchor("power").bounds.width
        == square.width
    )
    for glyph, r in zip(block.children, (x, square, i)):
        top = glyph.content_bounds.y - block.content_bounds.y
        assert top + glyph.metrics.baseline + r.rise == line.baseline
        assert top >= pt(0)
        assert top + r.metrics.line_height <= line.height


def test_script_reset_and_single_shifted_line(compiler):
    shift = SpanStyle(baseline_shift=0.4)
    assert shift.overlay(SpanStyle(baseline_shift=0)).baseline_shift == 0
    assert shift.overlay(SpanStyle(italic=True)).baseline_shift == 0.4
    for delta in [-1, 1]:
        view = Text.compose(TextSpan("x", SpanStyle(baseline_shift=delta)))
        line = next(
            n
            for n in compiler.compile_view(view).drawable.walk()
            if isinstance(n, DrawableRichText)
        ).metrics.lines[0]
        assert pt(0) <= line.baseline <= line.height
    for bad in (1.01, -1.01, float("nan")):
        with pytest.raises(ValueError, match="shift"):
            SpanStyle(baseline_shift=bad)

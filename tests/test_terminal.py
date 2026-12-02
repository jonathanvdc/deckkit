import pytest
from pptx import Presentation

from deckkit import CompiledDeck
from deckkit.animation import EffectKind, SlideTimeline
from deckkit.backends import pptx
from deckkit.drawables import (
    DrawableEllipse,
    DrawableRectangle,
    DrawableRichText,
    DrawableText,
)
from deckkit.theme import Color
from deckkit.units import pt
from deckkit.views import HStack, Rectangle, Slide, State, TextLine, TextSpan, unbounded
from deckkit.views.semantic import Terminal, TerminalCommand, TerminalOutput


def test_terminal_preserves_spacing_and_formats_lines_and_spans(compiler):
    view = Terminal(
        TerminalCommand("inspect", prompt="# "),
        TerminalOutput(
            TextLine("path\t", TextSpan("tmp", background_style=Color("#BCDEF0"))),
            TextLine(""),
            TextLine("  unavailable"),
            role="warning",
            highlight_lines=(3,),
        ),
        width=pt(340),
    ).style(warning_color=Color("#F0CC11"), highlight=Color("#123456"))
    nodes = tuple(compiler.compile_view(view).drawable.walk())
    dots = [node for node in nodes if isinstance(node, DrawableEllipse)]
    assert len(dots) == 3
    rectangles = {
        node.color: node for node in nodes if isinstance(node, DrawableRectangle)
    }
    panel = rectangles["#141922"].bounds
    assert panel.width == pt(340)
    assert dots[0].bounds.y - panel.y == pt(10)
    assert dots[0].bounds.x - panel.x == pt(16)
    assert rectangles["#123456"].bounds.width > rectangles["#BCDEF0"].bounds.width

    command, output = [node for node in nodes if isinstance(node, DrawableRichText)]
    assert [run.text for run in command.metrics.lines[0].runs] == ["# ", "inspect"]
    lines = output.metrics.lines
    assert [[run.text for run in line.runs] for line in lines] == [
        ["path    ", "tmp"],
        [""],
        ["  unavailable"],
    ]
    assert lines[-1].runs[0].color == "#F0CC11"


def test_terminal_title_has_its_own_gap_after_the_dots(compiler):
    compiled = compiler.compile_view(Terminal("Ready", title="Session"))
    nodes = tuple(compiled.drawable.walk())
    first, second, last = (
        node.bounds for node in nodes if isinstance(node, DrawableEllipse)
    )
    title = next(
        node.bounds
        for node in nodes
        if isinstance(node, DrawableText) and node.text == "Session"
    )
    assert second.x - (first.x + first.width) == pt(5)
    assert last.x - (second.x + second.width) == pt(5)
    assert title.x - (last.x + last.width) == pt(9)


def test_terminal_panel_fills_its_offered_column_at_a_fixed_height(compiler):
    view = HStack(
        Rectangle().frame(width=pt(100), height=pt(140)),
        Terminal("Ready", width=unbounded, height=pt(140)).flex(),
        spacing=pt(12),
    ).frame(width=pt(400))
    nodes = tuple(compiler.compile_view(view).drawable.walk())
    panel = next(
        node.bounds
        for node in nodes
        if isinstance(node, DrawableRectangle) and node.color == "#141922"
    )
    dot = next(node.bounds for node in nodes if isinstance(node, DrawableEllipse))
    assert (panel.width, panel.height) == (pt(288), pt(140))
    assert (dot.x - panel.x, dot.y - panel.y) == (pt(16), pt(10))


def test_terminal_panel_fills_an_offered_height(compiler):
    view = Terminal("Ready", width=pt(120), height=unbounded).frame(height=pt(180))
    panel = next(
        node.bounds
        for node in compiler.compile_view(view).drawable.walk()
        if isinstance(node, DrawableRectangle) and node.color == "#141922"
    )
    assert (panel.width, panel.height) == (pt(120), pt(180))


def test_highlighted_terminal_output_exports_as_editable_build(compiler, tmp_path):
    class Transcript(Slide):
        def timeline(self):
            return SlideTimeline.advance_through(State(show=False), State(show=True))

        def body(self, context):
            result = TerminalOutput(
                "  missing entry", highlight_lines=(1,), key="result"
            )
            entries = (result,) if context.state["show"] else ()
            return Terminal(
                TerminalCommand("lookup", key="lookup"), *entries, width=pt(340)
            ).style(chrome="none")

    compiled = compiler.compile_slide(Transcript())
    assert any(
        effect.kind is EffectKind.INSERT and ":result:" in effect.identity
        for effect in compiled.animation.builds[0].effects
    )
    output = tmp_path / "terminal.pptx"
    pptx.render(CompiledDeck((compiled,)), output)
    slide = Presentation(output).slides[0]
    assert any(
        shape.has_text_frame and shape.text == "  missing entry"
        for shape in slide.shapes
    )
    assert slide.element.xpath(".//p:timing")


def test_terminal_rejects_invalid_highlight_indices():
    with pytest.raises(ValueError, match="one-based"):
        TerminalOutput("one\ntwo", highlight_lines=(3,))

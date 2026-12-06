from dataclasses import replace

import pytest

from deckkit import CompiledDeck
from deckkit.animation import (
    AfterPrevious,
    Animation,
    BuildChange,
    EffectKind,
    LocalAnimation,
    LocalStep,
    RevealSlot,
    SetSlot,
    SlideTimeline,
    Typing,
)
from deckkit.annotations import Anchor, Annotated, Label
from deckkit.backends import pptx
from deckkit.drawables import DrawableRectangle, DrawableRichText, DrawableText
from deckkit.geometry import RelativePoint
from deckkit.theme import Color, TextStyle
from deckkit.units import pt
from deckkit.views import (
    BuildAnimatedView,
    BuildSlot,
    Code,
    CodeLine,
    CodeSpan,
    Rectangle,
    Slide,
    State,
    Text,
    TextLine,
    TextSpan,
)
from deckkit.views.semantic import Terminal, TerminalCommand


def _insertions(build):
    return [
        (effect.animation.delay, effect.after.drawable)
        for effect in build.effects
        if effect.kind is EffectKind.INSERT and effect.after is not None
    ]


def test_wrapped_text_typing_uses_final_line_breaks(compiler, tmp_path):
    from pptx import Presentation

    class Wrapped(Slide):
        def timeline(self):
            return SlideTimeline.advance_through(State(show=False), State(show=True))

        def body(self, context):
            return (
                Text("alpha elephant")
                .font(replace(context.environment[TextStyle], size=pt(20)))
                .type_in()
                .hidden(when=not context.state["show"])
                .frame(width=pt(85))
            )

    slide = compiler.compile_slide(Wrapped())
    final = next(
        node
        for node in slide.states[-1].drawable.walk()
        if isinstance(node, DrawableText)
    )
    assert final.metrics.lines == ("alpha", "elephant")
    prefixes = [node for _, node in _insertions(slide.animation.builds[0])]
    first_second_row = next(node for node in prefixes if node.metrics.lines[-1] == "e")
    assert first_second_row.metrics.lines == ("alpha", "e")
    assert first_second_row.content_bounds.y == final.content_bounds.y
    assert prefixes[-1] == final

    output = tmp_path / "typed-text.pptx"
    pptx.render(CompiledDeck((slide,)), output)
    assert any(
        shape.has_text_frame and shape.text == "alpha\ne"
        for shape in Presentation(output).slides[0].shapes
    )


def test_typing_does_not_split_a_grapheme_across_styled_spans(compiler):
    class Styled(Slide):
        def timeline(self):
            return SlideTimeline.advance_through(State(show=False), State(show=True))

        def body(self, context):
            text = Text(
                TextLine(TextSpan("e", foreground_style=Color("#005588")), "\u0301x")
            )
            # Exercise modifiers applied before type_in as well as after it.
            return text.hidden(when=not context.state["show"]).type_in()

    slide = compiler.compile_slide(Styled())
    (delay, prefix), (_, full) = _insertions(slide.animation.builds[0])
    assert delay == pytest.approx(0.055)
    assert isinstance(prefix, DrawableRichText) and isinstance(full, DrawableRichText)
    assert [(run.text, run.color) for run in prefix.metrics.lines[0].runs] == [
        (run.text.rstrip("x"), run.color) for run in full.metrics.lines[0].runs
    ]


@pytest.mark.parametrize("animate_lines", [False, True])
def test_code_typing_keeps_styles_and_leaves_visible_edits_to_the_diff(
    compiler, animate_lines
):
    class Listing(Slide):
        def timeline(self):
            return SlideTimeline.advance_through(
                State(show=False, value='"cat"'),
                State(show=True, value='"cat"'),
                State(show=True, value='"dog"'),
            )

        def body(self, context):
            return (
                Code(
                    CodeLine(
                        CodeSpan("x = "),
                        CodeSpan(
                            context.state["value"], foreground_style=Color("#25733D")
                        ),
                        key="assignment",
                    ),
                    CodeLine("\tprint(x)", key="print", mark="highlight"),
                    animate_lines=animate_lines,
                )
                .type_in(Typing(characters_per_step=2))
                .hidden(when=not context.state["show"])
            )

    slide = compiler.compile_slide(Listing())
    first, edited = slide.animation.builds
    assert any(
        isinstance(node, DrawableRichText)
        and any(
            run.text.startswith('"') and run.color == "#25733D"
            for line in node.metrics.lines
            for run in line.runs
        )
        for _, node in _insertions(first)
    )
    assert any(effect.local_slot for effect in first.effects)
    assert edited.effects and all(
        effect.local_slot is None for effect in edited.effects
    )
    assert all(
        not (isinstance(node, DrawableText) and node.text == 'x = "cat"')
        for node in slide.initial.drawable.walk()
    )


def test_terminal_starts_typed_code_output_after_its_output_pause(compiler):
    class Session(Slide):
        def timeline(self):
            return SlideTimeline.advance_through(State(shown=0), State(shown=3))

        def body(self, context):
            return Terminal(
                TerminalCommand("ls"),
                Code("ab").type_in(Typing(interval=0.1)),
                TerminalCommand("pwd"),
                visible_entries=context.state["shown"],
            ).replay(typing=Typing(interval=0.05), output_delay=0.3)

    slide = compiler.compile_slide(Session())
    timeline = {}
    for time, node in _insertions(slide.animation.builds[0]):
        if isinstance(node, DrawableText):
            text = node.text
        else:
            assert isinstance(node, DrawableRichText)
            text = "".join(run.text for line in node.metrics.lines for run in line.runs)
        timeline.setdefault(text, []).append(time)
    assert timeline["$ ls"] == pytest.approx([0.1])
    assert timeline["a"] == pytest.approx([0.5])
    assert timeline["ab"] == pytest.approx([0.6])
    assert timeline["$ "] == pytest.approx([0, 0.6])


def test_text_line_anchor_resolves_after_wrapping_and_padding(compiler):
    typography = replace(compiler.environment[TextStyle], size=pt(20))
    content = (
        Text("alpha elephant\nend")
        .font(typography)
        .line_anchor("last", first_line=2)
        .key("copy")
        .frame(width=pt(85), alignment=RelativePoint.top_left)
        .padding(pt(10))
    )
    view = Annotated(
        content,
        Label(
            Anchor.descendant("copy", "last", RelativePoint.top_left),
            Rectangle().frame(width=pt(4), height=pt(4)),
            alignment=RelativePoint.top_left,
        ),
    )
    nodes = tuple(compiler.compile_view(view).drawable.walk())
    text = next(node for node in nodes if isinstance(node, DrawableText))
    marker = next(node for node in nodes if isinstance(node, DrawableRectangle))
    assert text.metrics.lines == ("alpha", "elephant", "end")
    assert marker.bounds.x == text.content_bounds.x
    assert marker.bounds.y == text.content_bounds.y + 2 * text.metrics.line_height


def test_reveal_slot_can_hand_off_a_slot_that_showed_temporary_content(compiler):
    class Connection(Slide, BuildAnimatedView[bool]):
        def timeline(self):
            return SlideTimeline.advance_through(State(show=False), State(show=True))

        def build_state(self, context):
            return context.state["show"]

        def body(self, context):
            return BuildSlot("output", Text("OK").type_in(Typing(interval=0.1))).hidden(
                when=not context.state["show"]
            )

        def animate_build(self, change: BuildChange[bool], context):
            if not change.after:
                return None
            return LocalAnimation(
                (
                    LocalStep(
                        (SetSlot("output", Text("."), Animation.discrete(delay=0.08)),)
                    ),
                    LocalStep((RevealSlot("output"),), AfterPrevious(0.2)),
                )
            )

    slide = compiler.compile_slide(Connection())
    timings = {
        node.text: delay for delay, node in _insertions(slide.animation.builds[0])
    }
    assert timings == pytest.approx({".": 0.08, "O": 0.38, "OK": 0.48})

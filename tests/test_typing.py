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
    TypeSlot,
    Typing,
)
from deckkit.annotations import Anchor, Annotated, Label
from deckkit.backends import pptx
from deckkit.drawables import DrawableRectangle, DrawableRichText, DrawableText
from deckkit.geometry import RelativePoint
from deckkit.theme import Color, TextStyle
from deckkit.themes import SpanStyle
from deckkit.units import pt
from deckkit.views import (
    BuildAnimatedView,
    BuildSlot,
    Code,
    CodeLine,
    CodeMark,
    CodeSpan,
    HStack,
    Rectangle,
    Slide,
    State,
    Text,
    TextBoundary,
    TextLine,
    TextSelection,
    TextSpan,
)
from deckkit.views.semantic import Terminal, TerminalCommand


def _insertions(build):
    return [
        (effect.animation.delay, effect.after.drawable)
        for effect in build.effects
        if effect.kind is EffectKind.INSERT and effect.after is not None
    ]


def _compile_type_slot(compiler, content, *, boundary, typing=None, preceding=0):
    action = TypeSlot(
        "copy",
        typing or Typing(),
        from_boundary=boundary,
        preceding_graphemes=preceding,
    )

    class TypedSlot(Slide, BuildAnimatedView[bool]):
        def timeline(self):
            return SlideTimeline.advance_through(State(show=False), State(show=True))

        def build_state(self, context):
            return context.state["show"]

        def body(self, context):
            return BuildSlot("copy", content).hidden(when=not context.state["show"])

        def animate_build(self, change, context):
            if change.after:
                return LocalAnimation((LocalStep((action,)),))
            return None

    return compiler.compile_slide(TypedSlot())


@pytest.mark.parametrize("name", ["", 123])
def test_boundary_names_must_be_nonempty_strings(name):
    with pytest.raises(ValueError, match="boundary must have a nonempty name"):
        TextBoundary(name)
    with pytest.raises(ValueError, match="boundary must have a nonempty name"):
        TypeSlot("copy", from_boundary=name)


@pytest.mark.parametrize("same_line", [True, False])
def test_boundary_names_must_be_unique_within_a_text_block(same_line):
    marker = TextBoundary("start")
    lines = (
        (TextLine(marker, "a", marker, "b"),)
        if same_line
        else (
            TextLine(marker, "a"),
            TextLine(marker, "b"),
        )
    )
    with pytest.raises(ValueError, match="boundary names must be unique"):
        Text(*lines)


def test_type_slot_rejects_an_unknown_boundary(compiler):
    content = Text(TextLine("$ ", TextBoundary("input"), "ls"))
    with pytest.raises(ValueError, match="'copy' has no text boundary 'missing'"):
        _compile_type_slot(compiler, content, boundary="missing")


@pytest.mark.parametrize("content", [Rectangle(), HStack(Text("a"), Text("b"))])
def test_type_slot_requires_one_destination_text_block(compiler, content):
    with pytest.raises(
        ValueError, match="'copy' must contain one destination text block"
    ):
        _compile_type_slot(compiler, content, boundary=None)


def test_type_slot_rejects_a_boundary_inside_a_styled_grapheme(compiler):
    content = Text(
        TextLine(
            TextSpan("e", style=SpanStyle(foreground=Color("#005588"))),
            TextBoundary("input"),
            "\u0301x",
        )
    )
    with pytest.raises(ValueError, match="'input' splits a grapheme"):
        _compile_type_slot(compiler, content, boundary="input")


def test_type_slot_batches_styled_graphemes_after_a_boundary(compiler):
    content = Text(
        TextLine(
            TextSpan("$ ", style=SpanStyle(foreground=Color("#333333"))),
            TextBoundary("input"),
            TextSpan("e", style=SpanStyle(foreground=Color("#005588"))),
            TextSpan("\u0301xyz", style=SpanStyle(foreground=Color("#25733D"))),
            "!",
        ),
        flow="verbatim",
    )
    slide = _compile_type_slot(
        compiler, content, boundary="input", typing=Typing(0.2, characters_per_step=2)
    )
    insertions = _insertions(slide.animation.builds[0])
    assert [delay for delay, _ in insertions] == pytest.approx([0, 0.2, 0.4, 0.6])
    (_, leading), (_, first), (_, second), (_, final) = insertions
    assert isinstance(leading, DrawableText)
    assert leading.text == "$ "
    assert leading.color == "#333333"
    for node, suffix in ((first, "x"), (second, "xyz")):
        assert isinstance(node, DrawableRichText)
        assert [(run.text, run.color) for run in node.metrics.lines[0].runs] == [
            ("$ ", "#333333"),
            ("e\u0301", "#005588"),
            (suffix, "#25733D"),
        ]
    assert final is next(
        node
        for node in slide.states[-1].drawable.walk()
        if isinstance(node, DrawableRichText)
    )


def test_type_slot_maps_a_multiline_boundary_through_wrapping(compiler):
    content = (
        Text(TextLine("alpha elephant"), TextLine("go ", TextBoundary("input"), "now"))
        .font(replace(compiler.environment[TextStyle], size=pt(20)))
        .frame(width=pt(85))
    )
    slide = _compile_type_slot(compiler, content, boundary="input")
    assert [
        node.metrics.lines for _, node in _insertions(slide.animation.builds[0])
    ] == [
        ("alpha", "elephant", "go "),
        ("alpha", "elephant", "go n"),
        ("alpha", "elephant", "go no"),
        ("alpha", "elephant", "go now"),
    ]


def test_type_slot_maps_a_multiline_boundary_through_tab_expansion(compiler):
    content = Text(
        TextLine("first"), TextLine("\t", TextBoundary("input"), "xy"), flow="verbatim"
    )
    slide = _compile_type_slot(compiler, content, boundary="input")
    assert [
        node.metrics.lines for _, node in _insertions(slide.animation.builds[0])
    ] == [
        ("first", "    "),
        ("first", "    x"),
        ("first", "    xy"),
    ]


@pytest.mark.parametrize(("before", "after", "delay"), [("", "xy", 0.2), ("xy", "", 0)])
def test_type_slot_reaches_destination_with_at_most_one_batch(
    compiler, before, after, delay
):
    content = Text(TextLine(before, TextBoundary("input"), after))
    slide = _compile_type_slot(
        compiler, content, boundary="input", typing=Typing(0.2, characters_per_step=3)
    )
    ((insertion_time, final),) = _insertions(slide.animation.builds[0])
    assert insertion_time == pytest.approx(delay)
    assert isinstance(final, DrawableText)
    assert final.text == "xy"
    assert final is next(
        node
        for node in slide.states[-1].drawable.walk()
        if isinstance(node, DrawableText)
    )


@pytest.mark.parametrize("background", [None, Color("#EEEEEE")])
def test_type_slot_keeps_a_preceding_empty_row(compiler, background):
    content = Text(
        TextLine("first"),
        TextLine(background_style=background),
        TextLine(TextBoundary("input"), "xy"),
    )
    slide = _compile_type_slot(compiler, content, boundary="input")
    delay, leading = _insertions(slide.animation.builds[0])[0]
    assert delay == 0
    if background is None:
        assert isinstance(leading, DrawableText)
        assert leading.metrics.lines == ("first", "")
        return
    assert isinstance(leading, DrawableRichText)
    assert [
        "".join(run.text for run in line.runs) for line in leading.metrics.lines
    ] == [
        "first",
        "",
    ]
    assert leading.metrics.lines[1].background == "#EEEEEE"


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
                TextLine(
                    TextSpan("e", style=SpanStyle(foreground=Color("#005588"))),
                    "\u0301x",
                )
            )
            # Exercise modifiers applied before type_in as well as after it.
            return text.hidden(when=not context.state["show"]).type_in()

    slide = compiler.compile_slide(Styled())
    (delay, prefix), (_, full) = _insertions(slide.animation.builds[0])
    assert delay == pytest.approx(0.055)
    assert isinstance(prefix, DrawableText) and isinstance(full, DrawableRichText)
    first, second = full.metrics.lines[0].runs
    assert prefix.text == first.text == "e\u0301"
    assert prefix.color == first.color == "#005588"
    assert second.text == "x"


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
                            context.state["value"],
                            style=SpanStyle(foreground=Color("#25733D")),
                        ),
                        key="assignment",
                    ),
                    CodeLine(
                        "\tprint(x)",
                        key="print",
                        marks=(CodeMark("highlight", "highlight"),),
                    ),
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
        .anchor("last", TextSelection.lines(2))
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


def test_nested_reveal_waits_for_all_parallel_slots(compiler):
    from deckkit.animation import Endpoint, WithPrevious
    from deckkit.views import CompositeView, VStack

    class Child(CompositeView, BuildAnimatedView[int]):
        def build_state(self, context):
            return context.state["step"]

        def body(self, context):
            return VStack(BuildSlot("slow", "ABCDE"), BuildSlot("fast", "FAST"))

        def animate_build(self, change, context):
            return LocalAnimation(
                (
                    LocalStep((TypeSlot("slow", Typing(interval=0.1)),)),
                    LocalStep((SetSlot("fast", Endpoint.AFTER),), WithPrevious(0.1)),
                )
            )

    class Parent(Slide, BuildAnimatedView[int]):
        def timeline(self):
            return SlideTimeline.steps(2)

        def build_state(self, context):
            return context.state["step"]

        def body(self, context):
            return VStack(
                BuildSlot("child", Child()), BuildSlot("done", "DONE")
            ).hidden(when=context.state["step"] == 0)

        def animate_build(self, change, context):
            return LocalAnimation(
                (
                    LocalStep((RevealSlot("child"),)),
                    LocalStep((SetSlot("done", Endpoint.AFTER),), AfterPrevious(0.1)),
                )
            )

    (build,) = compiler.compile_slide(Parent()).animation.builds
    timings = {node.text: delay for delay, node in _insertions(build)}
    assert timings["FAST"] == pytest.approx(0.1)
    assert timings["ABCDE"] == pytest.approx(0.5)
    assert timings["DONE"] == pytest.approx(0.6)


@pytest.mark.parametrize("outgoing", [False, True])
def test_reveal_slot_schedules_ordinary_transitions_from_both_endpoints(
    compiler, outgoing
):
    from deckkit.animation import Endpoint, Transition, WithPrevious
    from deckkit.backends.pptx_animation import PptxBehaviorKind, plan_slide
    from deckkit.views import VStack

    class Reveal(Slide, BuildAnimatedView[int]):
        def timeline(self):
            return SlideTimeline.steps(2)

        def build_state(self, context):
            return context.state["step"]

        def body(self, context):
            fade = replace(
                Transition.fade(), animation=Animation.smooth(0.5, delay=0.05)
            )
            opening = context.state["step"] == 0
            child = VStack(
                Text("Old")
                .key("old")
                .transition(Transition.fade(0.9))
                .hidden(when=not opening or not outgoing),
                Text("Label").key("new").hidden(when=opening),
            )
            return VStack(
                BuildSlot("child", child),
                BuildSlot("done", "DONE").hidden(when=opening),
            ).transition(fade)

        def animate_build(self, change, context):
            return LocalAnimation(
                (
                    LocalStep((RevealSlot("child"),), WithPrevious(0.2)),
                    LocalStep((SetSlot("done", Endpoint.AFTER),), AfterPrevious(0.1)),
                )
            )

    slide = compiler.compile_slide(Reveal())
    *exits, fade, done = plan_slide(slide).builds[0].behaviors
    if outgoing:
        (old,) = exits
        assert old.kind is PptxBehaviorKind.FADE_OUT
        assert (old.delay_ms, old.duration_ms) == (200, 900)
    assert fade.kind is PptxBehaviorKind.FADE_IN
    assert (fade.delay_ms, fade.duration_ms) == (250, 500)
    assert done.delay_ms == (1200 if outgoing else 850)


@pytest.mark.parametrize("reveal", [True, False])
@pytest.mark.parametrize("strict", [True, False])
def test_slot_timing_respects_fallback_without_blocking_static_compilation(
    compiler, reveal, strict
):
    from deckkit.animation import Endpoint, FallbackPolicy, WithPrevious
    from deckkit.backends.pptx_animation import PptxLoweringError, plan_slide
    from deckkit.views import VStack

    timing = Animation.linear(
        0.9, fallback=FallbackPolicy.ERROR if strict else FallbackPolicy.DISCRETE
    )

    class Change(Slide, BuildAnimatedView[int]):
        def timeline(self):
            return SlideTimeline.steps(2)

        def build_state(self, context):
            return context.state["step"]

        def body(self, context):
            done = context.state["step"] == 1
            child = Text("After" if done else "Before").key("child").animation(timing)
            return VStack(
                BuildSlot("main", child),
                BuildSlot("done", Text("Done").hidden(when=not done)),
            )

        def animate_build(self, change, context):
            action = (
                RevealSlot("main")
                if reveal
                else SetSlot("main", Endpoint.AFTER, timing)
            )
            return LocalAnimation(
                (
                    LocalStep((action,), WithPrevious(0.2)),
                    LocalStep((SetSlot("done", Endpoint.AFTER),), AfterPrevious(0.1)),
                )
            )

    slide = compiler.compile_slide(Change())
    if strict:
        with pytest.raises(PptxLoweringError, match="Visual content changed"):
            plan_slide(slide)
    else:
        change, done = plan_slide(slide).builds[0].behaviors
        assert change.duration_ms == 0
        assert done.delay_ms == 300


@pytest.mark.parametrize("reverse", [False, True])
def test_concurrent_slot_validation_uses_all_child_intervals(compiler, reverse):
    from deckkit.animation import TimelineStep, Transition, WithPrevious
    from deckkit.backends.pptx_animation import PptxLoweringError, plan_slide
    from deckkit.views import ZStack

    class Reveal(Slide, BuildAnimatedView[int]):
        def timeline(self):
            return SlideTimeline(
                State(step=0),
                (
                    TimelineStep(State(step=1)),
                    TimelineStep(State(step=2), WithPrevious(0.1)),
                ),
            )

        def build_state(self, context):
            return context.state["step"]

        def body(self, context):
            step = context.state["step"]
            delayed = replace(
                Transition.fade(), animation=Animation.smooth(0.1, delay=0.7)
            )
            layers = [
                Text("B").key("b").hidden(when=step < 2).transition(delayed),
                Text("C")
                .key("c")
                .hidden(when=step < 2)
                .transition(Transition.fade(0.2)),
            ]
            if reverse:
                layers.reverse()
            return BuildSlot(
                "child",
                ZStack(
                    Text("A")
                    .key("a")
                    .hidden(when=step < 1)
                    .transition(Transition.fade(0.6)),
                    *layers,
                ),
            )

        def animate_build(self, change, context):
            return LocalAnimation((LocalStep((RevealSlot("child"),)),))

    with pytest.raises(PptxLoweringError, match="Overlapping animations for slot"):
        plan_slide(compiler.compile_slide(Reveal()))


@pytest.mark.parametrize("preceding", [-1, 0.1, True])
def test_typing_offset_counts_nonnegative_graphemes(preceding):
    with pytest.raises(ValueError, match="preceding_graphemes"):
        TypeSlot("copy", preceding_graphemes=preceding)


def test_typing_offset_preserves_cadence_across_partial_batches(compiler):
    compiled = _compile_type_slot(
        compiler,
        Text("abcde"),
        boundary=None,
        typing=Typing(interval=0.125, characters_per_step=3),
        preceding=5,
    )
    assert [
        (delay, node.text) for delay, node in _insertions(compiled.animation.builds[0])
    ] == [(0.25, "a"), (0.375, "abcd"), (0.5, "abcde")]


@pytest.mark.parametrize("stride", [1, 2, 3, 6, 40])
@pytest.mark.parametrize("prefix", ["abc", "e\u0301bc", "abc\n"])
def test_line_motion_preserves_source_timing_through_highlighted_indentation(
    compiler, stride, prefix
):
    class Listing(Slide):
        def timeline(self):
            return SlideTimeline.steps(2)

        def body(self, context):
            return (
                Code(prefix + "\n    def", animate_lines=True)
                .highlight("    ")
                .type_in(Typing(interval=0.125, characters_per_step=stride))
                .hidden(when=context.state["step"] == 0)
            )

    (build,) = compiler.compile_slide(Listing()).animation.builds
    before = 5 if prefix.endswith("\n") else 4
    from math import ceil

    assert max(d for d, _ in _insertions(build)) == ceil((before + 7) / stride) * 0.125
    second = [
        (d, n)
        for d, n in _insertions(build)
        if isinstance(n, DrawableRichText)
        and any(r.background for line in n.metrics.lines for r in line.runs)
    ]
    assert min(t for t, _ in second) == ceil((before + 1) / stride) * 0.125
    assert sorted(d for d, _ in second) == [
        i * 0.125
        for i in range(ceil((before + 1) / stride), ceil((before + 7) / stride) + 1)
    ]


@pytest.mark.parametrize("tail", ["", "a"])
def test_synchronized_typing_shows_an_authored_prefix_immediately(compiler, tail):
    content = Text(TextLine("$ ", TextBoundary("input"), tail), flow="verbatim")
    compiled = _compile_type_slot(
        compiler, content, boundary="input", typing=Typing(0.125, 3), preceding=5
    )
    inserted = _insertions(compiled.animation.builds[0])
    assert inserted[0][0] == 0 and inserted[0][1].text == "$ "
    assert len(inserted) == (2 if tail else 1)


def test_reordering_lines_after_typing_does_not_constrain_powerpoint_paint_order(
    compiler, tmp_path
):
    class Listing(Slide):
        def timeline(self):
            return SlideTimeline.steps(3)

        def body(self, context):
            step = context.state["step"]
            return (
                Code("a\nb" if step < 2 else "b\na", animate_lines=True)
                .type_in()
                .hidden(when=step == 0)
                .animation(Animation.smooth())
            )

    slide = compiler.compile_slide(Listing())
    assert any(e.local_slot for e in slide.animation.builds[0].effects)
    assert (
        len([e for e in slide.animation.builds[1].effects if e.kind == EffectKind.MOVE])
        == 2
    )
    path = tmp_path / "typed.pptx"
    pptx.render(CompiledDeck((slide,)), path)
    reopened = pytest.importorskip("pptx").Presentation(path)
    assert (
        len(set(reopened.slides[0].element.xpath(".//p:animMotion//p:spTgt/@spid")))
        == 2
    )


def test_reordering_typed_components_after_their_reveal_uses_leaf_motion(
    compiler, tmp_path
):
    from deckkit.views import VStack

    class Listings(Slide):
        def timeline(self):
            return SlideTimeline.steps(3)

        def body(self, context):
            step = context.state["step"]
            rows = "ab" if step < 2 else "ba"
            return VStack(
                *(
                    Code(x, animate_lines=True).type_in().hidden(when=step == 0).key(x)
                    for x in rows
                )
            ).animation(Animation.smooth())

    slide = compiler.compile_slide(Listings())
    assert not slide.animation.motion_spaces
    path = tmp_path / "typed-swap.pptx"
    pptx.render(CompiledDeck((slide,)), path)
    reopened = pytest.importorskip("pptx").Presentation(path)
    assert (
        len(set(reopened.slides[0].element.xpath(".//p:animMotion//p:spTgt/@spid")))
        == 2
    )


def test_slot_motion_preserves_fractional_origins_during_replacement(compiler):
    class Slots(Slide, BuildAnimatedView[int]):
        def timeline(self):
            return SlideTimeline.steps(2)

        def build_state(self, context):
            return context.state["step"]

        def body(self, context):
            step = self.build_state(context)
            return HStack(
                Text("bar" if step else "foo"),
                BuildSlot("x", Text("ab" if step else "xy")),
            )

        def animate_build(self, change, context):
            return LocalAnimation((LocalStep((TypeSlot("x"),)),))

    slide = compiler.compile_slide(Slots())
    assert len(slide.animation.motion_spaces) == 1
    assert any(e.local_slot for e in slide.animation.builds[0].effects)


def test_slide_after_previous_waits_for_a_slot_even_when_its_suffix_is_empty(compiler):
    from deckkit.animation import TimelineStep
    from deckkit.animation._timing import schedule
    from deckkit.backends.pptx_animation import plan_slide

    class Sequence(Slide, BuildAnimatedView[int]):
        def timeline(self):
            return SlideTimeline(
                State(step=0),
                (
                    TimelineStep(State(step=1)),
                    TimelineStep(State(step=2), AfterPrevious()),
                ),
            )

        def build_state(self, context):
            return context.state["step"]

        def body(self, context):
            step = self.build_state(context)
            return HStack(
                BuildSlot("a", Text("a")).hidden(when=step == 0),
                BuildSlot("b", Text(TextLine("$", TextBoundary("input")))).hidden(
                    when=step == 0
                ),
                Text("end").hidden(when=step < 2),
            )

        def animate_build(self, change, context):
            if change.after != 1:
                return None
            typing = Typing(0.125, 1)
            return LocalAnimation(
                (
                    LocalStep(
                        (
                            TypeSlot("a", typing),
                            TypeSlot(
                                "b",
                                typing,
                                from_boundary="input",
                                preceding_graphemes=2,
                            ),
                        )
                    ),
                )
            )

    compiled = compiler.compile_slide(Sequence())
    assert [e.animation.delay for e in compiled.animation.builds[0].effects] == [
        0.125,
        0,
    ]
    assert schedule(compiled.animation)[1].start_ms == 250
    assert plan_slide(compiled).builds[1].start_ms == 250


def test_blank_rows_can_follow_smooth_reindentation_without_text_replacement(
    compiler, tmp_path
):
    class Listing(Slide):
        def timeline(self):
            return SlideTimeline.steps(2)

        def body(self, context):
            content = "  a\n  \n  b" if context.state["step"] else "a\n\nb"
            return Code(content, animate_lines=True).animation(Animation.smooth())

    slide = compiler.compile_slide(Listing())
    assert [e.kind for e in slide.animation.builds[0].effects] == [EffectKind.MOVE] * 3
    pptx.render(CompiledDeck((slide,)), tmp_path / "empty-row.pptx")


@pytest.mark.parametrize("cancel", [False, True])
def test_nested_slot_motion_is_relative_to_the_final_animated_parent(
    compiler, tmp_path, cancel
):
    from deckkit.views import CompositeView

    def gap(width):
        return Rectangle().frame(width=pt(width), height=pt(10))

    class Child(CompositeView, BuildAnimatedView[int]):
        def build_state(self, context):
            return context.state["step"]

        def body(self, context):
            return BuildSlot("inner", Code("aa" if self.build_state(context) else "bb"))

        def animate_build(self, change, context):
            return LocalAnimation((LocalStep((TypeSlot("inner"),)),))

    class Parent(Slide, BuildAnimatedView[int]):
        def timeline(self):
            return SlideTimeline.steps(2)

        def build_state(self, context):
            return context.state["step"]

        def body(self, context):
            step = self.build_state(context)
            inside = HStack(gap(10 if step and cancel else 20), Child(), spacing=pt(0))
            return HStack(
                gap(20 if step else 10), BuildSlot("outer", inside), spacing=pt(0)
            )

        def animate_build(self, change, context):
            return LocalAnimation((LocalStep((RevealSlot("outer"),)),))

    slide = compiler.compile_slide(Parent())
    spaces = slide.animation.motion_spaces
    assert len(spaces) == 1 + int(cancel)
    if cancel:
        assert spaces[1].parent == spaces[0].identity
        assert spaces[1].origins[0] == spaces[1].origins[1]
    pptx.render(CompiledDeck((slide,)), tmp_path / "nested.pptx")

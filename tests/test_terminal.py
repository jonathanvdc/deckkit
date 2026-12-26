import pytest
from pptx import Presentation

from deckkit import CompiledDeck
from deckkit.animation import (
    AfterPrevious,
    Animation,
    EffectKind,
    FallbackPolicy,
    SlideTimeline,
    TimelineStep,
    Typing,
)
from deckkit.backends import pptx
from deckkit.drawables import (
    DrawableEllipse,
    DrawableRectangle,
    DrawableRichText,
    DrawableText,
)
from deckkit.theme import Color, Typography
from deckkit.themes import SpanStyle
from deckkit.units import pt
from deckkit.views import (
    Code,
    CodeLine,
    CodeMark,
    CodeMarkRun,
    CodeMarks,
    HStack,
    Rectangle,
    Slide,
    State,
    Text,
    TextLine,
    TextSpan,
    ZStack,
    unbounded,
)
from deckkit.views.semantic import Terminal, TerminalCommand, TerminalOutput


def test_terminal_preserves_spacing_and_formats_lines_and_spans(compiler):
    view = Terminal(
        TerminalCommand("inspect", prompt="# "),
        TerminalOutput(
            TextLine(
                "path\t", TextSpan("tmp", style=SpanStyle(background=Color("#BCDEF0")))
            ),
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


def test_terminal_replay_runs_alongside_a_slide_animation(compiler, tmp_path):
    class Replay(Slide):
        def timeline(self):
            return SlideTimeline(
                State(shown=1, parallel=0, moved=False, finished=False),
                (
                    TimelineStep(
                        State(shown=3, parallel=2, moved=True, finished=False),
                        animation=Animation.smooth(0.6),
                    ),
                    TimelineStep(
                        State(shown=3, parallel=2, moved=True, finished=True),
                        AfterPrevious(0.05),
                    ),
                    TimelineStep(State(shown=5, parallel=2, moved=True, finished=True)),
                ),
            )

        def body(self, context):
            terminal = Terminal(
                "Ready",
                TerminalCommand("e\u0301x", key="first"),
                TerminalOutput("first result", key="result"),
                TerminalCommand("ls", key="second"),
                Code("config.py"),
                visible_entries=context.state["shown"],
            ).replay()
            parallel = Terminal(
                TerminalCommand("abc", key="first"),
                "other result",
                visible_entries=context.state["parallel"],
                prompt="# ",
            ).replay(typing=Typing(interval=0.2))
            marker = (
                Rectangle()
                .frame(width=pt(20), height=pt(20))
                .key("marker")
                .offset(x=pt(200 if context.state["moved"] else 160))
            )
            return ZStack(
                terminal,
                parallel.offset(y=pt(120)),
                marker,
                Text("Finished").hidden(when=not context.state["finished"]),
            )

    compiled = compiler.compile_slide(Replay())
    states = [state.drawable for state in compiled.states]

    def transcript(drawable):
        if isinstance(drawable, DrawableRichText):
            return [
                "".join(
                    run.text for line in drawable.metrics.lines for run in line.runs
                )
            ]
        if isinstance(drawable, DrawableText):
            return [drawable.text]
        return [line for child in drawable.children for line in transcript(child)]

    assert [transcript(state) for state in states] == [
        ["Ready"],
        ["Ready", "$ e\u0301x", "first result", "# abc", "other result"],
        ["Ready", "$ e\u0301x", "first result", "# abc", "other result", "Finished"],
        [
            "Ready",
            "$ e\u0301x",
            "first result",
            "$ ls",
            "config.py",
            "# abc",
            "other result",
            "Finished",
        ],
    ]
    panels = [
        [
            node.bounds
            for node in state.walk()
            if isinstance(node, DrawableRectangle) and node.color == "#141922"
        ]
        for state in states
    ]
    assert all(bounds == panels[0] for bounds in panels)
    builds = compiled.animation.builds
    assert any(
        effect.kind is EffectKind.MOVE and effect.animation.duration == 0.6
        for effect in builds[0].effects
    )
    assert not any(
        effect.kind is EffectKind.MOVE
        for build in builds[1:]
        for effect in build.effects
    )

    output = tmp_path / "replay.pptx"
    pptx.render(CompiledDeck((compiled,)), output)
    slide = Presentation(output).slides[0]
    clicks = './/p:cTn[@nodeType="mainSeq"]/p:childTnLst/p:par'
    assert len(slide.element.xpath(clicks)) == 2
    motion = slide.element.xpath(clicks + "[1]//p:animMotion/p:cBhvr/p:cTn")
    assert [node.get("dur") for node in motion] == ["600"]
    first_prefix = next(shape for shape in slide.shapes if shape.text == "$ e\u0301")
    assert slide.element.xpath(
        clicks
        + f'[1]//p:cTn[@nodeType="withEffect"][.//p:spTgt[@spid="{first_prefix.shape_id}"]]'
        + "/p:stCondLst/p:cond/@delay"
    ) == ["55", "110"]
    other_prefix = next(shape for shape in slide.shapes if shape.text == "# a")
    assert slide.element.xpath(
        clicks
        + f'[1]//p:cTn[@nodeType="withEffect"][.//p:spTgt[@spid="{other_prefix.shape_id}"]]'
        + "/p:stCondLst/p:cond/@delay"
    ) == ["200", "400"]
    assert slide.element.xpath(
        clicks + "[1]/p:cTn/p:childTnLst/p:par/p:cTn/p:stCondLst/p:cond/@delay"
    ) == ["0", "851"]


def test_moving_terminal_composes_typing_and_child_motion(compiler, tmp_path):
    class StatusTerminal(Terminal):
        def body(self, context):
            indicator = (
                Rectangle(fill=Color("#403CB0"))
                .frame(width=pt(12), height=pt(12))
                .key("indicator")
                .offset(x=pt(48 if context.state["shown"] else 0))
            )
            return ZStack(super().body(context), indicator)

    class MovingTerminal(Slide):
        def timeline(self):
            return SlideTimeline.advance_through(
                State(shown=0, moved=False),
                State(shown=2, moved=True),
                State(shown=2, moved=False),
            )

        def body(self, context):
            return (
                StatusTerminal(
                    TerminalCommand("ls"),
                    "config.py",
                    width=pt(360),
                    visible_entries=context.state["shown"],
                )
                .replay(typing=Typing(interval=0.1))
                .offset(x=pt(192 if context.state["moved"] else 0))
                .animation(Animation.smooth(0.8))
            )

    compiled = compiler.compile_slide(MovingTerminal())
    (space,) = compiled.animation.motion_spaces
    assert space.origins[1].x - space.origins[0].x == pt(192)
    first, second = compiled.animation.builds
    group_motion, child_motion = [
        effect for effect in first.effects if effect.kind is EffectKind.MOVE
    ]
    assert group_motion.identity == space.identity
    assert child_motion.space == space.identity
    assert child_motion.after.bounds.x - child_motion.before.bounds.x == pt(48)
    assert [effect.identity for effect in second.effects] == [space.identity]

    output = tmp_path / "moving-terminal.pptx"
    pptx.render(CompiledDeck((compiled,)), output)
    slide = Presentation(output).slides[0]
    (group,) = slide.shapes
    texts = {
        shape.text: shape
        for shape in group.shapes
        if shape.has_text_frame and shape.text
    }
    assert texts["$ l"].left == texts["$ ls"].left
    assert texts["$ ls"].left == texts["config.py"].left
    assert set(texts) == {"$ ", "$ l", "$ ls", "config.py"}
    prefix = next(
        effect for effect in first.effects if effect.local_slot and effect.after
    )
    assert texts["$ "].left == round(
        (space.origins[0].x + prefix.after.bounds.x).points * 12700
    )
    group_paths = slide.element.xpath(
        f'.//p:animMotion[.//p:spTgt[@spid="{group.shape_id}"]]/@path'
    )
    assert group_paths == ["M 0 0 L 0.2 0 E", "M 0.2 0 L 0 0 E"]
    assert slide.element.xpath(
        f'.//p:animMotion[.//p:spTgt[@spid!="{group.shape_id}"]]/@path'
    ) == ["M 0 0 L 0.05 0 E"]
    assert slide.element.xpath(
        f'.//p:cTn[@nodeType="withEffect"][.//p:spTgt[@spid="{texts["$ l"].shape_id}"]]'
        "/p:stCondLst/p:cond/@delay"
    ) == ["100", "200"]


@pytest.mark.parametrize("mode", ["title", "command", "fixed", "offered"])
def test_terminal_sizes_code_marks_to_the_panel(compiler, mode):
    from deckkit.fonts import Font

    accent = Color("#123456")
    mark_runs = []

    def mark(run):
        mark_runs.append(run)
        return Rectangle(fill=accent)

    code = Code(
        CodeLine("x", marks=(CodeMark("custom", "first"),)),
        CodeLine("y", marks=(CodeMark("custom", "first"),)),
    )
    code = code.with_token(CodeMarks, CodeMarks.set({"custom": mark}))
    command = (
        [TerminalCommand("inspect the full configuration file")]
        if mode == "command"
        else []
    )
    terminal = Terminal(
        *command,
        code,
        title="Complete configuration listing" if mode == "title" else None,
        width={"fixed": pt(160), "offered": unbounded}.get(mode),
    ).style(
        typography=Typography(Font("Source Code Pro"), pt(13)),
        foreground=Color("#FEDCBA"),
    )
    nodes = tuple(compiler.compile_view(terminal.frame(width=pt(260))).drawable.walk())
    rectangles = {
        node.color: node.content_bounds
        for node in nodes
        if isinstance(node, DrawableRectangle)
    }
    panel, band = rectangles["#141922"], rectangles[accent.hex]
    listing = next(
        node for node in nodes if isinstance(node, DrawableText) and node.text == "x\ny"
    )
    assert mark_runs == [CodeMarkRun("custom", 0, 0, 2)]
    assert band.x == panel.x
    assert band.width.points == pytest.approx(panel.width.points, abs=1e-9)
    assert band.width > listing.content_bounds.width + pt(32)
    assert band.height.points == pytest.approx(listing.metrics.height.points, abs=1e-9)
    assert listing.font_size == pt(13)
    assert listing.color == "#FEDCBA"
    if mode in ("fixed", "offered"):
        assert panel.width == {"fixed": pt(160), "offered": pt(260)}[mode]


def test_terminal_preserves_code_syntax_styles(compiler):
    code = Code.from_source('message = "hello"', language="python")
    nodes = compiler.compile_view(Terminal(code)).drawable.walk()
    listing = next(node for node in nodes if isinstance(node, DrawableRichText))
    assert any(
        "hello" in run.text and run.color == "#745137"
        for run in listing.metrics.lines[0].runs
    )


def test_terminal_preserves_code_line_and_mark_animation(compiler, tmp_path):
    class Transcript(Slide):
        def timeline(self):
            return SlideTimeline.advance_through(State(show=False), State(show=True))

        def body(self, context):
            lines = [
                CodeLine(
                    "workers = 4",
                    key="workers",
                    marks=(CodeMark("highlight", "focus"),),
                ),
                CodeLine("timeout = 30", key="timeout"),
            ]
            if context.state["show"]:
                lines.insert(0, CodeLine("enabled = True", key="enabled"))
            code = (
                Code(lines[0], *lines[1:], animate_lines=True)
                .key("config")
                .animation(Animation.smooth(fallback=FallbackPolicy.CROSSFADE))
            )
            return Terminal(TerminalCommand("cat config.py"), code, width=pt(300))

    compiled = compiler.compile_slide(Transcript())
    moves = [
        effect.after.drawable
        for effect in compiled.animation.builds[0].effects
        if effect.kind is EffectKind.MOVE
    ]
    assert {node.text for node in moves if isinstance(node, DrawableText)} == {
        "workers = 4",
        "timeout = 30",
    }
    assert any(
        isinstance(node, DrawableRectangle) and node.content_bounds.width == pt(300)
        for node in moves
    )
    output = tmp_path / "terminal-code.pptx"
    pptx.render(CompiledDeck((compiled,)), output)
    slide = Presentation(output).slides[0]
    text_shapes = {shape.text for shape in slide.shapes if shape.has_text_frame}
    assert {"workers = 4", "timeout = 30", "enabled = True"} <= text_shapes
    assert slide.element.xpath(".//p:animMotion")

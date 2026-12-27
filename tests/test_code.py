from types import MappingProxyType

import pytest

from deckkit.expanded_views import ExpandedText
from deckkit.theme import SpanStyle
from deckkit.themes import (
    AccentColor,
    ClarityTheme,
    Color,
    MutedColor,
    PrimaryColor,
    SurfaceColor,
)
from deckkit.units import pt
from deckkit.views import Code, CodeLine, CodeMark, CodeSpan, PygmentsHighlighter
from deckkit.views.semantic import CodeBlock


def test_code_resolves_cascading_language_token_scopes(compiler):
    class CodeTheme(ClarityTheme):
        code_styles = MappingProxyType(
            {
                "plain": SpanStyle(foreground=PrimaryColor),
                "keyword": SpanStyle(foreground=MutedColor),
                "keyword.declaration": SpanStyle(background=Color("#FFF2A8")),
                "python.keyword": SpanStyle(foreground=AccentColor),
            }
        )

    compiler.environment = compiler.environment.__class__(CodeTheme())
    compiled = compiler.compile_view(
        Code(
            CodeLine(
                CodeSpan("def", token="keyword.declaration"),
                " ",
                CodeSpan("greet", token="name.function"),
                background_style=SurfaceColor,
            ),
            language="python",
        )
    )
    expanded = next(
        node for node in compiled.expanded_tree.walk() if isinstance(node, ExpandedText)
    )
    spans = expanded.styled_lines[0].spans

    assert expanded.flow == "verbatim"
    accent = compiler.environment[AccentColor].hex
    primary = compiler.environment[PrimaryColor].hex
    assert [span.color for span in spans] == [accent, primary, primary]
    assert spans[0].background == "#FFF2A8"
    assert expanded.styled_lines[0].background == compiler.environment[SurfaceColor].hex


def test_code_preserves_source_whitespace(compiler):
    compiled = compiler.compile_view(Code("\tvalue\n\n  return value"))
    text = next(node for node in compiled.drawable.walk() if hasattr(node, "metrics"))
    assert text.metrics.lines == ("    value", "", "  return value")


def test_code_block_adds_themed_container(compiler):
    from deckkit.drawables import DrawableRectangle

    compiled = compiler.compile_view(CodeBlock(Code("value")))
    rectangles = [
        node for node in compiled.drawable.walk() if isinstance(node, DrawableRectangle)
    ]
    assert len(rectangles) == 1
    assert rectangles[0].color == compiler.environment[SurfaceColor].hex


def test_code_block_fills_card_without_knowing_its_inner_width(compiler):
    from deckkit.drawables import DrawableGroup, DrawableRectangle

    compiled = compiler.compile_view(CodeBlock(Code("value")).frame(width=pt(300)))
    rectangle = next(
        node for node in compiled.drawable.walk() if isinstance(node, DrawableRectangle)
    )
    content_frame = next(
        node
        for node in compiled.drawable.walk()
        if isinstance(node, DrawableGroup)
        and node.identity.endswith("deckkit.views.modifier_views.Frame")
        and node.bounds.width == pt(260)
    )

    assert rectangle.bounds.width == pt(300)
    assert content_frame.bounds.x == rectangle.bounds.x + pt(20)


def test_code_marks_fill_card_with_asymmetric_padding(compiler):
    from dataclasses import replace

    from deckkit.drawables import DrawableRectangle, DrawableText
    from deckkit.views import EdgeInsets
    from deckkit.views.semantic import Card

    token = Card.style_token
    view = (
        CodeBlock(Code(CodeLine("value", marks=(CodeMark("highlight", "highlight"),))))
        .with_token(
            token,
            token.derive(
                lambda style: replace(
                    style, padding=EdgeInsets(leading=pt(30), trailing=pt(10))
                )
            ),
        )
        .frame(width=pt(300))
    )
    nodes = tuple(compiler.compile_view(view).drawable.walk())
    surface, mark = (node for node in nodes if isinstance(node, DrawableRectangle))
    label = next(node for node in nodes if isinstance(node, DrawableText))
    assert label.bounds.x == pt(30)
    assert mark.bounds.x == surface.bounds.x
    assert mark.bounds.width == surface.bounds.width


def test_code_marks_use_measured_runs_and_fill_the_card(compiler, tmp_path):
    from pptx import Presentation
    from pptx.enum.text import MSO_ANCHOR

    from deckkit import CompiledDeck
    from deckkit.backends import pptx
    from deckkit.drawables import DrawableRectangle, DrawableText
    from deckkit.geometry import RelativePoint
    from deckkit.views import CodeMarkRun, CodeMarks, Rectangle

    runs = []
    tint = Color("#FFEEDD")
    tab = Color("#AA4400")

    def highlight(run):
        runs.append(run)
        return Rectangle(fill=tint).overlay(
            Rectangle(fill=tab).frame(width=pt(3)), alignment=RelativePoint.left
        )

    view = CodeBlock(
        Code(
            CodeLine("one", marks=(CodeMark("custom", "first"),)),
            CodeLine("two", marks=(CodeMark("custom", "first"),)),
            CodeLine("three"),
            CodeLine("four", marks=(CodeMark("custom", "second"),)),
        ).with_token(CodeMarks, CodeMarks.set({"custom": highlight}))
    ).frame(width=pt(300))
    compiled = compiler.compile_view(view)
    assert runs == [CodeMarkRun("custom", 0, 0, 2), CodeMarkRun("custom", 1, 3, 1)]
    nodes = tuple(compiled.drawable.walk())
    backgrounds = [node for node in nodes if isinstance(node, DrawableRectangle)]
    card, first, first_tab, last, last_tab = backgrounds
    listing = next(node for node in nodes if isinstance(node, DrawableText))
    pitch = listing.metrics.line_height
    assert first.content_bounds.x == last.content_bounds.x == card.content_bounds.x
    assert first.content_bounds.width == last.content_bounds.width == pt(300)
    assert (first.content_bounds.y.points, first.content_bounds.height.points) == (
        pytest.approx((listing.content_bounds.y.points, pitch.points * 2), abs=1e-9)
    )
    assert (last.content_bounds.y.points, last.content_bounds.height.points) == (
        pytest.approx(
            (listing.content_bounds.y.points + pitch.points * 3, pitch.points),
            abs=1e-9,
        )
    )
    for band, edge in ((first, first_tab), (last, last_tab)):
        assert (
            edge.content_bounds.x,
            edge.content_bounds.width,
            edge.content_bounds.height,
        ) == (band.content_bounds.x, pt(3), band.content_bounds.height)
    path = tmp_path / "marked-code.pptx"
    pptx.render(CompiledDeck.from_views(compiled), path)
    shapes = Presentation(path).slides[0].shapes
    assert len(shapes) == 9
    textboxes = list(shapes)[5:]
    assert [shape.text for shape in textboxes] == ["one", "two", "three", "four"]
    assert all(
        shape.text_frame.vertical_anchor == MSO_ANCHOR.MIDDLE for shape in textboxes
    )
    assert [shape.top.pt for shape in textboxes] == pytest.approx(
        [(listing.content_bounds.y + pitch * i).points for i in range(4)], abs=0.001
    )


def test_code_mark_role_must_have_a_factory(compiler):
    with pytest.raises(ValueError, match="CodeMarks.*unregistered"):
        compiler.compile_view(
            Code(CodeLine("test", marks=(CodeMark("unregistered", "role"),)))
        )


def test_code_mark_can_appear_without_replacing_row_textboxes(compiler, tmp_path):
    from pptx import Presentation
    from pptx.enum.shapes import MSO_SHAPE_TYPE
    from pptx.enum.text import MSO_ANCHOR

    from deckkit import CompiledDeck
    from deckkit.animation import EffectKind, SlideTimeline
    from deckkit.backends import pptx
    from deckkit.drawables import DrawableRectangle
    from deckkit.views import Slide, State

    class Listing(Slide):
        def timeline(self):
            return SlideTimeline.advance_through(
                State(mark=None), State(mark="highlight"), State(mark=None)
            )

        def body(self, context):
            return Code(
                CodeLine(
                    "first",
                    marks=(CodeMark("highlight", "current"),)
                    if context.state["mark"]
                    else (),
                ),
                CodeLine("second"),
            )

    compiled = compiler.compile_slide(Listing())
    show, hide = compiled.animation.builds
    (insert,) = show.effects
    (remove,) = hide.effects
    assert insert.kind is EffectKind.INSERT
    assert remove.kind is EffectKind.REMOVE
    assert isinstance(insert.after.drawable, DrawableRectangle)

    path = tmp_path / "mark-build.pptx"
    pptx.render(CompiledDeck((compiled,)), path)
    textboxes = [
        shape
        for shape in Presentation(path).slides[0].shapes
        if shape.shape_type == MSO_SHAPE_TYPE.TEXT_BOX
    ]
    assert [shape.text for shape in textboxes] == ["first", "second"]
    assert all(
        shape.text_frame.vertical_anchor == MSO_ANCHOR.MIDDLE for shape in textboxes
    )

    snapshots = tmp_path / "mark-snapshots.pptx"
    pptx.render(CompiledDeck(compiled.expanding_steps()), snapshots)
    assert [
        [
            shape.text
            for shape in slide.shapes
            if shape.shape_type == MSO_SHAPE_TYPE.TEXT_BOX
        ]
        for slide in Presentation(snapshots).slides
    ] == [["first", "second"]] * 3


def test_animated_lines_and_mark_retain_identity_across_builds(compiler, tmp_path):
    from pptx import Presentation
    from pptx.enum.text import MSO_ANCHOR
    from pptx.oxml.ns import qn

    from deckkit import CompiledDeck
    from deckkit.animation import Animation, EffectKind, FallbackPolicy, SlideTimeline
    from deckkit.backends import pptx
    from deckkit.drawables import DrawableRectangle, DrawableText
    from deckkit.views import Slide, State

    class Listing(Slide):
        def timeline(self):
            return SlideTimeline.advance_through(
                State(step=0), State(step=1), State(step=2)
            )

        def body(self, context):
            step = context.state["step"]
            lines = (
                [CodeLine("added", marks=(CodeMark("highlight", "highlight"),))]
                if step >= 1
                else []
            ) + [
                CodeLine(
                    "\tvalue" if step >= 1 else "value",
                    key="value",
                    marks=(CodeMark("highlight", "value"),),
                ),
                CodeLine("unchanged"),
            ]
            if step >= 2:
                lines.insert(1, CodeLine("another"))
            return CodeBlock(
                Code(lines[0], *lines[1:], animate_lines=True).animation(
                    Animation.smooth(fallback=FallbackPolicy.CROSSFADE)
                )
            ).frame(width=pt(300))

    compiled = compiler.compile_slide(Listing())
    for build in compiled.animation.builds:
        moves = [effect for effect in build.effects if effect.kind is EffectKind.MOVE]
        assert any(
            isinstance(effect.after.drawable, DrawableText)
            and effect.after.drawable.text == "unchanged"
            for effect in moves
        )
        line = next(
            effect
            for effect in moves
            if isinstance(effect.after.drawable, DrawableText)
            and effect.after.drawable.text == "value"
        )
        assert line.after.bounds.y > line.before.bounds.y
        assert (line.after.bounds.x > line.before.bounds.x) == (
            build is compiled.animation.builds[0]
        )
        assert any(
            isinstance(effect.after.drawable, DrawableRectangle)
            and effect.after.bounds.width == pt(300)
            for effect in moves
        )

    path = tmp_path / "animated-code.pptx"
    pptx.render(CompiledDeck((compiled,)), path)
    slide = Presentation(path).slides[0]
    value = next(
        shape
        for shape in slide.shapes
        if shape.has_text_frame and shape.text == "value"
    )
    assert value.text_frame.vertical_anchor == MSO_ANCHOR.MIDDLE
    paths = [
        element.get("path")
        for element in slide.element.xpath(".//p:animMotion")
        if element.find(".//" + qn("p:spTgt")).get("spid") == str(value.shape_id)
    ]
    first, second = [path.split() for path in paths]
    assert first[4:6] == second[1:3]


def test_conditional_overlay_animates_only_decoration(compiler, tmp_path):
    from pptx import Presentation
    from pptx.oxml.ns import qn

    from deckkit import CompiledDeck
    from deckkit.animation import Animation, EffectKind, FallbackPolicy, SlideTimeline
    from deckkit.backends import pptx
    from deckkit.views import Slide, Text

    class Listing(Slide):
        def timeline(self):
            return SlideTimeline.steps(3)

        def body(self, context):
            listing = Code(
                *(CodeLine(f"x{n} = {n}", key=f"line-{n}") for n in range(3)),
                language="python",
                animate_lines=True,
            ).animation(Animation.smooth(fallback=FallbackPolicy.CROSSFADE))
            return listing.overlay(Text("!")) if context.state["step"] == 1 else listing

    compiled = compiler.compile_slide(Listing())
    assert [
        [effect.kind for effect in build.effects] for build in compiled.animation.builds
    ] == [
        [EffectKind.INSERT],
        [EffectKind.REMOVE],
    ]

    path = tmp_path / "conditional-overlay.pptx"
    pptx.render(CompiledDeck((compiled,)), path)
    slide = Presentation(path).slides[0]
    textboxes = {
        str(shape.shape_id): shape.text
        for shape in slide.shapes
        if shape.has_text_frame
    }
    assert list(textboxes.values()) == ["x0 = 0", "x1 = 1", "x2 = 2", "!"]
    assert [
        (
            preset.get("presetClass"),
            textboxes[preset.find(".//" + qn("p:spTgt")).get("spid")],
        )
        for preset in slide.element.xpath(".//p:cTn[@presetClass]")
    ] == [("entr", "!"), ("exit", "!")]


def test_nested_decorations_preserve_scoped_lines_and_their_motion(compiler):
    from deckkit.animation import Animation, EffectKind, FallbackPolicy, SlideTimeline
    from deckkit.drawables import DrawableText
    from deckkit.views import HStack, Slide, Text

    class Listings(Slide):
        def timeline(self):
            return SlideTimeline.steps(2)

        def body(self, context):
            def listing(label):
                return Code(CodeLine(label, key="line"), animate_lines=True)

            first = listing("first").background(Text("background"))
            if context.state["step"]:
                first = first.overlay(Text("overlay"))
                second = Code(
                    CodeLine("inserted", key="inserted"),
                    CodeLine("second", key="line"),
                    animate_lines=True,
                ).background(Text("new background"))
            else:
                second = listing("second")
            return HStack(first, second, alignment="top").animation(
                Animation.smooth(fallback=FallbackPolicy.CROSSFADE)
            )

    compiled = compiler.compile_slide(Listings())
    before, after = (
        {
            node.text: node.identity
            for node in state.drawable.walk()
            if isinstance(node, DrawableText)
        }
        for state in compiled.states
    )
    assert before["first"] != before["second"]
    for text in ("first", "second", "background"):
        assert before[text] == after[text]
    assert {
        (effect.kind, effect.after.drawable.text)
        for effect in compiled.animation.builds[0].effects
    } == {
        (EffectKind.INSERT, "overlay"),
        (EffectKind.INSERT, "inserted"),
        (EffectKind.INSERT, "new background"),
        (EffectKind.MOVE, "second"),
    }


def test_pygments_highlighting_produces_manual_code_model():
    source = 'def greet(name):\n\treturn f"Hi, {name}"\n'
    code = Code.from_source(source, language="python")

    assert code.language == "python"
    assert (
        "\n".join("".join(span.text for span in line.spans) for line in code.lines)
        == source
    )
    assert [(span.text, span.token) for span in code.lines[0].spans] == [
        ("def", "keyword"),
        (" ", "text.whitespace"),
        ("greet", "name.function"),
        ("(", "punctuation"),
        ("name", "name"),
        (")", "punctuation"),
        (":", "punctuation"),
    ]
    assert code.lines[-1].spans == (CodeSpan(""),)


def test_pygments_scopes_resolve_through_theme(compiler):
    compiled = compiler.compile_view(
        Code.from_source('message = "hello"', language="python")
    )
    expanded = next(
        node for node in compiled.expanded_tree.walk() if isinstance(node, ExpandedText)
    )
    assert any(
        span.color == "#745137" and "hello" in span.text
        for span in expanded.styled_lines[0].spans
    )


def test_code_highlight_accepts_custom_highlighter():
    class Highlighter:
        def highlight(self, source: str, language: str) -> tuple[CodeLine, ...]:
            assert (source, language) == ("SELECT 1", "query")
            return (CodeLine(CodeSpan("SELECT", token="verb"), " 1"),)

    code = Code.from_source("SELECT 1", language="query", highlighter=Highlighter())
    assert code.lines[0].spans[0].token == "verb"


def test_pygments_highlighter_rejects_unknown_language():
    with pytest.raises(ValueError, match="Unknown code language"):
        PygmentsHighlighter().highlight("source", "definitely-not-a-language")


@pytest.mark.parametrize("scope", ["", ".keyword", "keyword.", "two..dots", " space"])
def test_code_rejects_invalid_scopes(scope):
    with pytest.raises(ValueError, match="scope"):
        CodeSpan("value", token=scope)


def test_document_indexes_normalized_source_once():
    from deckkit.views import CodeDocument, CodeSelection

    doc = CodeDocument.from_text("return x\r\n", language="python")
    listing = Code(doc)
    assert listing.source is doc.source
    assert listing.text == Code("return x\r").text == "return x\n"
    assert listing.source.resolve(CodeSelection.token("keyword")).ranges[0].end == 6


def test_highlighter_cannot_change_source():
    class Broken:
        def highlight(self, source, language):
            return (CodeLine("different"),)

    with pytest.raises(ValueError, match="preserve source"):
        Code.from_source("original", language="custom", highlighter=Broken())

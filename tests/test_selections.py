import pytest
from test_text_ranges import expanded_texts, measured_anchor

from deckkit.themes import SpanStyle
from deckkit.views import (
    Code,
    CodeLine,
    CodeSelection,
    CodeSpan,
    Text,
    TextBoundary,
    TextLine,
    TextRange,
    TextSelection,
)


def test_source_selections(compiler):
    text = Text(
        TextLine("abc", TextBoundary("a"), "def", TextBoundary("b")),
        TextLine(""),
        TextLine("ghi"),
    )
    assert text.source.resolve(TextSelection.between("a", "b")).ranges == (
        TextRange(3, 6),
    )
    assert text.source.resolve(TextSelection.lines(2, 3)).ranges == (TextRange(7, 11),)
    assert (
        measured_anchor(compiler, text.anchor("focus", TextSelection.lines(2)))[
            0
        ].height.points
        > 0
    )
    with pytest.raises(ValueError, match="boundary"):
        text.source.resolve(TextSelection.between("a", "missing"))


@pytest.mark.parametrize("animated", [True, False])
def test_disjoint_selections_follow_code_keys_and_scopes(compiler, animated):
    listing = Code(
        CodeLine(
            CodeSpan("x", "name"), " + ", CodeSpan("x", "name.variable"), key="sum"
        ),
        CodeLine("x", key="result"),
        animate_lines=animated,
    )
    names = CodeSelection.token("name")
    assert listing.source.resolve(names).ranges == (TextRange(0, 1), TextRange(4, 5))
    assert listing.source.resolve(CodeSelection.within("result", "x")).ranges == (
        TextRange(6, 7),
    )
    assert listing.source.resolve(TextSelection.literal("x", occurrence="all")).ranges[
        -1
    ] == TextRange(6, 7)
    boxes = [
        measured_anchor(compiler, listing.anchor("focus", sel))[0]
        for sel in (names, CodeSelection.line("sum"))
    ]
    assert boxes[0] == boxes[1]
    lines = expanded_texts(compiler, listing.highlight(names))
    assert [s.background is not None for s in lines[0].styled_lines[0].spans] == [
        True,
        False,
        True,
    ]


def test_indentation_highlight_does_not_change_type_in_steps(compiler):
    from deckkit.animation import EffectKind, SlideTimeline
    from deckkit.views import Slide

    class Demo(Slide):
        def timeline(self):
            return SlideTimeline.steps(2)

        def body(self, context):
            return listing.type_in().hidden(when=context.state["step"] == 0)

    code = Code("\tx\ty", animate_lines=True)
    for listing, first in (
        (code, 2),
        (code.highlight(TextSelection.literal("\t", occurrence=1)), 1),
        (code.highlight("x"), 2),
    ):
        effects = compiler.compile_slide(Demo()).animation.builds[0].effects
        timings = [
            effect.animation.delay
            for effect in effects
            if effect.kind == EffectKind.INSERT and effect.local_slot
        ]
        assert timings == pytest.approx([i * 0.055 for i in range(first, 5)])


def test_color_boundaries_do_not_change_shaping_or_wrap(compiler):
    from deckkit import Compiler
    from deckkit.drawables import DrawableRichText, DrawableText
    from deckkit.themes import AccentColor, ClarityTheme
    from deckkit.units import pt

    compiler = Compiler(ClarityTheme())
    text = Text("To go").font(size=pt(40))

    def geometry(view):
        draw = compiler.compile_view(view.frame(width=pt(91.08))).drawable
        node = next(
            n for n in draw.walk() if isinstance(n, (DrawableText, DrawableRichText))
        )
        return node.metadata.text_source.geometry

    original = geometry(text)
    assert len(original.measured.lines) == 1
    for view in (
        text.highlight("T"),
        text.style(
            TextSelection.literal("o", occurrence=1), SpanStyle(foreground=AccentColor)
        ),
    ):
        styled = geometry(view)
        assert styled.measured.width == original.measured.width
        assert [styled.caret(i) for i in range(6)] == [
            original.caret(i) for i in range(6)
        ]


def test_span_style_overrides_never_reset_unrelated_properties():
    from deckkit.themes import AccentColor, MutedColor, SpanStyle

    style = SpanStyle(foreground=AccentColor, italic=True, weight="bold")
    assert style.overlay(SpanStyle(foreground=MutedColor, italic=False)) == SpanStyle(
        foreground=MutedColor, italic=False, weight="bold"
    )
    assert Code("a").style("a", style).text == "a"


def test_padded_containers_forward_content_anchors(compiler):
    from deckkit.drawables import DrawableText
    from deckkit.views.semantic import Card, CodeBlock

    for view in (
        Card(Text("result").anchor("focus", "result")),
        CodeBlock(Code("result").anchor("focus", "result")),
    ):
        bounds, nodes = measured_anchor(compiler, view)
        text = next(n for n in nodes if isinstance(n, DrawableText))
        assert bounds.x == text.content_bounds.x
        assert bounds.y == text.content_bounds.y
        assert bounds.width.points == pytest.approx(text.metrics.width.points)


def test_inline_rules_follow_wrapped_fragments(compiler):
    from deckkit.drawables import DrawableRectangle
    from deckkit.themes import AccentColor
    from deckkit.units import pt
    from deckkit.views import Strikethrough, Underline

    view = (
        Text("alpha elephant")
        .font(size=pt(20))
        .decorate("alpha elephant", Underline(AccentColor))
        .decorate("elephant", Strikethrough(AccentColor))
    )
    nodes = list(compiler.compile_view(view.frame(width=pt(85))).drawable.walk())
    a, b, c = [n.bounds for n in nodes if isinstance(n, DrawableRectangle)]
    assert a.y < c.y < b.y and b.width == c.width


@pytest.mark.parametrize("factory", [Text, Code, lambda s: Code(s, animate_lines=True)])
def test_box_decorations_use_selected_bounds_and_forward_anchors(compiler, factory):
    from deckkit.drawables import DrawableRectangle
    from deckkit.themes import AccentColor
    from deckkit.views import LineBand, Outline, Rectangle

    content = (
        factory("whole line\nend")
        .decorate(TextSelection.lines(2), LineBand(fill=AccentColor))
        .decorate("end", Outline(), key="focus")
        .decorate("whole", Rectangle(fill=AccentColor))
    )
    bounds, nodes = measured_anchor(compiler, content)
    band, outline, custom, *_ = [
        n.bounds for n in nodes if isinstance(n, DrawableRectangle)
    ]
    assert band.width > outline.width
    assert outline.width.points == pytest.approx(bounds.width.points)
    assert custom.y < outline.y
    assert band.y == outline.y


def test_box_decorations_stay_outside_the_typing_slot(compiler):
    from deckkit.animation import EffectKind, SlideTimeline
    from deckkit.views import LineBand, Slide

    class Demo(Slide):
        def timeline(self):
            return SlideTimeline.steps(2)

        def body(self, context):
            return (
                Text("abcd")
                .decorate("bc", LineBand())
                .type_in()
                .hidden(when=context.state["step"] == 0)
            )

    effects = compiler.compile_slide(Demo()).animation.builds[0].effects
    assert sum(bool(e.local_slot) and e.kind == EffectKind.INSERT for e in effects) == 4


def test_query_and_source_resolve_share_grapheme_validation():
    source = Text("e\u0301x").source
    for selection in (TextSelection.range(0, 1), TextSelection.literal("e")):
        with pytest.raises(ValueError, match="grapheme"):
            selection.resolve(source)
        with pytest.raises(ValueError, match="grapheme"):
            source.resolve(selection)
    word = TextRange(0, 2)
    assert word.resolve(source) == source.resolve(word)


@pytest.mark.parametrize("factory", [Text, lambda s: Text(s, flow="verbatim"), Code])
def test_selection_offsets_follow_normalized_newlines(compiler, factory):
    text = factory("hi\r\nbye\r")
    assert text.source.text == "hi\nbye\n"
    assert text.source.resolve("hi\r\nbye").ranges == (TextRange(0, 6),)
    assert text.source.resolve(TextSelection.lines(1)).ranges == (TextRange(0, 2),)
    assert text.source.resolve("bye").ranges == (TextRange(3, 6),)
    assert text.source.resolve(TextSelection.lines(3)).lines == (3, 3)
    bounds, _ = measured_anchor(compiler, text.anchor("focus", TextSelection.lines(1)))
    assert bounds.width.points > 0


def test_overlapping_styles_preserve_declaration_order_across_lines():
    from deckkit.themes import Color
    from deckkit.views.text import _styled_lines

    first = SpanStyle(background=Color("#FF0000"), italic=True)
    second = SpanStyle(background=Color("#0000FF"))
    text = Text("ab\ncd").style(TextRange(1, 5), first).style(TextRange(0, 4), second)
    left, right = _styled_lines(text.lines, text._range_styles)
    assert [span.style for span in (*left.spans, *right.spans)] == [
        second,
        first.overlay(second),
        first.overlay(second),
        first,
    ]


def test_highlights_preserve_anchor_kerning_without_measurer_carets():
    from dataclasses import replace

    from deckkit import Compiler
    from deckkit.measurement import PillowMeasurer
    from deckkit.themes import ClarityTheme
    from deckkit.units import pt

    class NoCarets(PillowMeasurer):
        def measure(self, *args, **kwargs):
            return replace(super().measure(*args, **kwargs), carets=())

    compiler = Compiler(ClarityTheme(), measurer=NoCarets())
    view = Text("Tom").font(size=pt(100)).anchor("focus", "m")
    expected, _ = measured_anchor(compiler, view)
    marked, _ = measured_anchor(compiler, view.highlight("T"))
    assert marked.x.points == pytest.approx(expected.x.points)
    assert marked.width.points == pytest.approx(expected.width.points)


def test_selection_projection_uses_exclusive_ends_and_empty_rows():
    selected = Text("xx xx x").source.resolve(
        TextSelection.literal("x", occurrence="all")
    )
    assert selected.intersecting(1, 4) == (TextRange(1, 2), TextRange(3, 4))
    assert selected.intersecting(1, 1) == ()
    assert selected.project(1, 2, 1) is None
    assert selected.project(1, 1, 3).ranges == (TextRange(0, 1), TextRange(2, 3))


@pytest.mark.parametrize("lines", [(0, 1), (1, 999), (2, 1), (True, 1)])
def test_custom_queries_validate_logical_lines(lines):
    from deckkit.selection import ResolvedSelection

    class BadSelection(TextSelection):
        def select(self, source):
            return ResolvedSelection((), lines)

    with pytest.raises(ValueError, match="one-based lines"):
        BadSelection().resolve(Text("a\nb").source)


def test_custom_line_query_derives_canonical_ranges():
    from deckkit.selection import ResolvedSelection

    class LastLine(TextSelection):
        def select(self, source):
            n = len(source.starts)
            return ResolvedSelection((), lines=(n, n))

    for source in [Text("a\nb").source, Code("a\n").source]:
        assert source.resolve(LastLine()) == TextSelection.lines(2).resolve(source)


def test_token_selection_follows_the_style_that_owns_a_combining_character(compiler):
    listing = Code(
        CodeLine(
            CodeSpan("cafe", "name"),
            CodeSpan("\u0301", "error"),
            CodeSpan("()", "call"),
        )
    )
    assert listing.source.resolve(CodeSelection.token("name")).ranges == (
        TextRange(0, 5),
    )
    assert listing.source.resolve(CodeSelection.token("call")).ranges == (
        TextRange(5, 7),
    )
    assert not any(t == "error" for t, _ in listing.source.tokens)
    with pytest.raises(ValueError, match="grapheme"):
        listing.source.resolve(TextRange(0, 4))
    compiler.compile_view(listing.highlight(CodeSelection.token("name")))


def test_pygments_token_may_end_before_a_combining_mark(compiler):
    listing = Code("let cafe\u0301 = 1;", language="rust")
    compiler.compile_view(listing.highlight(CodeSelection.token("name")))
    assert listing.source.resolve(CodeSelection.token("name")).ranges[0] == TextRange(
        4, 9
    )


def test_positioned_indent_preserves_prefix_kerning_without_carets():
    from dataclasses import replace

    from deckkit import Compiler
    from deckkit.measurement import PillowMeasurer
    from deckkit.themes import ClarityTheme
    from deckkit.units import pt

    class NoCarets(PillowMeasurer):
        def measure(self, text, *args, **kwargs):
            m = super().measure(text, *args, **kwargs)
            return replace(
                m,
                carets=(),
                width=m.width - pt(1) if text.startswith(" A") else m.width,
            )

    measurer = NoCarets()
    compiler = Compiler(ClarityTheme(), measurer=measurer)
    view = Code(" Ab", animate_lines=True).anchor("focus", "A")
    bounds, nodes = measured_anchor(compiler, view)
    source = next(n.metadata.text_source for n in nodes if n.metadata.text_source)
    geometry = source.geometry
    run = geometry.measured.lines[0].runs[0]
    assert run.text == "Ab"
    assert geometry.caret(2).x.points == pytest.approx(bounds.width.points)
    assert run.sliced(0, 1, measurer).width.points == pytest.approx(bounds.width.points)


def test_collapsed_space_keeps_first_source_offset_across_typography_boundaries(
    compiler,
):
    from deckkit.themes import CodeFont

    label = Text("a  b").anchor("focus", TextRange(1, 2))
    styled = label.style(TextRange(2, 3), SpanStyle(face=CodeFont))
    assert measured_anchor(compiler, label)[0] == measured_anchor(compiler, styled)[0]


def test_wrapped_space_anchor_survives_minimum_width_probes(compiler):
    from deckkit.units import pt
    from deckkit.views import Grid, GridRow

    label = Text("left right").anchor("focus", " ").key("label")

    def anchor(view):
        return (
            compiler.compile_view(view, inspect=True)
            .layout.find(key="label")
            .anchors["focus"]
            .bounds
        )

    assert anchor(Grid(GridRow(label))).width > pt(0)
    wrapped = anchor(label.frame(width=pt(65)))
    assert wrapped.width == pt(0) and wrapped.x > pt(0) and wrapped.y == pt(0)


def test_no_carets_shrinking_prefixes_keep_paint_widths_nonnegative():
    from dataclasses import replace

    from deckkit import Compiler
    from deckkit.measurement import PillowMeasurer
    from deckkit.themes import ClarityTheme
    from deckkit.units import pt

    calls = []

    class Shrinking(PillowMeasurer):
        def measure(self, text, face, size, width, line_spacing, flow="wrapped"):
            calls.append((text, line_spacing))
            m = super().measure(text, face, size, width, line_spacing, flow)
            return replace(m, carets=(), width=pt({"a": 12, "ab": 9, "abc": 20}[text]))

    compiler = Compiler(ClarityTheme(), measurer=Shrinking())
    node = compiler.compile_view(Text("abc").highlight("b")).drawable
    source = next(n.metadata.text_source for n in node.walk() if n.metadata.text_source)
    row = source.measured.lines[0]
    assert all(run.width >= pt(0) for run in row.runs)
    assert sum((run.width for run in row.runs), pt(0)) == pt(20)
    assert len(calls) == 3
    assert len({spacing for _, spacing in calls}) == 1


def test_carets_on_collapsed_spaces_respect_hard_breaks(compiler):
    node = compiler.compile_view(Text("A   \n   \n\n")).drawable
    geometry = next(
        n.metadata.text_source.geometry for n in node.walk() if n.metadata.text_source
    )
    assert [geometry.caret(i).y for i in range(11)] == [
        geometry.edges[row] for row in (0, 0, 0, 0, 0, 1, 1, 1, 1, 2, 3)
    ]


@pytest.mark.parametrize("factory", [Text, Code])
def test_padded_highlight_tracks_selection_without_larger_anchor(compiler, factory):
    from deckkit.drawables import DrawableRectangle
    from deckkit.units import pt
    from deckkit.views import Highlight

    view = factory("whole line").decorate("line", Highlight(padding=pt(2)), key="focus")
    bounds, nodes = measured_anchor(compiler, view)
    assert next(
        d.bounds for d in nodes if isinstance(d, DrawableRectangle)
    ) == bounds.expanded(pt(2))

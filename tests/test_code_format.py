import pytest

from deckkit._line_breaks import BreakPoint, Breaks, RowMetrics, plan_rows
from deckkit.units import matches, pt


def monospace(a, b):
    return RowMetrics(pt(b - a), lambda at: pt(at - a))


def wrap(width, *breaks):
    return [
        (r.start, r.end, r.indent.points)
        for r in plan_rows(0, 12, breaks, pt(width), monospace, pt(1))
    ]


def test_choose_late_breaks_and_measure_indent_from_earlier_rows():
    breaks = [BreakPoint(4, 0, 2), BreakPoint(8, 6)]
    assert wrap(12, *breaks) == [(0, 12, 0)]
    assert wrap(8, *breaks) == [(0, 4, 0), (4, 8, 2), (8, 12, 4)]
    assert wrap(7, *breaks) == [(0, 4, 0), (4, 8, 2), (8, 12, 4)]


def test_group_breaks_together_only_when_one_is_needed():
    breaks = [BreakPoint(4, 0, 2, 1), BreakPoint(8, 0, 2, 1)]
    assert wrap(12, *breaks) == [(0, 12, 0)]
    assert wrap(10, *breaks) == [(0, 4, 0), (4, 8, 2), (8, 12, 2)]


def test_overflow_is_preserved_for_indivisible_chunks():
    assert wrap(1, BreakPoint(6, 0)) == [(0, 6, 0), (6, 12, 0)]


def test_later_break_wins_when_two_rows_fit():
    assert wrap(9, BreakPoint(4, 0), BreakPoint(8, 0)) == [(0, 8, 0), (8, 12, 0)]


def test_mixing_independent_and_grouped_breaks():
    assert wrap(
        8, BreakPoint(3, 0, group=1), BreakPoint(6, 0), BreakPoint(9, 0, group=1)
    ) == [(0, 6, 0), (6, 12, 0)]
    assert wrap(
        5, BreakPoint(3, 0, group=1), BreakPoint(6, 0), BreakPoint(9, 0, group=1)
    ) == [(0, 3, 0), (3, 6, 0), (6, 9, 0), (9, 12, 0)]


def test_measured_rows_preserve_authored_source_and_tab_positions(compiler):
    from deckkit.drawables import DrawableRichText, DrawableText
    from deckkit.views import Text

    source = "a\tword\tb"
    view = (
        Text(source, flow="verbatim")
        ._with_breaks(Breaks((BreakPoint(2, 1),)))
        .frame(width=pt(90))
    )
    scene = compiler.compile_view(view)
    node = next(
        n
        for n in scene.drawable.walk()
        if isinstance(n, (DrawableRichText, DrawableText))
    )
    measured = node.metadata.text_source.geometry.measured
    assert measured.logical_line_starts == (0, 2)
    assert [line.logical_start for line in measured.lines] == [0, None]
    from dataclasses import replace

    prefix = replace(measured, lines=measured.lines[:1])
    assert prefix.logical_line_starts == (0, 1)
    assert tuple(line.source_offsets for line in measured.lines) == (
        (1, 2, 2, 2),
        (3, 4, 5, 6, 7, 7, 7, 7, 8),
    )
    assert measured.lines[1].runs[0].x > pt(0)


def test_export_preserves_indentation_without_synthetic_source_spaces(
    compiler, tmp_path
):
    from xml.etree import ElementTree as ET

    from deckkit import CompiledDeck
    from deckkit.backends import pptx, svg
    from deckkit.views import Text

    Presentation = pytest.importorskip("pptx").Presentation
    source = "prefix(arguments)"
    content = (
        Text(source, flow="verbatim")
        ._with_breaks(Breaks((BreakPoint(7, 0, 2),)))
        .frame(width=pt(100))
    )
    compiled = compiler.compile_view(content)
    rows = [
        n
        for n in ET.fromstring(svg.render(compiled.drawable)).iter()
        if n.tag.endswith("}text")
    ]
    assert [n.text for n in rows] == ["prefix(", "arguments)"]
    indent = float(rows[1].get("x")) - float(rows[0].get("x"))
    assert indent > 0
    path = tmp_path / "call.pptx"
    pptx.render(CompiledDeck.from_views(compiled), path)
    shapes = Presentation(path).slides[0].shapes
    assert [s.text for s in shapes] == ["prefix(", "arguments)"]
    assert int(shapes[1].element.xpath(".//a:pPr")[0].get("marL")) == round(
        indent * 12700
    )


def test_code_breaks_resolve_against_original_selection_offsets(compiler):
    from deckkit.views import Code, TextSelection

    source = "call(first, second)"
    listing = (
        Code(source)
        .soft_breaks("second", align_after="(")
        .anchor("arg", "second")
        .anchor("first", "first")
        .anchor("line", TextSelection.lines(1))
    )
    assert listing.text == source

    def positions(width):
        layout = compiler.compile_view(
            listing.key("listing").frame(width=pt(width)), inspect=True
        ).layout
        return layout.find(key="listing").anchors

    wide, narrow = positions(600), positions(130)
    assert wide["first"].bounds.y == wide["arg"].bounds.y
    assert narrow["arg"].bounds.y > narrow["first"].bounds.y
    assert narrow["arg"].bounds.x == narrow["first"].bounds.x
    assert narrow["line"].bounds.height == wide["line"].bounds.height * 2


def test_breaks_validate_positions_and_anchors():
    from deckkit.views import Code, TextRange

    source = Code("f(hello, world)")
    with pytest.raises(ValueError, match="Indent"):
        source.soft_breaks("world", indent=-1)
    with pytest.raises(ValueError, match="Alignment"):
        source.soft_breaks("hello", align_after="world")
    with pytest.raises(ValueError, match="within a line"):
        source.soft_breaks("f")
    with pytest.raises(ValueError, match="Duplicate"):
        source.soft_breaks("world").soft_breaks("world")
    with pytest.raises(ValueError, match="grapheme"):
        Code("f(he\u0301llo)").soft_breaks(TextRange(4, 6))


def test_repeated_selections_group_independently_per_logical_line(compiler):
    from deckkit.views import Code, TextSelection

    source = "call(left, right, tail)\nf(left, right, tail)"
    listing = (
        Code(source, animate_lines=True)
        .soft_breaks(
            TextSelection.literal("right", occurrence="all"),
            TextSelection.literal("tail", occurrence="all"),
            align_after=TextSelection.literal("(", occurrence="all"),
            grouped=True,
        )
        .anchor("one", TextSelection.lines(1))
        .anchor("two", TextSelection.lines(2))
    )
    layout = compiler.compile_view(
        listing.key("code").frame(width=pt(135)), inspect=True
    ).layout
    anchors = layout.find(key="code").anchors
    assert anchors["one"].bounds.height == anchors["two"].bounds.height
    assert (
        anchors["two"].bounds.y
        == anchors["one"].bounds.y + anchors["one"].bounds.height
    )
    assert listing.text == source


def test_animated_reflow_with_indent_preserves_token_selection_and_line_band(compiler):
    from deckkit.views import Code, CodeLine, CodeSelection, CodeSpan, TextSelection

    source = Code(
        CodeLine("start"),
        CodeLine(
            "    f(",
            CodeSpan("one", token="arg"),
            ", ",
            CodeSpan("another", token="arg"),
            ")",
            key="call",
        ),
        animate_lines=True,
    )
    listing = (
        source.soft_breaks("another", align_after="(")
        .anchor("old", "one")
        .anchor("new", CodeSelection.within("call", "another"))
        .highlight(TextSelection.lines(2), key="band")
    )
    layout = compiler.compile_view(
        listing.key("source").frame(width=pt(150)), inspect=True
    ).layout
    bounds = {k: a.bounds for k, a in layout.find(key="source").anchors.items()}
    assert bounds["new"].x == bounds["old"].x
    assert bounds["new"].y == bounds["old"].y + bounds["old"].height
    assert matches(bounds["band"].height, bounds["old"].height * 2)


def test_align_after_uses_caret_in_context_even_with_kerning(compiler):
    from deckkit.views import Code

    code = (
        Code("AVery, second")
        .soft_breaks("second", align_after="A")
        .anchor("V", "V")
        .anchor("second", "second")
    )
    layout = compiler.compile_view(
        code.key("code").frame(width=pt(130)), inspect=True
    ).layout
    anchors = layout.find(key="code").anchors
    assert anchors["V"].bounds.y < anchors["second"].bounds.y
    assert matches(anchors["V"].bounds.x, anchors["second"].bounds.x)


def test_roundoff_cannot_trigger_an_extra_row():
    assert (
        len(wrap(6 - 1e-14, BreakPoint(4, 0), BreakPoint(6, 0), BreakPoint(8, 0))) == 2
    )


def test_lengths_can_shrink_when_contextual_glyphs_join():
    # Some scripts can shape a pair more narrowly than its first character.
    def measure(a, b, at):
        return pt({(0, 3): 20, (0, 1): 16, (1, 2): 23, (1, 3): 13}.get((a, at), 22))

    rows = plan_rows(
        0,
        3,
        [BreakPoint(1, 0), BreakPoint(2, 0)],
        pt(18),
        lambda a, b: RowMetrics(
            measure(a, b, b), lambda at: pt(0) if a == at else measure(a, b, at)
        ),
        pt(1),
    )
    assert [r.end for r in rows] == [1, 3]


def test_dense_interleaved_groups_do_not_require_exhaustive_search():
    count = 20
    points = [BreakPoint(i + 1, 0, group=i % count) for i in range(count * 2)]
    rows = plan_rows(0, 41, points, pt(21), monospace, pt(1))
    assert len(rows) == 3
    assert rows[1].end - rows[0].end == count


def test_font_fitting_can_choose_a_bigger_font_on_two_rows(compiler):
    from deckkit.views import Code, FontSizeRange

    def fit(height):
        call = Code("call(first, second)").soft_breaks("second", align_after="(")
        view = (
            call.fit_font(FontSizeRange(pt(8), pt(20)))
            .key("call")
            .frame(width=pt(150), height=pt(height))
        )
        return (
            compiler.compile_view(view, inspect=True, trace=True)
            .layout.find(key="call")
            .fit.selected_size
        )

    assert fit(80) == pt(20)
    assert fit(33) < fit(80)


@pytest.mark.parametrize("width", [500, 130])
def test_reindenting_a_reflowed_line_stays_a_native_motion(compiler, tmp_path, width):
    from deckkit import CompiledDeck
    from deckkit.animation import Animation, EffectKind, SlideTimeline, TimelineStep
    from deckkit.backends import pptx
    from deckkit.views import Code, CodeLine, Slide, State

    class Demo(Slide):
        def timeline(self):
            return SlideTimeline(
                State(indented=False), (TimelineStep(State(indented=True)),)
            )

        def body(self, context):
            indent = "    " if context.state["indented"] else ""
            return (
                Code(CodeLine(indent + "f(hello, world)", key="v"), animate_lines=True)
                .soft_breaks("world", align_after="(")
                .animation(Animation.smooth())
                .frame(width=pt(width))
            )

    slide = compiler.compile_slide(Demo())
    effects = slide.animation.builds[0].effects
    assert effects and all(e.kind is EffectKind.MOVE for e in effects)
    dest = tmp_path / "indent.pptx"
    pptx.render(CompiledDeck((slide,)), dest)
    assert (
        pytest.importorskip("pptx")
        .Presentation(dest)
        .slides[0]
        .element.xpath(".//p:animMotion")
    )


@pytest.mark.parametrize("word", ["hello", "héllo", "he\u0301llo"])
def test_no_break_preserves_original_empty_span_metrics(compiler, word):
    from deckkit.fonts import Font
    from deckkit.themes import SpanStyle, Typography
    from deckkit.views import Code, CodeLine, CodeSpan

    listing = Code(
        CodeLine(
            CodeSpan(
                "", style=SpanStyle(font=Typography(Font("Source Sans 3"), pt(60)))
            ),
            f"f({word}, world)",
        )
    ).anchor("a", "world")

    def measured(code):
        return (
            compiler.compile_view(code.key("code").frame(width=pt(500)), inspect=True)
            .layout.find(key="code")
            .anchors["a"]
            .bounds
        )

    assert measured(listing).height >= pt(60)
    assert measured(listing) == measured(listing.soft_breaks("world", align_after="("))


def test_indentation_uses_the_same_typeface_in_animated_and_static_listings(compiler):
    from deckkit.fonts import Font
    from deckkit.themes import SpanStyle, Typography
    from deckkit.views import Code, CodeLine, CodeSpan

    def shift(animated):
        line = CodeLine(
            "  ",
            CodeSpan(
                "f(hello, world)",
                style=SpanStyle(font=Typography(Font("Source Sans 3"), pt(40))),
            ),
        )
        view = (
            Code(line, animate_lines=animated)
            .soft_breaks("world", indent=2)
            .anchor("start", "f")
            .anchor("arg", "world")
            .key("source")
            .frame(width=pt(215))
        )
        anchors = (
            compiler.compile_view(view, inspect=True).layout.find(key="source").anchors
        )
        return anchors["arg"].bounds.x - anchors["start"].bounds.x

    assert matches(shift(True), shift(False))


def test_unavoidable_suffix_overflow_does_not_force_all_group_subsets():
    count = 16
    points = [BreakPoint(i + 1, 0, group=i % count) for i in range(count * 2)]
    calls = 0

    def measure(a, b):
        nonlocal calls
        calls += 1
        assert calls < 5000
        return monospace(a, b)

    rows = plan_rows(0, 4 * count, points, pt(count + 1), measure, pt(1))
    assert len(rows) == 3 and rows[-1].start == count * 2


@pytest.mark.parametrize("animate_lines", [True, False])
@pytest.mark.parametrize("wrap", [True, False])
def test_unicode_equivalents_keep_the_same_tab_stops_and_positions(
    compiler, animate_lines, wrap
):
    from deckkit.views import Code

    def position(word):
        listing = Code("  " + word + "a\tb", animate_lines=animate_lines).anchor(
            "last", "b"
        )
        if wrap:
            listing = listing.soft_breaks("a", indent=0)
        scene = compiler.compile_view(
            listing.key("listing").frame(width=pt(100 if wrap else 400)), inspect=True
        )
        return scene.layout.find(key="listing").anchors["last"].bounds

    assert position("é") == position("e\u0301")


def test_grapheme_tabs_retain_codepoint_offsets_through_expansion():
    from deckkit._characters import expand_tabs, logical_columns

    text = "e\u0301\tb"
    assert expand_tabs(text) == ("e\u0301   b", (1, 2, 3, 3, 3, 4), 5)
    assert logical_columns("👨‍👩‍👧‍👦\t")[-1] == 4
    assert expand_tabs(text, initial=2, offset=5) == ("e\u0301 b", (6, 7, 8, 9), 5)


@pytest.mark.parametrize("animate_lines", [True, False])
def test_pptx_keeps_grapheme_tabs_in_editable_code(tmp_path, animate_lines):
    from deckkit import CompiledDeck, Compiler
    from deckkit.backends import pptx
    from deckkit.themes import ClarityTheme
    from deckkit.views import Code

    presentation = pytest.importorskip("pptx").Presentation
    view = Code("é\tb\ne\u0301\tb", animate_lines=animate_lines)
    compiled = Compiler(ClarityTheme()).compile_view(view)
    path = tmp_path / "tabs.pptx"
    pptx.render(CompiledDeck.from_views(compiled), path)
    rows = [
        row
        for shape in presentation(path).slides[0].shapes
        if shape.has_text_frame
        for row in shape.text.splitlines()
    ]
    assert rows == ["é   b", "e\u0301   b"]


@pytest.mark.parametrize("paint_indent", [False, True])
def test_large_indent_shapes_the_first_row_before_animated_continuations(
    compiler, paint_indent
):
    from dataclasses import replace

    from deckkit.themes import CodeTextStyle, SpanStyle
    from deckkit.views import Code, TextRange

    font = compiler.environment[CodeTextStyle]

    def geometry(animate):
        code = Code("  f(hello, world)\nend", animate_lines=animate).style(
            TextRange(0, 2), SpanStyle(font=replace(font, size=pt(44)))
        )
        if paint_indent:
            code = code.highlight(TextRange(0, 2))
        listing = (
            code.soft_breaks("world", align_after="(")
            .anchor("arg", "world")
            .anchor("last", "end")
            .anchor("start", "f")
            .key("listing")
        )
        anchors = (
            compiler.compile_view(listing.frame(width=pt(140)), inspect=True)
            .layout.find(key="listing")
            .anchors
        )
        assert anchors["arg"].bounds.y > anchors["start"].bounds.y
        return tuple(anchors[k].bounds for k in ("arg", "last", "start"))

    assert geometry(True) == geometry(False)


@pytest.mark.parametrize(
    "source,highlight",
    [("x", None), ("b", None), ("e", None), ("f(hello, world)", ")")],
)
def test_subtraction_roundoff_cannot_turn_reindentation_into_a_content_change(
    compiler, source, highlight
):
    from deckkit.animation import Animation, EffectKind, SlideTimeline
    from deckkit.views import Code, Slide

    class Demo(Slide):
        def timeline(self):
            return SlideTimeline.steps(2)

        def body(self, context):
            listing = Code(
                ("    " if context.state["step"] else "") + source, animate_lines=True
            )
            if highlight:
                listing = listing.highlight(highlight)
            return listing.animation(Animation.smooth())

    (build,) = compiler.compile_slide(Demo()).animation.builds
    assert build.effects and all(e.kind == EffectKind.MOVE for e in build.effects)


def test_safe_code_breaks_do_not_shape_every_pair_of_hints(monkeypatch):
    from deckkit import Compiler, _font_metrics
    from deckkit.themes import ClarityTheme
    from deckkit.views import Code, TextSelection

    calls = []
    shape = _font_metrics._shape

    def count(text, font):
        calls.append(text)
        return shape(text, font)

    monkeypatch.setattr(_font_metrics, "_shape", count)
    count_words = 60
    expression = "f(" + ", ".join(f"x{i:03d}" for i in range(count_words)) + ")"
    code = (
        Code(expression)
        .soft_breaks(TextSelection.literal("x", occurrence="all"), align_after="(")
        .frame(width=pt(350))
    )
    drawing = Compiler(ClarityTheme()).compile_view(code).drawable
    source = next(
        n.metadata.text_source for n in drawing.walk() if n.metadata.text_source
    )
    assert (
        "".join(run.text for line in source.measured.lines for run in line.runs)
        == expression
    )
    assert 1 < len(source.measured.lines) < count_words
    assert len(calls) < count_words


def test_equivalent_continuations_do_not_queue_every_prefix(monkeypatch):
    from deckkit import _line_breaks

    schedule = _line_breaks.heappush
    pushed = []

    def observe(queue, plan):
        pushed.append(plan)
        schedule(queue, plan)

    monkeypatch.setattr(_line_breaks, "heappush", observe)
    n = 80
    rows = plan_rows(
        0, n, [BreakPoint(i, 0) for i in range(1, n)], pt(10), monospace, pt(1)
    )
    assert [row.end for row in rows] == list(range(10, n + 1, 10))
    assert len(pushed) < n * n // 4


def test_planner_discards_stale_prefixes_in_narrow_frames(monkeypatch):
    from deckkit import _line_breaks

    schedule = _line_breaks.heappush
    peak = 0

    def observe(queue, plan):
        nonlocal peak
        schedule(queue, plan)
        peak = max(peak, len(queue))

    monkeypatch.setattr(_line_breaks, "heappush", observe)
    n = 100
    rows = plan_rows(
        0, n, [BreakPoint(i, 0) for i in range(1, n)], pt(1), monospace, pt(1)
    )
    assert [row.end for row in rows] == list(range(1, n + 1))
    assert peak < 4 * n


def test_unsafe_code_break_recomputes_the_alignment_inside_a_kerned_pair():
    from deckkit import Compiler
    from deckkit.themes import ClarityTheme
    from deckkit.views import Text

    view = (
        Text("AValue End", flow="verbatim")
        .font(size=pt(20))
        ._with_breaks(Breaks((BreakPoint(1, 0, group=1), BreakPoint(7, 1, group=1))))
        .frame(width=pt(55))
    )
    drawing = Compiler(ClarityTheme()).compile_view(view).drawable
    rows = next(
        n.metadata.text_source.measured.lines
        for n in drawing.walk()
        if n.metadata.text_source
    )
    assert len(rows) == 3
    assert rows[-1].indent == rows[0].width
    assert rows[0].width.points == pytest.approx(10.88)


def test_safe_boundaries_can_still_change_the_shaping_script(make_font):
    from fontTools.feaLib.builder import addOpenTypeFeaturesFromString
    from fontTools.ttLib import TTFont

    from deckkit import Compiler
    from deckkit.fonts import FileFontResolver, Font
    from deckkit.themes import ClarityTheme
    from deckkit.views import Text

    request = Font("Script-dependent digits")
    path = make_font(request.family, extra_advances={"1": 600})
    with TTFont(path) as font:
        addOpenTypeFeaturesFromString(
            font,
            """languagesystem DFLT dflt;
            languagesystem latn dflt;
            feature kern {
                script DFLT; pos uni0031 uni0031 -20;
                script latn; pos uni0031 uni0031 -150;
            } kern;""",
        )
        font.save(path)
    compiler = Compiler(
        ClarityTheme(font=request), font_resolver=FileFontResolver({request: str(path)})
    )
    view = (
        Text("A11A", flow="verbatim")
        .font(size=pt(20))
        ._with_breaks(Breaks((BreakPoint(1, 0, group=1), BreakPoint(3, 2, group=1))))
        .frame(width=pt(24))
    )
    drawing = compiler.compile_view(view).drawable
    rows = next(
        n.metadata.text_source.measured.lines
        for n in drawing.walk()
        if n.metadata.text_source
    )
    # With the surrounding letters omitted HarfBuzz infers the default
    # script. Alignment must use the 580-unit advance, not Latin's 450.
    assert len(rows) == 3
    assert rows[-1].indent.points == pytest.approx(11.6)


def test_safe_widths_stop_at_the_first_nonfitting_fragment():
    count = 0

    def probe(a, b):
        nonlocal count
        count += 1
        return monospace(a, b)

    n = 300
    points = [BreakPoint(i, 0) for i in range(1, n)]
    plan = plan_rows(0, n, points, pt(1), probe, pt(1), monotone_widths=True)
    assert [r.end for r in plan] == list(range(1, n + 1))
    assert count <= 2 * n + 2


@pytest.mark.parametrize("width", range(1, 17))
def test_pruning_preserves_the_minimum_overflow_when_indents_or_groups_prevent_a_fit(
    width,
):
    points = [
        BreakPoint(2, 0, 2, 1),
        BreakPoint(5, 1, 1, 2),
        BreakPoint(7, 4, 0, 1),
        BreakPoint(9, 0, 2, 2),
        BreakPoint(11, 9),
    ]
    args = (0, 12, points, pt(width), monospace, pt(1))
    assert plan_rows(*args, monotone_widths=True) == plan_rows(*args)

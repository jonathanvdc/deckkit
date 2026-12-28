from dataclasses import replace

import pytest

from deckkit import CompiledDeck
from deckkit.annotations import Anchor, Annotated, Label
from deckkit.backends import pptx, svg
from deckkit.drawables import DrawableRectangle, DrawableText
from deckkit.expanded_views import ExpandedText
from deckkit.geometry import Bounds, RelativePoint
from deckkit.themes import (
    AccentColor,
    CodeTextStyle,
    Color,
    HighlightColor,
    MutedColor,
    SpanStyle,
    SurfaceColor,
    TextStyle,
)
from deckkit.units import pt
from deckkit.views import (
    Code,
    CodeEvolution,
    CodeLine,
    CodeMark,
    CodeSpan,
    Rectangle,
    Text,
    TextBoundary,
    TextLine,
    TextRange,
    TextSelection,
    TextSpan,
)


def measured_anchor(compiler, content, name="focus"):
    view = Annotated(
        content.key("source"),
        *(
            Label(
                Anchor.descendant("source", name, corner),
                Rectangle().frame(width=pt(1), height=pt(1)),
                alignment=RelativePoint.top_left,
            )
            for corner in (RelativePoint.top_left, RelativePoint.bottom_right)
        ),
    )
    nodes = tuple(compiler.compile_view(view).drawable.walk())
    a, b = [n.bounds for n in nodes if isinstance(n, DrawableRectangle)][-2:]
    return Bounds(a.x, a.y, b.x - a.x, b.y - a.y), nodes


def test_literal_across_spans_wraps_and_modifiers(compiler):
    content = (
        Text(TextLine("one ele", "phant", " end"))
        .font(size=pt(20))
        .anchor("focus", "elephant end")
        .frame(width=pt(85))
        .padding(pt(8))
    )
    bounds, nodes = measured_anchor(compiler, content)
    text = next(n for n in nodes if isinstance(n, DrawableText))
    assert text.metrics.lines == ("one", "elephant", "end")
    height = text.metrics.line_height
    assert bounds.x == text.content_bounds.x
    assert bounds.y == text.content_bounds.y + height
    assert bounds.width == text.metrics.width
    assert bounds.height.points == pytest.approx(2 * height.points)


def test_source_slice_in_a_shaped_run_does_not_change_layout(compiler):
    text = Text("v + v", flow="verbatim")
    selected = text.anchor("focus", TextSelection.literal("v", occurrence=2))
    bounds, nodes = measured_anchor(compiler, selected)
    original = next(
        n
        for n in compiler.compile_view(text).drawable.walk()
        if isinstance(n, DrawableText)
    )
    displayed = next(n for n in nodes if isinstance(n, DrawableText))
    assert original.metrics == displayed.metrics
    assert (
        bounds.x + bounds.width == displayed.content_bounds.x + original.metrics.width
    )
    assert 0 < bounds.width.points < original.metrics.width.points / 2
    assert bounds == measured_anchor(compiler, text.anchor("focus", TextRange(4, 5)))[0]


@pytest.mark.parametrize(
    "selection, occurrence, reason",
    [
        ("", None, "empty"),
        ("a", None, "Ambiguous"),
        ("a", 0, "one-based"),
        ("a", 3, "not found"),
        (TextRange(0, 9), None, "beyond"),
        ("e", None, "grapheme"),
    ],
)
def test_invalid_selection(selection, occurrence, reason):
    with pytest.raises(ValueError, match=reason):
        Text("aa e\u0301").anchor(
            "focus",
            TextSelection.literal(selection, occurrence=occurrence)
            if isinstance(selection, str)
            else selection,
        )


def test_line_and_range_anchors_share_names(compiler):
    text = Text("alpha")
    with pytest.raises(ValueError, match="Duplicate"):
        text.anchor("x", "alpha").anchor("x", TextSelection.lines(1))
    with pytest.raises(ValueError, match="Duplicate"):
        text.anchor("x", TextSelection.lines(1)).anchor("x", "alpha")
    with pytest.raises(ValueError, match="no rendered characters"):
        compiler.compile_view(Text(" alpha").anchor("space", " "))


@pytest.mark.parametrize("selection", ["result", "\t", "result\n\n  y", "x\tresult"])
def test_code_anchors_agree_across_animated_rows_and_indentation(compiler, selection):
    def measure(animated):
        code = Code(
            CodeLine(
                "\tx\t",
                CodeSpan("result", token="name"),
                marks=(CodeMark("highlight", "highlight"),),
            ),
            CodeLine(""),
            CodeLine("  y"),
            animate_lines=animated,
        )
        assert code.text == "\tx\tresult\n\n  y"
        listing = code.anchor(
            "mark:0", TextSelection.literal(selection, occurrence=1)
        ).type_in()
        return measured_anchor(compiler, listing.padding(pt(8)), "mark:0")[0]

    static, animated = measure(False), measure(True)
    for attr in ("x", "y", "width", "height"):
        assert getattr(animated, attr).points == pytest.approx(
            getattr(static, attr).points
        )
    assert static.width > pt(0)
    assert static.height > pt(0)


@pytest.mark.parametrize("axes", [None, "both"])
def test_code_evolution_anchor_follows_moved_row(compiler, axes):
    versions = CodeEvolution.from_text(
        {"before": "use(x)", "after": "if ok:\n    use(x)"}
    )

    def position(version):
        code = versions.at(version, focus=1, reserve=axes).anchor("focus", "x")
        bounds, nodes = measured_anchor(compiler, code)
        row = next(
            n for n in nodes if isinstance(n, DrawableText) and n.text == "use(x)"
        )
        assert (
            row.content_bounds.x
            < bounds.x
            < row.content_bounds.x + row.content_bounds.width
        )
        assert bounds.y == row.content_bounds.y
        return bounds

    first, last = position("before"), position("after")
    assert last.y > first.y
    assert last.x > first.x
    assert last.width.points == pytest.approx(first.width.points)


def test_line_break_has_no_geometry():
    with pytest.raises(ValueError, match="only line breaks"):
        Code("a\nb", animate_lines=True).anchor("gap", "\n")


def expanded_texts(compiler, view):
    return [
        node
        for node in compiler.compile_view(view).expanded_tree.walk()
        if isinstance(node, ExpandedText)
    ]


def test_range_styles_overlay_individual_properties_and_preserve_boundaries(compiler):
    original = Text(
        TextLine(
            TextSpan("ab", style=SpanStyle(foreground=MutedColor)),
            TextBoundary("pause"),
            "cd",
            background_style=SurfaceColor,
        ),
        TextLine("ef"),
    )
    font = replace(compiler.environment[TextStyle], size=pt(26))
    styled = (
        original.style("bc", SpanStyle(foreground=AccentColor, font=font))
        .style("cd\ne", SpanStyle(foreground=Color("#006655"), background=SurfaceColor))
        .style(TextRange(4, 6), SpanStyle(font=CodeTextStyle))
    )
    assert styled.lines == original.lines
    assert styled.text == original.text == "abcd\nef"
    (expanded,) = expanded_texts(compiler, styled)
    assert expanded.source.boundaries == (("pause", 2),)
    first, second = expanded.styled_lines
    assert first.background == compiler.environment[SurfaceColor].hex
    a, b, c, d = first.spans
    assert a.color == compiler.environment[MutedColor].hex
    assert b.color == compiler.environment[AccentColor].hex
    assert b.size == c.size == pt(26)
    assert c.color == d.color == second.spans[0].color == "#006655"
    assert c.background == d.background == first.background
    assert second.spans[0].font == compiler.environment[CodeTextStyle].font
    assert second.spans[1].background is None


@pytest.mark.parametrize("animated", [False, True])
def test_styling_preserves_code_tokens_marks_and_identity(compiler, animated):
    code = Code(
        CodeLine(
            CodeSpan("return", token="keyword", style=SpanStyle(foreground=MutedColor)),
            " value",
            key="body",
            marks=(CodeMark("highlight", "highlight"),),
        ),
        animate_lines=animated,
    )
    result = code.style("urn val", SpanStyle(background=SurfaceColor)).style(
        "value", SpanStyle(foreground=AccentColor)
    )
    assert result.lines == code.lines
    (listing,) = expanded_texts(compiler, result)
    spans = listing.styled_lines[0].spans
    assert [s.text for s in spans] == ["ret", "urn", " ", "val", "ue"]
    assert [s.background is not None for s in spans] == [False, True, True, True, False]
    assert spans[1].color == compiler.environment[MutedColor].hex
    assert spans[3].color == spans[4].color == compiler.environment[AccentColor].hex
    assert expanded_texts(compiler, code)[0].identity == listing.identity


def test_range_styles_require_a_valid_override():
    with pytest.raises(TypeError, match="SpanStyle"):
        Text("hi").style("hi", "invalid")
    with pytest.raises(TypeError, match="colors"):
        Code("hi").style("hi", SpanStyle(foreground="red"))


@pytest.mark.parametrize("factory", [Text, Code])
def test_named_highlight_matches_measured_fill(compiler, factory):
    source = factory("abc abc").highlight(
        TextSelection.literal("bc", occurrence=2), key="focus"
    )
    bounds, nodes = measured_anchor(compiler, source)
    fill = next(
        n
        for n in nodes
        if isinstance(n, DrawableRectangle)
        and n.color == compiler.environment[HighlightColor].hex
    )
    assert bounds.x.points == pytest.approx(fill.bounds.x.points)
    assert bounds.width.points == pytest.approx(fill.bounds.width.points)
    assert bounds.y.points == pytest.approx(fill.bounds.y.points)
    assert bounds.height.points == pytest.approx(fill.bounds.height.points)


def test_highlight_across_rows_exports_editable_text_and_fills(compiler, tmp_path):
    from pptx import Presentation

    view = Code("let x = 1\nreturn x").highlight(
        "1\nreturn",
        key="focus",
        foreground=Color("#883311"),
        background=Color("#FFCC88"),
    )
    compiled = compiler.compile_view(view)
    preview = svg.render(compiled.drawable)
    assert "#FFCC88" in preview and "#883311" in preview
    path = tmp_path / "ranges.pptx"
    pptx.render(CompiledDeck.from_views(compiled), path)
    shapes = Presentation(path).slides[0].shapes
    assert [s.text for s in shapes if s.has_text_frame and s.text] == [
        "let x = 1",
        "return x",
    ]
    assert (
        sum(
            bool(s.element.xpath(".//a:solidFill/a:srgbClr[@val='FFCC88']"))
            for s in shapes
        )
        == 2
    )
    assert (
        sum(
            bool(s.element.xpath(".//a:rPr/a:solidFill/a:srgbClr[@val='883311']"))
            for s in shapes
        )
        == 2
    )


@pytest.mark.parametrize("animated", [False, True])
@pytest.mark.parametrize("first,last", [(2, 2), (3, 3), (2, 4)])
def test_whole_code_lines_highlight_one_full_width_band(
    compiler, animated, first, last
):
    from deckkit.views import CodeSelection

    listing = Code(
        CodeLine("the longest line"),
        CodeLine("    short", key="body"),
        CodeLine(""),
        CodeLine("end"),
        animate_lines=animated,
    )
    selection = (
        CodeSelection.line("body")
        if first == last == 2
        else TextSelection.lines(first, last)
    )
    fill = Color("#FFAABB")
    view = listing.highlight(
        selection, background=fill, foreground=AccentColor, key="focus"
    )
    anchor, nodes = measured_anchor(compiler, view)
    (band,) = [
        d.bounds
        for d in nodes
        if isinstance(d, DrawableRectangle) and d.color == fill.hex
    ]
    longest = next(
        d
        for d in nodes
        if isinstance(d, DrawableText) and d.text.startswith("the longest")
    )
    assert band.x == longest.content_bounds.x
    assert band.width == longest.content_bounds.width
    assert band.height.points == pytest.approx(
        longest.metrics.line_height.points * (last - first + 1)
    )
    assert anchor.width == band.width
    assert anchor.height.points == pytest.approx(band.height.points)
    assert anchor.y == band.y
    if first == 2:
        assert any(
            isinstance(d, DrawableText)
            and d.text.strip() == "short"
            and d.color == compiler.environment[AccentColor].hex
            for d in nodes
        )


def test_code_line_highlight_extends_through_code_block_padding(compiler, tmp_path):
    from pptx import Presentation

    from deckkit.views.semantic import CodeBlock

    listing = Code("x\nlonger").highlight(
        TextSelection.lines(1), key="focus", background=Color("#FFCC88")
    )
    view = CodeBlock(listing).frame(width=pt(300))
    anchor, nodes = measured_anchor(compiler, view)
    (band,) = [
        d.bounds
        for d in nodes
        if isinstance(d, DrawableRectangle) and d.color == "#FFCC88"
    ]
    assert anchor.width == band.width == pt(300)
    assert anchor.x == band.x
    path = tmp_path / "line.pptx"
    pptx.render(CompiledDeck.from_views(compiler.compile_view(view)), path)
    (shape,) = [
        s
        for s in Presentation(path).slides[0].shapes
        if s.element.xpath(".//a:solidFill/a:srgbClr[@val='FFCC88']")
    ]
    assert shape.width.pt == pytest.approx(300)


def test_line_matching_literal_and_prose_highlights_stay_inline(compiler):
    for view in (
        Code("x\nlonger").highlight("x", key="focus"),
        Text("x\nlonger").highlight(TextSelection.lines(1), key="focus"),
    ):
        anchor, nodes = measured_anchor(compiler, view)
        (band,) = [
            d.bounds
            for d in nodes
            if isinstance(d, DrawableRectangle)
            and d.color == compiler.environment[HighlightColor].hex
        ]
        longer = next(
            d for d in nodes if isinstance(d, DrawableText) and d.text == "longer"
        )
        assert anchor.width == band.width < longer.content_bounds.width


@pytest.mark.parametrize(("small", "large"), [(10, 42), (42, 10)])
def test_animated_indent_highlight_and_anchor_share_the_aligned_baseline(
    compiler, small, large
):
    font = compiler.environment[CodeTextStyle]
    listing = (
        Code("    result\nnext", animate_lines=True)
        .style("    ", SpanStyle(font=replace(font, size=pt(small))))
        .style("result", SpanStyle(font=replace(font, size=pt(large))))
        .highlight("    ", key="focus", background=Color("#FFEEDD"))
    )
    bounds, nodes = measured_anchor(compiler, listing)
    (highlight,) = (
        n for n in nodes if isinstance(n, DrawableRectangle) and n.color == "#FFEEDD"
    )
    assert bounds.x == highlight.bounds.x
    assert bounds.y == highlight.bounds.y
    assert bounds.width == highlight.bounds.width
    assert bounds.height.points == pytest.approx(highlight.bounds.height.points)
    lines = {n.text: n.content_bounds for n in nodes if isinstance(n, DrawableText)}
    assert lines["next"].y >= bounds.y + bounds.height


def test_highlight_paints_under_unbroken_glyphs_in_svg_and_pptx(compiler, tmp_path):
    from xml.etree import ElementTree

    from pptx import Presentation

    from deckkit.views import Underline

    view = (
        Text("Toffi")
        .font(size=pt(100))
        .highlight("o")
        .decorate("i", Underline(AccentColor))
    )
    compiled = compiler.compile_view(view)
    root = ElementTree.fromstring(svg.render(compiled.drawable))
    paint = [e for e in root.iter() if e.tag.endswith(("}text", "}rect"))]
    assert [e.text for e in paint if e.tag.endswith("}text")] == ["Toffi"]
    assert paint[-1].text == "Toffi"
    assert len(paint) >= 3
    path = tmp_path / "kerning.pptx"
    pptx.render(CompiledDeck.from_views(compiled), path)
    assert [
        r.text
        for s in Presentation(path).slides[0].shapes
        if s.has_text_frame
        for p in s.text_frame.paragraphs
        for r in p.runs
    ] == ["Toffi"]


@pytest.mark.parametrize("size", [None, 40])
def test_grapheme_across_authored_spans_uses_the_base_character_style(compiler, size):
    font = replace(compiler.environment[TextStyle], size=pt(size)) if size else None
    accent = Color("#DDAA00")
    styled = TextSpan("e", style=SpanStyle(foreground=accent, font=font))
    view = Text(TextLine(styled, "\u0301x")).anchor("focus", "e\u0301")
    bounds, nodes = measured_anchor(compiler, view)
    first, second = [n for n in nodes if isinstance(n, DrawableText)]
    assert (first.text, second.text) == ("e\u0301", "x")
    assert first.color == accent.hex != second.color
    assert bounds.width == first.content_bounds.width


def test_covering_lines_selects_dynamic_whole_line_bands():
    from deckkit.views import CodeSelection

    code = Code(
        CodeLine("a"),
        CodeLine("", key="blank"),
        CodeLine("hello"),
        CodeLine("world"),
        CodeLine("a"),
    )
    assert code.source.resolve(TextSelection.covering_lines("hello")).lines == (3, 3)
    assert code.source.resolve(
        TextSelection.covering_lines("world", CodeSelection.line("blank"))
    ).lines == (2, 4)
    assert code.source.resolve(
        TextSelection.covering_lines(TextSelection.literal("a", occurrence="all"))
    ).lines == (1, 5)
    assert code.source.resolve(TextSelection.covering_lines("hello\n")).lines == (3, 3)


def test_text_roles_track_whole_graphemes_without_changing_shaping(compiler):
    marked = SpanStyle(text_role="id")
    text = Text(
        TextLine(""), TextLine(TextSpan("a", marked), "\u0301b"), text_role="caption"
    )
    node = compiler.compile_view(text).drawable
    source = next(d.metadata.text_source for d in node.walk() if d.metadata.text_source)
    assert source.roles == (None, "id", "id", "caption")
    assert node.bounds == compiler.compile_view(Text("\na\u0301b")).drawable.bounds
    with pytest.raises(ValueError, match="role"):
        Text("a", text_role="")
    with pytest.raises(ValueError, match="role"):
        SpanStyle(text_role=4)


@pytest.mark.parametrize("animated", [True, False])
def test_code_assigns_listing_roles_to_measured_source_before_indent_shift(
    compiler, animated
):
    listing = (
        Code("   val", animate_lines=animated)
        .style("val", SpanStyle(text_role="binding"))
        .highlight("val")
    )
    node = compiler.compile_view(listing).drawable
    source = next(d.metadata.text_source for d in node.walk() if d.metadata.text_source)
    assert source.roles == ("code",) * 3 + ("binding",) * 3
    assert source.measured.lines[0].runs[0].text == "   "


@pytest.mark.parametrize("space", ["\u00a0", "\u2007", "\u202f"])
def test_nonbreaking_space_survives_wrap_between_styles(compiler, space):
    content = (
        Text(
            TextLine(
                "before  40",
                TextSpan(space + "MB", style=SpanStyle(font=CodeTextStyle)),
            )
        )
        .font(size=pt(20))
        .anchor("focus", space)
        .frame(width=pt(32))
    )
    bounds, nodes = measured_anchor(compiler, content)
    measured = next(
        n.metadata.text_source.measured for n in nodes if n.metadata.text_source
    )
    assert ["".join(run.text for run in line.runs) for line in measured.lines] == [
        "before",
        "40" + space + "MB",
    ]
    assert bounds.width > pt(0)

from pathlib import Path
from xml.etree import ElementTree as ET

import pytest

from deckkit import CompiledDeck, Compiler
from deckkit.backends import pptx, svg
from deckkit.drawables import (
    DrawableRectangle,
    DrawableRichText,
    DrawableText,
)
from deckkit.expanded_views import ExpandedText
from deckkit.fonts import (
    FileFontResolver,
    Font,
)
from deckkit.themes import (
    AccentColor,
    BaseFontSize,
    BodyTextStyle,
    ClarityTheme,
    Color,
    DesignToken,
    MissingTokenError,
    SpanStyle,
    SurfaceColor,
    TitleTextStyle,
    Typography,
)
from deckkit.units import pt
from deckkit.views import Text, TextLine, TextSpan, VStack
from deckkit.views.semantic import Metric, MetricGroup
from examples.themes import EditorialTheme


def test_role_fonts_reach_measurement_and_exports(font, tmp_path):
    from pptx import Presentation

    from deckkit.measurement import PillowMeasurer

    # Distinct paths make accidental reuse visible on every supported platform.
    title_font = tmp_path / "title.ttf"
    title_font.write_bytes(Path(font).read_bytes())
    theme = ClarityTheme(
        {
            TitleTextStyle: TitleTextStyle.set(
                Typography(Font("Title Font"), pt(36), 1.4)
            )
        }
    )
    values = theme.token_resolver()
    assert values[TitleTextStyle].size == pt(36)
    body_style = values[BodyTextStyle]
    expected_sizes = [36, body_style.size.points]

    class RecordingMeasurer:
        def __init__(self):
            self.requests = []

        def measure(self, *args):
            self.requests.append(args)
            return PillowMeasurer.measure(*args)

    measurer = RecordingMeasurer()
    compiled = Compiler(
        theme,
        measurer=measurer,
        font_resolver=FileFontResolver(
            {Font("Source Sans 3"): font, Font("Title Font"): str(title_font)}
        ),
    ).compile_view(
        VStack(Text("Title"), Text("Body").font(BodyTextStyle)).font(TitleTextStyle)
    )
    layout = compiled.drawable
    assert [(r[1].path, r[2], r[4]) for r in measurer.requests] == [
        (str(title_font), pt(36), 1.4),
        (font, body_style.size, body_style.line_spacing),
    ]
    elements = ET.fromstring(svg.render(layout)).findall(
        ".//{http://www.w3.org/2000/svg}text"
    )
    assert [float(e.attrib["font-size"]) for e in elements] == expected_sizes
    path = tmp_path / "fonts.pptx"

    pptx.render(CompiledDeck.from_views(compiled), path)
    shapes = Presentation(path).slides[0].shapes
    assert [s.text_frame.paragraphs[0].font.size.pt for s in shapes] == expected_sizes
    runs = [s.text_frame.paragraphs[0].runs[0] for s in shapes]
    assert [run.font.size.pt for run in runs] == expected_sizes
    assert [run.font.name for run in runs] == [
        node.font.family for node in layout.walk() if isinstance(node, DrawableText)
    ]


def test_missing_role_is_actionable(font):
    missing = DesignToken[Typography]("text.missing")
    with pytest.raises(MissingTokenError, match="text.missing"):
        Compiler(
            ClarityTheme(),
            font_resolver=FileFontResolver({Font("Source Sans 3"): font}),
        ).compile_view(Text("Hello").font(missing))


def test_verbatim_flow_keeps_code_layout(compiler, tmp_path):
    from pptx import Presentation

    source = "\tindented\n\n  spaced"
    compiled = compiler.compile_view(Text(source, flow="verbatim"))
    expanded = next(
        node for node in compiled.expanded_tree.walk() if isinstance(node, ExpandedText)
    )
    drawable = compiled.drawable.children[0]

    assert expanded.flow == "verbatim"
    assert drawable.metrics.lines == ("    indented", "", "  spaced")

    elements = ET.fromstring(svg.render(compiled.drawable)).findall(
        ".//{http://www.w3.org/2000/svg}text"
    )
    assert [element.text for element in elements] == ["    indented", None, "  spaced"]
    assert all(
        element.attrib["{http://www.w3.org/XML/1998/namespace}space"] == "preserve"
        for element in elements
    )

    path = tmp_path / "preserved-whitespace.pptx"

    pptx.render(CompiledDeck.from_views(compiled), path)
    paragraphs = Presentation(path).slides[0].shapes[0].text_frame.paragraphs
    assert [paragraph.text for paragraph in paragraphs] == [
        "    indented",
        "",
        "  spaced",
    ]


def test_verbatim_flow_does_not_wrap(compiler):
    frame = compiler.compile_view(
        Text("one two three", flow="verbatim").frame(width=pt(20))
    ).drawable.children[0]

    assert frame.children[0].bounds.width > frame.bounds.width


def test_text_rejects_unknown_flow():
    with pytest.raises(ValueError, match="flow"):
        Text("Invalid", flow="collapse")  # type: ignore[arg-type]


def test_structured_text_materializes_styled_runs_and_backgrounds(compiler, tmp_path):
    from pptx import Presentation

    compiled = compiler.compile_view(
        Text(
            TextLine(
                TextSpan("def", style=SpanStyle(foreground=AccentColor)),
                TextSpan(" greet", style=SpanStyle(background=Color("#FFF2A8"))),
                TextSpan("(name):"),
                background_style=SurfaceColor,
            ),
            flow="verbatim",
        ).frame(width=pt(240))
    )
    group = compiled.drawable.children[0].children[0]
    assert isinstance(group, DrawableRichText)
    runs = [node for node in group.children if isinstance(node, DrawableText)]
    backgrounds = [
        node for node in group.children if isinstance(node, DrawableRectangle)
    ]

    assert [run.text for run in runs] == ["def", " greet(name):"]
    spans = group.metrics.lines[0].runs
    assert [span.text for span in spans] == ["def", " greet", "(name):"]
    assert runs[0].color == compiler.environment[AccentColor].hex
    surface = compiler.environment[SurfaceColor].hex
    assert [background.color for background in backgrounds] == [
        surface,
        "#FFF2A8",
    ]
    assert backgrounds[0].bounds.width == group.content_bounds.width
    assert backgrounds[1].bounds.x == runs[1].bounds.x
    assert backgrounds[1].bounds.width == spans[1].width < runs[1].bounds.width

    rendered_svg = svg.render(compiled.drawable)
    assert surface in rendered_svg
    assert "#FFF2A8" in rendered_svg
    assert ">def<" in rendered_svg

    path = tmp_path / "structured-text.pptx"

    pptx.render(CompiledDeck.from_views(compiled), path)
    shape_text = [
        shape.text
        for shape in Presentation(path).slides[0].shapes
        if shape.has_text_frame and shape.text
    ]
    assert shape_text == ["def greet(name):"]
    text_shape = next(
        shape
        for shape in Presentation(path).slides[0].shapes
        if shape.has_text_frame and shape.text
    )
    assert text_shape.left.pt == pytest.approx(group.content_bounds.x.points, abs=0.001)
    assert text_shape.width.pt > group.content_bounds.width.points + 10
    assert text_shape.text_frame.word_wrap is False
    assert [run.text for run in text_shape.text_frame.paragraphs[0].runs] == [
        "def",
        " greet(name):",
    ]


def test_structured_text_wraps_across_span_boundaries(compiler):
    compiled = compiler.compile_view(
        Text(
            TextLine(
                TextSpan("alpha "),
                TextSpan("beta gamma", style=SpanStyle(foreground=AccentColor)),
                background_style=SurfaceColor,
            )
        ).frame(width=pt(70))
    )
    group = compiled.drawable.children[0].children[0]
    assert isinstance(group, DrawableRichText)
    runs = [node for node in group.children if isinstance(node, DrawableText)]
    backgrounds = [
        node for node in group.children if isinstance(node, DrawableRectangle)
    ]

    assert "".join(run.text for run in runs).replace(" ", "") == "alphabetagamma"
    assert len({run.bounds.y for run in runs}) > 1
    assert len(backgrounds) > 1
    assert all(
        background.bounds.width == group.content_bounds.width
        for background in backgrounds
    )


def test_exact_line_height_keeps_highlights_on_exported_lines(compiler, tmp_path):
    from pptx import Presentation
    from pptx.enum.text import MSO_ANCHOR

    compiled = compiler.compile_view(
        Text(
            TextLine("first"),
            TextLine("second", background_style=AccentColor),
            TextLine("third"),
            flow="verbatim",
        ).font(Typography(Font("Source Sans 3"), pt(11), 2.0, line_height=pt(15)))
    )
    rich = compiled.drawable.children[0]
    assert isinstance(rich, DrawableRichText)
    assert rich.bounds.height == pt(45)
    root = ET.fromstring(svg.render(compiled.drawable))
    y = [float(node.attrib["y"]) for node in root.findall(".//{*}text")]
    assert [b - a for a, b in zip(y, y[1:])] == [15, 15]
    accent = compiler.environment[AccentColor].hex
    (highlight,) = [
        rect for rect in root.findall(".//{*}rect") if rect.get("fill") == accent
    ]
    assert [float(highlight.attrib[key]) for key in ("y", "height")] == [15, 15]
    run_metrics = rich.metrics.lines[1].runs[0].metrics
    assert run_metrics.descent is not None
    space_above = y[1] - run_metrics.ascent.points - 15
    space_below = 30 - (y[1] + run_metrics.descent.points)
    assert space_above == pytest.approx(space_below)

    path = tmp_path / "exact-line-height.pptx"
    pptx.render(CompiledDeck.from_views(compiled), path)
    background, *textboxes = Presentation(path).slides[0].shapes
    assert (background.top.pt, background.height.pt) == (15, 15)
    assert [shape.text for shape in textboxes] == ["first", "second", "third"]
    assert [(shape.top.pt, shape.height.pt) for shape in textboxes] == [
        (0, 15),
        (15, 15),
        (30, 15),
    ]
    assert all(
        shape.text_frame.vertical_anchor == MSO_ANCHOR.MIDDLE for shape in textboxes
    )
    assert [shape.text_frame.paragraphs[0].line_spacing for shape in textboxes] == [
        1.0
    ] * 3


def test_mixed_line_heights_keep_individual_line_pitches(compiler):
    tall = DesignToken[Typography](
        "test.tall-line",
        lambda _: Typography(Font("Source Sans 3"), pt(11), line_height=pt(20)),
    )
    compiled = compiler.compile_view(
        Text(
            TextLine("first"),
            TextLine("a ", TextSpan("tall span", style=SpanStyle(font=tall))),
            TextLine("third"),
        ).font(Typography(Font("Source Sans 3"), pt(11), line_height=pt(14.25)))
    )
    text = compiled.drawable.children[0]
    assert isinstance(text, DrawableRichText)
    assert [line.height for line in text.metrics.lines] == [
        pt(14.25),
        pt(20),
        pt(14.25),
    ]
    assert text.bounds.height == pt(48.5)


def test_mixed_font_sizes_share_a_centered_baseline_in_svg(compiler):
    large = DesignToken[Typography](
        "test.large-text",
        lambda _: Typography(Font("Source Sans 3"), pt(21), line_height=pt(36)),
    )
    compiled = compiler.compile_view(
        Text(TextLine("small ", TextSpan("large", style=SpanStyle(font=large)))).font(
            Typography(Font("Source Sans 3"), pt(11))
        )
    )
    text = compiled.drawable.children[0]
    assert isinstance(text, DrawableRichText)
    (line,) = text.metrics.lines
    svg_text = ET.fromstring(svg.render(compiled.drawable)).findall(".//{*}text")
    assert [float(node.get("y")) for node in svg_text] == pytest.approx(
        [line.baseline.points] * len(line.runs)
    )
    ascents = [run.metrics.ascent.points for run in line.runs]
    descents = [run.metrics.descent.points for run in line.runs]
    assert line.baseline.points - max(ascents) == pytest.approx(
        line.height.points - line.baseline.points - max(descents)
    )


def test_editorial_is_an_example_subclass(font):
    theme = ClarityTheme()
    assert not hasattr(theme, "editorial")
    assert not hasattr(theme, "typography")
    assert isinstance(EditorialTheme(), EditorialTheme)


@pytest.mark.parametrize(
    "size,spacing", [(pt(0), 1), (pt(12), 0), (pt(12), float("nan"))]
)
def test_invalid_typography(size, spacing):
    with pytest.raises(ValueError):
        Typography(Font("Test Font"), size, spacing)


def test_exact_line_height_must_be_positive():
    with pytest.raises(ValueError, match="Line height"):
        Typography(Font("Source Sans 3"), pt(11), line_height=pt(0))


def test_partial_font_merges_fields_in_the_active_scope():
    base = Typography(
        Font("Source Sans 3", "bold", italic=True),
        pt(18),
        line_spacing=1.25,
        line_height=pt(32),
        fallback_fonts=(Font("Source Code Pro"),),
    )
    title = Text("Title").font(TitleTextStyle, size=pt(24)).font(italic=False)
    other = Text("Other").font(family="Source Code Pro", weight=400, fallback_fonts=())
    view = VStack(title, other).font(base).with_token(TitleTextStyle, base)
    compiled = Compiler(ClarityTheme()).compile_view(view)
    first, second = [
        node.styled_lines[0].spans[0]
        for node in compiled.expanded_tree.walk()
        if isinstance(node, ExpandedText)
    ]
    assert first.font == Font("Source Sans 3", "bold")
    assert first.size == pt(24)
    assert first.line_height == pt(32)
    assert first.line_spacing == 1.25
    assert first.fallback_fonts == base.fallback_fonts
    assert second.font == Font("Source Code Pro", 400, italic=True)
    assert second.size == pt(18)
    assert second.fallback_fonts == ()


def test_partial_role_and_proportional_spacing_follow_local_overrides():
    compiler = Compiler(ClarityTheme())
    view = Text("Heading").font(TitleTextStyle, weight="bold", line_spacing=1.3)
    large = view.with_token(BaseFontSize, pt(32))
    fixed = large.font(line_height=pt(48))
    original, scaled, exact = [
        compiler.compile_view(v).drawable.children[0] for v in (view, large, fixed)
    ]
    assert original.font_size == compiler.environment[TitleTextStyle].size
    assert scaled.font_size > original.font_size
    assert scaled.metrics.line_height > original.metrics.line_height
    metrics = scaled.metrics
    assert metrics.line_height.points == pytest.approx(
        (metrics.ascent + metrics.descent).points * 1.3, abs=0.5
    )
    assert exact.metrics.line_height == pt(48)
    assert exact.font.bold


def test_inline_spans_take_precedence_over_component_and_text_defaults():
    accent = Color("#990011")
    text = Text(
        TextLine(
            "plain",
            TextSpan("inline", style=SpanStyle(font=BodyTextStyle, foreground=accent)),
        )
    )
    value = text.font(size=pt(35)).foreground_style(Color("#112233"))
    compiler = Compiler(ClarityTheme())
    result = compiler.compile_view(Metric(value, "Label"))
    expanded = next(
        node for node in result.expanded_tree.walk() if isinstance(node, ExpandedText)
    )
    plain, inline = expanded.styled_lines[0].spans
    assert (plain.size, plain.color) == (pt(35), "#112233")
    assert (inline.size, inline.color) == (
        compiler.environment[BodyTextStyle].size,
        accent.hex,
    )


def test_grouped_metric_precedence_in_svg_and_powerpoint(tmp_path):
    from pptx import Presentation

    def group():
        return MetricGroup(
            Metric(
                Text("42").font(size=pt(31)).foreground_style(Color("#DE1020")),
                "Answers",
            ).style(value_color=Color("#225566")),
            Metric(Text("23").font(size=pt(28)), "Questions").style(
                value_color=Color("#228855")
            ),
            Metric("7", "Pending").with_token(AccentColor, Color("#3366CC")),
            highlight=2,
        )

    compiler = Compiler(ClarityTheme())
    compiled = compiler.compile_view(group())
    assert not compiler.changes(compiled, compiler.compile_view(group()))

    svg_text = {
        t.text: t
        for t in ET.fromstring(svg.render(compiled.drawable)).findall(".//{*}text")
    }
    path = tmp_path / "hierarchy.pptx"
    pptx.render(CompiledDeck.from_views(compiled), path)
    ppt_text = {
        s.text: s.text_frame.paragraphs[0].runs[0].font
        for s in Presentation(path).slides[0].shapes
        if s.has_text_frame
    }
    for text, size, color in [
        ("42", 31, "DE1020"),
        ("23", 28, "228855"),
        (
            "7",
            compiler.environment[MetricGroup.style_token].value_font.size.points,
            "3366CC",
        ),
    ]:
        element = svg_text[text]
        assert element.get("font-weight") == "bold"
        assert float(element.get("font-size")) == pytest.approx(size)
        assert element.get("fill") == "#" + color
        assert ppt_text[text].bold
        assert ppt_text[text].size.pt == pytest.approx(size, abs=0.01)
        assert str(ppt_text[text].color.rgb) == color


def test_text_defaults_follow_token_aliases_and_do_not_change_local_styles():
    view = (
        Text("Title")
        .font(weight="bold")
        .defaults(font=TitleTextStyle, foreground=AccentColor)
        .with_tokens({BaseFontSize: pt(25), AccentColor: Color("#885522")})
    )
    compiler = Compiler(ClarityTheme())
    node = compiler.compile_view(view).drawable.children[0]
    assert node.color == "#885522"
    assert node.font.bold
    assert (
        node.font_size
        == compiler.environment.with_token(BaseFontSize, pt(25))[TitleTextStyle].size
    )


def test_partial_font_rejects_missing_or_invalid_arguments(compiler):
    with pytest.raises(TypeError, match="style or at least one"):
        Text("Invalid").font()
    with pytest.raises(TypeError, match="Length"):
        compiler.compile_view(Text("Invalid").font(size=32))
    with pytest.raises(ValueError, match="weight"):
        compiler.compile_view(Text("Invalid").font(weight="heavy"))


def test_face_overrides_preserve_role_size_spacing_and_fallbacks():
    from deckkit.context import Environment
    from deckkit.themes import CodeFont

    env = Environment(ClarityTheme(code_font=Font("Source Code Pro", 600)))
    role = Typography(Font("Source Sans 3"), pt(17), 1.32, pt(25), (Font("Backup"),))
    style = SpanStyle(font=role, italic=True).overlay(SpanStyle(face=CodeFont))
    base = Typography(Font("Body"), pt(22))
    assert style.typography(base, env) == Typography(
        Font("Source Code Pro", 600, True), pt(17), 1.32, pt(25), (Font("Backup"),)
    )
    assert style.overlay(
        SpanStyle(face=Font("Another"), weight="bold", italic=False)
    ).typography(base, env).font == Font("Another", "bold")


def test_view_and_range_can_share_a_face_token_and_override_its_weight():
    from deckkit import Deck
    from deckkit.themes import CodeFont
    from deckkit.views import Slide

    prose = (
        Text("try sum now")
        .font(size=pt(14))
        .style("sum", SpanStyle(face=CodeFont, weight="bold"))
    )
    standalone = Text("sum").font(face=CodeFont, size=pt(14), weight="bold")
    scene = Deck([Slide(VStack(prose, standalone))]).inspect().slide(1).state()
    a, b, c, d = scene.layout.font_samples()
    assert a.resolved == c.resolved and not a.resolved.fixed_pitch
    assert b.resolved == d.resolved and b.resolved.fixed_pitch and b.resolved.bold
    assert a.size == b.size == d.size == pt(14)
    with pytest.raises(TypeError, match="either"):
        standalone.font(family="Custom", face=CodeFont)
    with pytest.raises(TypeError, match="face"):
        SpanStyle(face=Typography(Font("Text"), pt(12)))


def test_invalid_face_and_role_tokens_report_wrong_types(compiler):
    from deckkit.themes import CodeFont

    wrong = DesignToken[Font]("wrong")
    view = Text("test")
    for example in (view.font(face=wrong), view.style("test", SpanStyle(face=wrong))):
        with pytest.raises(TypeError, match="Font for face"):
            compiler.compile_view(example.with_tokens({wrong: None}))
    with pytest.raises(TypeError, match="Use face="):
        compiler.compile_view(view.style("test", SpanStyle(font=CodeFont)))


def test_view_face_replaces_weight_while_range_overrides_compose_by_field():
    from deckkit import Deck
    from deckkit.themes import CodeFont
    from deckkit.views import Slide

    scene = (
        Deck(
            [
                Slide(
                    VStack(
                        Text("X").font(weight="bold").font(face=CodeFont),
                        Text("X").font(face=CodeFont).font(weight="bold"),
                        Text("X")
                        .style("X", SpanStyle(weight="bold"))
                        .style("X", SpanStyle(face=CodeFont)),
                    )
                )
            ]
        )
        .inspect()
        .slide(1)
        .state()
    )
    samples = scene.layout.font_samples()
    assert [s.resolved.bold for s in samples] == [False, True, True]
    assert all(s.resolved.fixed_pitch for s in samples)


def test_role_adjustments_keep_code_font_live_in_descendant_scopes():
    from deckkit import Deck
    from deckkit.themes import CodeFont, CodeTextStyle
    from deckkit.views import Code, Slide

    view = VStack(
        Text("Caption").font(size=pt(27)),
        Code("one"),
        Code("two").with_token(CodeFont, Font("Source Sans 3", "bold")),
    ).font(for_role=CodeTextStyle, size=pt(19))
    scene = Deck([Slide(view)]).inspect().slide(1).state()
    caption, one, two = scene.layout.font_samples()
    assert caption.size == pt(27) and not caption.resolved.fixed_pitch
    assert one.size == two.size == pt(19)
    assert one.resolved.fixed_pitch and not two.resolved.fixed_pitch
    assert two.resolved.bold


def test_adjust_named_role_with_base_and_overrides():
    compiler = Compiler(ClarityTheme())
    from deckkit.themes import CodeTextStyle, TextStyle
    from deckkit.views import Code

    view = Code("a").font(BodyTextStyle, for_role=CodeTextStyle, weight="bold")
    view = view.font(CodeTextStyle, for_role=CodeTextStyle, italic=True)
    (sample,) = compiler.compile_view(view, inspect=True).layout.font_samples()
    assert sample.resolved.bold and sample.resolved.italic
    assert not sample.resolved.fixed_pitch
    assert sample.size == compiler.environment[BodyTextStyle].size
    original = Text("x")
    assert original.font(TextStyle) is original
    with pytest.raises(TypeError, match="requires a style"):
        Text("x").font(for_role=CodeTextStyle)


def test_custom_destination_validates_the_adjusted_role_atomically():
    from deckkit.themes import ForegroundColor

    def check_heading(role):
        if role.size < pt(34):
            raise ValueError("Heading too small")

    heading = DesignToken[Typography](
        "heading", value_type=Typography, validate=check_heading
    )
    compiler = Compiler(ClarityTheme())
    text = Text("Title").font(heading)
    good = text.font(BodyTextStyle, for_role=heading, size=pt(42))
    (run,) = compiler.compile_view(good, inspect=True).layout.font_samples()
    assert run.size == pt(42)
    with pytest.raises(ValueError, match="Heading too small"):
        compiler.compile_view(text.font(BodyTextStyle, for_role=heading, size=pt(18)))
    with pytest.raises(TypeError, match="requires Typography"):
        compiler.compile_view(Text("Title").font(AccentColor, for_role=ForegroundColor))


def test_using_a_complete_typography_value_does_not_reconstruct_it():
    from deckkit.themes import CodeTextStyle
    from deckkit.views import Code

    class NoteStyle(Typography):
        def __init__(self):
            super().__init__(Font("Source Sans 3"), pt(14))

    for view in (
        Text("x").font(NoteStyle()),
        Code("x").with_token(CodeTextStyle, NoteStyle()),
    ):
        (sample,) = (
            Compiler(ClarityTheme())
            .compile_view(view, inspect=True)
            .layout.font_samples()
        )
        assert sample.size == pt(14)


def test_font_defaults_to_the_primary_role_of_code_components():
    from deckkit.views import Code
    from deckkit.views.semantic import CodeBlock, Diff, Terminal, TerminalCommand

    compiler = Compiler(ClarityTheme())
    for view in (
        Code("x"),
        Code("x", animate_lines=True),
        CodeBlock(Code("x")),
        Diff.from_text("a", "b"),
        Terminal(TerminalCommand("cmd")),
    ):
        layout = compiler.compile_view(view.font(size=pt(13)), inspect=True).layout
        runs = layout.font_samples(text_role="code")
        assert runs and all(r.size == pt(13) and r.resolved.fixed_pitch for r in runs)


def test_code_can_use_the_enclosing_text_role_without_rebinding_it():
    from deckkit.themes import TextStyle
    from deckkit.views import Code

    compiler = Compiler(ClarityTheme())
    view = VStack(
        Text("caption"),
        Code("one").font(TextStyle, weight="bold"),
        Code("two").font(size=pt(18)),
    ).font(size=pt(27))
    caption, one, two = compiler.compile_view(view, inspect=True).layout.font_samples()
    assert caption.size == one.size == pt(27)
    assert not one.resolved.fixed_pitch and one.resolved.bold
    assert two.resolved.fixed_pitch and two.size == pt(18)


def test_direct_listing_font_leaves_proportional_decoration_in_its_own_role():
    from deckkit.themes import CodeFont, TextStyle
    from deckkit.views import Code

    compiler = Compiler(ClarityTheme())
    view = Code("x").font(size=pt(33)).decorate("x", Text("caption"))
    samples = compiler.compile_view(view, inspect=True).layout.font_samples()
    by_text = {r.text: r for r in samples}
    assert by_text["x"].size == pt(33) and by_text["x"].resolved.fixed_pitch
    assert by_text["caption"].size == compiler.environment[TextStyle].size
    assert not by_text["caption"].resolved.fixed_pitch
    custom = Code("x").font(size=pt(17)).with_token(CodeFont, Font("Source Sans 3"))
    (sample,) = compiler.compile_view(custom, inspect=True).layout.font_samples()
    assert sample.size == pt(17) and not sample.resolved.fixed_pitch


def test_code_typography_derived_from_prose_applies_once_to_explicit_code_spans():
    from dataclasses import replace

    from deckkit.themes import CodeTextStyle, TextStyle
    from deckkit.views import Code, CodeLine, CodeSpan
    from deckkit.views.semantic import Diff, DiffHunk, DiffLine, Terminal

    line = CodeLine(CodeSpan("x", style=SpanStyle(font=CodeTextStyle)), " y")
    compiler = Compiler(ClarityTheme())
    half = CodeTextStyle.transform(
        lambda values: replace(values[TextStyle], size=values[TextStyle].size * 0.5)
    )
    for listing in (
        Code(line),
        Code(line, animate_lines=True),
        Diff(DiffHunk(DiffLine("added", line))),
        Terminal(Code(line)),
    ):
        view = listing.with_token(CodeTextStyle, half)
        runs = compiler.compile_view(view, inspect=True).layout.font_samples(
            text_role="code"
        )
        assert "".join(r.text for r in runs) == "x y"
        assert {r.size for r in runs} == {compiler.environment[TextStyle].size * 0.5}


def test_custom_diff_typography_respects_explicit_inline_code_role():
    from deckkit.themes import CodeTextStyle
    from deckkit.views import CodeLine, CodeSpan
    from deckkit.views.semantic import Diff, DiffHunk, DiffLine

    source = CodeLine(CodeSpan("x", style=SpanStyle(font=CodeTextStyle)), " y")
    diff = (
        Diff(DiffHunk(DiffLine("added", source)))
        .style(typography=Typography(Font("Source Code Pro"), pt(30)))
        .font(size=pt(13))
    )
    layout = Compiler(ClarityTheme()).compile_view(diff, inspect=True).layout
    assert [(s.text, s.size) for s in layout.font_samples(text_role="code")] == [
        ("x", pt(13)),
        (" y", pt(30)),
    ]


def test_complete_diff_style_does_not_require_an_unused_code_role():
    from deckkit.themes import MutedColor, PrimaryColor, Theme
    from deckkit.views.semantic import Diff

    compiler = Compiler(
        Theme(
            {
                PrimaryColor: Color("#777777"),
                MutedColor: Color("#666666"),
                SurfaceColor: Color("#333333"),
            }
        )
    )
    view = Diff.from_text("foo", "bar").style(
        Diff.Style(Typography(Font("Source Sans 3"), pt(30)))
    )
    runs = compiler.compile_view(view, inspect=True).layout.font_samples(
        text_role="code"
    )
    assert {s.size for s in runs} == {pt(30)}


def test_unchanged_diff_uses_stable_typography_assignments():
    from deckkit.views.semantic import Diff

    view = Diff.from_text("foo", "bar")
    compiler = Compiler(ClarityTheme())
    assert not compiler.changes(
        compiler.compile_view(view), compiler.compile_view(view)
    )


@pytest.mark.parametrize("flow", ["wrapped", "verbatim"])
@pytest.mark.parametrize("height", [18, 40])
def test_vertical_style_changes_preserve_kerning_and_wrap(flow, height):
    font = Font("Source Sans 3")
    base = Text("A To", flow=flow).font(Typography(font, pt(20)))
    styled = base.style(
        "o", SpanStyle(font=Typography(font, pt(20), line_height=pt(height)))
    )
    compiler = Compiler(ClarityTheme())

    def measured(view):
        drawing = compiler.compile_view(view.frame(width=pt(36))).drawable
        return next(
            node.metadata.text_source.measured
            for node in drawing.walk()
            if node.metadata.text_source
        )

    original = measured(base)
    mixed = measured(styled)
    assert len(mixed.lines) == 1
    assert mixed.width == original.width
    assert mixed.height == max(pt(height), original.height)
    assert [run.text for run in mixed.lines[0].glyph_runs()] == ["A To"]


@pytest.mark.parametrize("flow", ["wrapped", "verbatim"])
@pytest.mark.parametrize("fallback", [True, False])
def test_equivalent_requests_share_glyph_metrics_but_retain_font_policy(flow, fallback):
    primary = Font("Source Sans 3")
    request = primary if fallback else Font(primary.family, weight=400)
    chain = (Font("Source Code Pro"),) if fallback else ()
    base = Text("A To", flow=flow).font(Typography(primary, pt(20)))
    view = base.style(
        "o", SpanStyle(font=Typography(request, pt(20), fallback_fonts=chain))
    )
    compiler = Compiler(ClarityTheme())

    def measure(content):
        drawing = compiler.compile_view(content.frame(width=pt(36))).drawable
        return next(
            node.metadata.text_source.measured
            for node in drawing.walk()
            if node.metadata.text_source
        )

    text = measure(view)
    assert len(text.lines) == 1
    assert text.width == measure(base).width
    assert [
        (r.text, r.requested_font, r.explicit_typeface) for r in text.lines[0].runs
    ] == [("A T", primary, False), ("o", request, fallback)]
    (glyphs,) = text.lines[0].glyph_runs()
    assert glyphs.text == "A To" and glyphs.explicit_typeface is fallback


def test_ligature_stays_in_one_emitted_run_across_an_equivalent_font_request():
    face = Font("Source Sans 3")
    alias = Font(face.family, weight=400)
    label = (
        Text("ft")
        .font(Typography(face, pt(20)))
        .style("t", SpanStyle(font=Typography(alias, pt(20)), text_role="second"))
    )
    layout = Compiler(ClarityTheme()).compile_view(label, inspect=True).layout
    (run,) = layout.font_samples()
    assert run.text == "ft"
    (second,) = layout.font_samples(text_role="second")
    assert second.text == "t" and second.requested == alias

from pathlib import Path
from xml.etree import ElementTree as ET

import pytest

from deckkit import Compiler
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
    BodyTextStyle,
    ClarityTheme,
    Color,
    DesignToken,
    MissingTokenError,
    SurfaceColor,
    TitleTextStyle,
    Typography,
)
from deckkit.units import pt
from deckkit.views import Text, TextLine, TextSpan, VStack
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
    from deckkit import CompiledDeck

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
    from deckkit import CompiledDeck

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
                TextSpan("def", foreground_style=AccentColor),
                TextSpan(" greet", background_style=Color("#FFF2A8")),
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

    assert [run.text for run in runs] == ["def", " greet", "(name):"]
    assert runs[0].color == compiler.environment[AccentColor].hex
    surface = compiler.environment[SurfaceColor].hex
    assert [background.color for background in backgrounds] == [
        surface,
        "#FFF2A8",
    ]
    assert backgrounds[0].bounds.width == group.content_bounds.width
    assert backgrounds[1].bounds.x == runs[1].bounds.x
    assert backgrounds[1].bounds.width == runs[1].bounds.width

    rendered_svg = svg.render(compiled.drawable)
    assert surface in rendered_svg
    assert "#FFF2A8" in rendered_svg
    assert ">def<" in rendered_svg

    path = tmp_path / "structured-text.pptx"
    from deckkit import CompiledDeck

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
        " greet",
        "(name):",
    ]


def test_structured_text_wraps_across_span_boundaries(compiler):
    compiled = compiler.compile_view(
        Text(
            TextLine(
                TextSpan("alpha "),
                TextSpan("beta gamma", foreground_style=AccentColor),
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

    from deckkit import CompiledDeck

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
            TextLine("a ", TextSpan("tall span", font_style=tall)),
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
        Text(TextLine("small ", TextSpan("large", font_style=large))).font(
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

from pathlib import Path

import pytest

from deckkit import Compiler
from deckkit.backends import pptx, svg
from deckkit.fonts import (
    FileFontResolver,
    Font,
    FontEmbeddingError,
    FontFile,
    FontNotFoundError,
    PptxTypeface,
    StandInFontResolver,
    SystemFontResolver,
)
from deckkit.measurement import PillowMeasurer
from deckkit.themes import ClarityTheme, SpanStyle
from deckkit.units import pt
from deckkit.views import Text


def test_file_resolver_and_system_discovery_agree(font, tmp_path):
    source = Path(font)
    copy = tmp_path / ("font" + source.suffix)
    copy.write_bytes(source.read_bytes())
    pinned = FileFontResolver({Font("Alias"): str(copy)}).resolve(Font("Alias"))
    request = Font(pinned.family)
    discovered = SystemFontResolver((tmp_path,)).resolve(request)
    assert discovered == pinned
    assert (
        SystemFontResolver((tmp_path,)).resolve(Font(pinned.family.lower())) == pinned
    )
    assert PillowMeasurer.measure("Hello", discovered, pt(20), pt(400), 1.1).width > pt(
        0
    )


def test_missing_font_does_not_substitute(tmp_path):
    with pytest.raises(FontNotFoundError, match="No font was substituted"):
        SystemFontResolver((tmp_path,)).resolve(Font("Absent Font"))
    with pytest.raises(FontNotFoundError, match="No file mapping"):
        FileFontResolver({}).resolve(Font("Absent Font"))
    with pytest.raises(FontNotFoundError, match="Cannot load"):
        FileFontResolver({Font("Missing"): str(tmp_path / "missing.ttf")}).resolve(
            Font("Missing")
        )


def test_compile_reuses_font_paths_and_resolves_symlinks_again(
    make_font, tmp_path, monkeypatch
):
    first = make_font("First Face")
    second = make_font("Second Face")
    link = tmp_path / "face.ttf"
    link.symlink_to(first)
    monkeypatch.chdir(tmp_path)
    request = Font("Pinned")
    compiler = Compiler(
        ClarityTheme(font=request),
        font_resolver=FileFontResolver({request: link.name}),
    )
    resolve = Path.resolve
    resolutions = []

    def count_resolution(path, *args, **kwargs):
        if path == link:
            resolutions.append(path)
        return resolve(path, *args, **kwargs)

    monkeypatch.setattr(Path, "resolve", count_resolution)
    view = Text("A A A")
    before = compiler.compile_view(view)
    assert before.drawable.children[0].font.family == "First Face"
    assert resolutions == [link]

    link.unlink()
    link.symlink_to(second)
    after = compiler.compile_view(view)
    assert after.drawable.children[0].font.family == "Second Face"
    assert resolutions == [link, link]


@pytest.mark.parametrize("flow", ["wrapped", "verbatim"])
def test_measurement_warns_when_shaping_a_missing_glyph(make_font, flow):
    request = Font("Coverage Fixture")
    face = FileFontResolver({request: str(make_font(request.family))}).resolve(request)
    with pytest.warns(UserWarning, match="Coverage Fixture.*missing glyphs.*→"):
        metrics = PillowMeasurer.measure("A →", face, pt(20), pt(100), flow=flow)
    assert metrics.lines == ("A →",)
    assert metrics.width > pt(0)


def test_collection_face_index_selects_matching_metrics_and_pitch(tmp_path):
    from fontTools.ttLib import TTCollection, TTFont
    from PIL import ImageFont

    from deckkit._bundled_fonts import DefaultFontResolver

    bundled = DefaultFontResolver()
    path = tmp_path / "two-faces.ttc"
    collection = TTCollection()
    normal_path = bundled.resolve(Font("Source Sans 3")).path
    mono_path = bundled.resolve(Font("Source Code Pro")).path
    with TTFont(normal_path) as sans, TTFont(mono_path) as mono:
        collection.fonts = [sans, mono]
        collection.save(path)

    for index in (0, 1):
        target = Font(f"Face {index}")
        face = FileFontResolver({target: FontFile(str(path), index)}).resolve(target)
        expected = ImageFont.truetype(str(path), 16, index=index).getname()
        assert (face.family, face.style) == expected
        assert face.index == index
        assert face.fixed_pitch is (index == 1)
        narrow, wide = [
            PillowMeasurer.measure(text, face, pt(20), pt(400), 1.1).width
            for text in ("iiii", "WWWW")
        ]
        assert (narrow == wide) is face.fixed_pitch
        assert wide > pt(0)


def test_svg_quotes_bundled_font_family_with_numeric_suffix():
    from xml.etree import ElementTree as ET

    layout = Compiler(ClarityTheme()).compile_view(Text("Hello")).drawable
    text = ET.fromstring(svg.render(layout)).find(".//{*}text")
    assert text.get("font-family") == "'Source Sans 3'"


def test_standalone_svg_renders_bundled_text_in_resvg():
    from io import BytesIO

    from PIL import Image

    resvg = pytest.importorskip("resvg_py")
    layout = Compiler(ClarityTheme()).compile_view(Text("Hello")).drawable
    pixels = resvg.svg_to_bytes(
        svg_string=svg.render(layout),
        dpi=96.0,
        font_files=[layout.children[0].font.path],
        skip_system_fonts=True,
    )
    with Image.open(BytesIO(pixels)) as image:
        assert image.convert("L").getextrema()[0] < 128


def test_exports_use_resolved_family_not_file_alias(font, tmp_path):
    from xml.etree import ElementTree as ET

    from pptx import Presentation

    request = Font("Build font")
    resolver = FileFontResolver({request: font})

    compiled = Compiler(
        ClarityTheme(font=request), font_resolver=resolver
    ).compile_view(Text("Hello"))
    layout = compiled.drawable
    face = resolver.resolve(request)
    assert layout.children[0].requested_font == request
    assert layout.children[0].font == face
    text = ET.fromstring(svg.render(layout)).find(".//{*}text")
    assert text.get("font-family") == f"'{face.typographic_family or face.family}'" + (
        ", monospace" if face.fixed_pitch else ""
    )
    output = tmp_path / "fonts.pptx"
    from deckkit import CompiledDeck

    pptx.render(CompiledDeck.from_views(compiled), output)
    para = Presentation(output).slides[0].shapes[0].text_frame.paragraphs[0]
    assert para.font.name == face.family
    assert para.font.bold == face.bold
    assert para.font.italic == face.italic


@pytest.mark.parametrize("explicit", [False, True])
def test_stand_in_preserves_powerpoint_typeface_without_changing_measurement(
    font, tmp_path, explicit
):
    from xml.etree import ElementTree as ET

    from pptx import Presentation

    from deckkit import CompiledDeck

    request = Font("Target Mono", weight="bold")
    override = PptxTypeface("Target Medium") if explicit else None
    fallback_font = Font("Fallback")
    fallback = FileFontResolver({fallback_font: font})
    resolver = StandInFontResolver(
        {request: FontFile(font, pptx_typeface=override)}, fallback=fallback
    )
    assert resolver.resolve(fallback_font) == fallback.resolve(fallback_font)

    compiler = Compiler(ClarityTheme(font=request), font_resolver=resolver)
    compiled = compiler.compile_view(Text("Hello"))
    node = compiled.drawable.children[0]
    measured_face = fallback.resolve(fallback_font)
    assert node.metrics.family == measured_face.family
    text = ET.fromstring(svg.render(compiled.drawable)).find(".//{*}text")
    assert text.get(
        "font-family"
    ) == f"'{measured_face.typographic_family or measured_face.family}'" + (
        ", monospace" if measured_face.fixed_pitch else ""
    )

    output = tmp_path / "stand-in.pptx"
    pptx.render(CompiledDeck.from_views(compiled), output)
    run = Presentation(output).slides[0].shapes[0].text_frame.paragraphs[0].runs[0]
    assert run.font.name == (override.name if override else request.family)
    assert run.font.bold is (not explicit)


def test_static_weights_resolve_by_typographic_family_and_export_native_styles(
    make_font, tmp_path
):
    from xml.etree import ElementTree as ET

    from pptx import Presentation

    from deckkit import CompiledDeck
    from deckkit.themes import DesignToken, Typography
    from deckkit.views import TextLine, TextSpan

    make_font("DeckKit Test")
    light = make_font("DeckKit Test", weight=300, legacy_family="DeckKit Test Light")
    semi = make_font(
        "DeckKit Test",
        weight=600,
        legacy_family="DeckKit Test SemiBold",
        italic=True,
        fs_selection=0x21,
    )
    resolver = SystemFontResolver((tmp_path,))
    light_request = Font("DeckKit Test", 300)
    semi_request = Font("DeckKit Test", 600, italic=True)
    assert resolver.resolve(light_request).path == str(light)
    assert resolver.resolve(semi_request).path == str(semi)
    assert resolver.resolve(Font("DeckKit Test Light")).path == str(light)
    with pytest.raises(FontNotFoundError):
        resolver.resolve(Font("DeckKit Test", 500))

    alternate = DesignToken(
        "test.alternate", lambda _: Typography(semi_request, pt(20))
    )
    compiled = Compiler(
        ClarityTheme(font=light_request), font_resolver=resolver
    ).compile_view(Text(TextLine("A", TextSpan("A", style=SpanStyle(font=alternate)))))
    svg_text = ET.fromstring(svg.render(compiled.drawable)).findall(".//{*}text")
    assert [node.get("font-family") for node in svg_text] == ["'DeckKit Test'"] * 2
    assert [node.get("font-weight") for node in svg_text] == ["300", "600"]
    output = tmp_path / "weights.pptx"
    pptx.render(CompiledDeck.from_views(compiled), output)
    runs = Presentation(output).slides[0].shapes[0].text_frame.paragraphs[0].runs
    assert [run.font.name for run in runs] == [
        "DeckKit Test Light",
        "DeckKit Test SemiBold",
    ]
    assert [(run.font.bold, run.font.italic) for run in runs] == [
        (False, False),
        (False, True),
    ]


def test_named_and_numeric_file_weights_are_equivalent(font):
    request = Font("Alias", 700)
    resolver = FileFontResolver({request: font})
    assert resolver.resolve(Font("Alias", "bold")) == resolver.resolve(request)


def test_svg_embeds_each_measured_face_once_even_from_a_collection(make_font, tmp_path):
    import re
    from base64 import b64decode
    from io import BytesIO
    from xml.etree import ElementTree as ET

    from fontTools.ttLib import TTCollection, TTFont

    from deckkit.themes import Typography
    from deckkit.views import VStack

    normal_path = make_font("DeckKit Preview")
    light_path = make_font("DeckKit Preview", weight=300, italic=True)
    collection_path = tmp_path / "preview.ttc"
    collection = TTCollection()
    with TTFont(normal_path) as normal, TTFont(light_path) as light:
        collection.fonts = [normal, light]
        collection.save(collection_path)

    normal_request = Font("DeckKit Preview")
    light_request = Font("Preview Target", weight=300, italic=True)
    resolver = StandInFontResolver(
        {
            normal_request: str(collection_path),
            light_request: FontFile(str(collection_path), 1),
        }
    )
    compiled = Compiler(
        ClarityTheme(font=normal_request), font_resolver=resolver
    ).compile_view(
        VStack(Text("A"), Text("A").font(Typography(light_request, pt(16))), Text("AA"))
    )
    assert "data:font/" not in svg.render(compiled.drawable)
    rendered = svg.render(compiled.drawable, embed_fonts=True)
    assert rendered == svg.render(compiled.drawable, embed_fonts=True)
    assert "Preview Target" not in rendered
    root = ET.fromstring(rendered)
    css = root.findtext("./{*}style")
    assert css.count("@font-face") == 2
    text_elements = root.findall(".//{*}text")
    families = [element.get("font-family") for element in text_elements]
    assert families[0] == families[2] != families[1]
    for family in families:
        alias, fallback = family.split(", ")
        assert f"font-family: {alias};" in css
        assert fallback == "'DeckKit Preview'"
    assert [element.get("font-weight") for element in text_elements] == [
        "normal",
        "300",
        "normal",
    ]
    assert text_elements[1].get("font-style") == "italic"
    weights = []
    for data in re.findall(r"data:font/woff;base64,([A-Za-z0-9+/=]+)", css):
        with TTFont(BytesIO(b64decode(data))) as packaged:
            assert packaged.flavor == "woff"
            weights.append(packaged["OS/2"].usWeightClass)
    assert weights == [400, 300]


@pytest.mark.parametrize(
    ("fs_type", "reason"),
    [(2, "forbid embedding"), (4, "Preview & Print"), (0x200, "bitmap embedding")],
)
def test_svg_rejects_fonts_that_cannot_be_packaged(make_font, fs_type, reason):
    request = Font("DeckKit Restricted")
    path = make_font(request.family, fs_type=fs_type)
    resolver = FileFontResolver({request: str(path)})
    compiled = Compiler(
        ClarityTheme(font=request), font_resolver=resolver
    ).compile_view(Text("A"))
    svg.render(compiled.drawable)
    with pytest.raises(FontEmbeddingError, match=reason):
        svg.render(compiled.drawable, embed_fonts=True)


@pytest.fixture
def glyph_fallbacks(make_font):
    from deckkit.themes import Typography

    primary, first, second = map(Font, ("Primary Face", "First Face", "Second Face"))
    resolver = FileFontResolver(
        {
            primary: str(make_font(primary.family)),
            first: str(make_font(first.family, extra_advances={"→": 1200, "🇨": 700})),
            second: str(
                make_font(
                    second.family,
                    extra_advances={
                        "→": 900,
                        "\u0301": 0,
                        "🇨": 500,
                        "🇦": 500,
                        **dict.fromkeys("0123456789", 600),
                    },
                )
            ),
        }
    )
    return Compiler(ClarityTheme(), font_resolver=resolver), Typography(
        primary, pt(10), fallback_fonts=(first, second)
    )


def test_ordered_glyph_fallback_uses_the_selected_face_in_both_exports(
    glyph_fallbacks, tmp_path
):
    from xml.etree import ElementTree as ET
    from zipfile import ZipFile

    from pptx import Presentation

    from deckkit import CompiledDeck
    from deckkit.drawables import DrawableRichText

    compiler, style = glyph_fallbacks
    compiled = compiler.compile_view(Text("A→→A", flow="verbatim").font(style))
    node = compiled.drawable.children[0]
    assert isinstance(node, DrawableRichText)
    runs = node.metrics.lines[0].runs
    assert [(run.text, run.x, run.width) for run in runs] == [
        ("A", pt(0), pt(6)),
        ("→→", pt(6), pt(24)),
        ("A", pt(30), pt(6)),
    ]

    svg_text = ET.fromstring(svg.render(compiled.drawable)).findall(".//{*}text")
    expected = [("A", "Primary Face"), ("→→", "First Face"), ("A", "Primary Face")]
    assert [(item.text, item.get("font-family")) for item in svg_text] == [
        (text, f"'{family}'") for text, family in expected
    ]
    assert len({item.get("y") for item in svg_text}) == 1
    assert svg.render(compiled.drawable, embed_fonts=True).count("data:font/woff") == 2

    output = tmp_path / "fallback.pptx"
    pptx.render(CompiledDeck.from_views(compiled), output)
    (shape,) = Presentation(output).slides[0].shapes
    assert [
        (run.text, run.font.name) for run in shape.text_frame.paragraphs[0].runs
    ] == expected
    with ZipFile(output) as archive:
        drawing = ET.fromstring(archive.read("ppt/slides/slide1.xml"))
    run_style = drawing.findall(".//{*}rPr")[1]
    assert [
        run_style.find(f"{{*}}{slot}").get("typeface")
        for slot in ("latin", "ea", "cs", "sym")
    ] == ["First Face"] * 4


@pytest.mark.parametrize("cluster", ["A\u0301", "🇨🇦"])
def test_fallback_keeps_unicode_graphemes_together(glyph_fallbacks, cluster):
    compiler, style = glyph_fallbacks
    compiled = compiler.compile_view(Text(f"A{cluster}A", flow="verbatim").font(style))
    line = compiled.drawable.children[0].metrics.lines[0]
    assert [(run.text, run.requested_font) for run in line.runs] == [
        ("A", style.font),
        (cluster, style.fallback_fonts[1]),
        ("A", style.font),
    ]


def test_fallback_advance_changes_wrapping_and_preserves_exact_height(glyph_fallbacks):
    from dataclasses import replace

    from deckkit.drawables import DrawableRichText

    compiler, style = glyph_fallbacks
    styled = replace(style, line_height=pt(16))
    view = Text("A A→A").font(styled).frame(width=pt(30))
    node = next(
        node
        for node in compiler.compile_view(view).drawable.walk()
        if isinstance(node, DrawableRichText)
    )
    assert ["".join(run.text for run in line.runs) for line in node.metrics.lines] == [
        "A",
        "A→A",
    ]
    assert node.metrics.width == pt(24)
    assert node.metrics.height == pt(32)


def test_fallback_exhaustion_still_warns(glyph_fallbacks):
    compiler, style = glyph_fallbacks
    with pytest.warns(UserWarning, match="Primary Face.*missing glyphs.*∑"):
        compiled = compiler.compile_view(Text("A∑", flow="verbatim").font(style))
    assert compiled.drawable.children[0].requested_font == style.font


def test_canvas_fallback_preserves_rotation_and_one_editable_label(
    glyph_fallbacks, tmp_path
):
    from xml.etree import ElementTree as ET

    from pptx import Presentation

    from deckkit import CompiledDeck
    from deckkit.canvas import CanvasScene, CanvasText
    from deckkit.geometry import Point
    from deckkit.views import Canvas

    compiler, style = glyph_fallbacks
    view = Canvas(
        lambda context, size: CanvasScene(
            CanvasText("A→", Point(pt(40), pt(30)), style, rotation=30)
        )
    )
    compiled = compiler.compile_view(view.frame(width=pt(100), height=pt(100)))
    root = ET.fromstring(svg.render(compiled.drawable))
    rotated = [group for group in root.findall(".//{*}g") if group.get("transform")]
    (text_group,) = rotated
    assert text_group.get("transform").startswith("rotate(30 ")
    assert [text.get("font-family") for text in text_group.findall(".//{*}text")] == [
        "'Primary Face'",
        "'First Face'",
    ]

    output = tmp_path / "canvas-fallback.pptx"
    pptx.render(CompiledDeck.from_views(compiled), output)
    (shape,) = Presentation(output).slides[0].shapes
    assert shape.rotation == 30
    assert shape.text == "A→"


def test_slide_number_fallback_preserves_a_live_field(glyph_fallbacks, tmp_path):
    from xml.etree import ElementTree as ET
    from zipfile import ZipFile

    from deckkit import CompiledDeck
    from deckkit.drawables import DrawableText
    from deckkit.theme import TextStyle
    from deckkit.views import SlideNumber

    compiler, style = glyph_fallbacks
    compiled = compiler.compile_view(
        SlideNumber().with_tokens({TextStyle: TextStyle.set(style)}),
        slide_number=12,
    )
    node = next(
        node
        for node in compiled.drawable.walk()
        if isinstance(node, DrawableText) and node.is_slide_number
    )
    assert node.requested_font == style.fallback_fonts[1]
    assert node.text == "12"
    output = tmp_path / "field-fallback.pptx"
    pptx.render(CompiledDeck.from_views(compiled), output)
    with ZipFile(output) as archive:
        root = ET.fromstring(archive.read("ppt/slides/slide1.xml"))
    (field,) = root.findall(".//{*}fld")
    assert field.get("type") == "slidenum"
    assert field.find(".//{*}latin").get("typeface") == "Second Face"


@pytest.mark.parametrize("weight", [400, 700])
@pytest.mark.parametrize("italic", [False, True])
def test_fixed_pitch_uses_resolved_file_metadata_not_the_requested_name(weight, italic):
    from deckkit._bundled_fonts import DefaultFontResolver

    resolver = DefaultFontResolver()
    mono = resolver.resolve(Font("Source Code Pro", weight, italic))
    sans = resolver.resolve(Font("Source Sans 3", weight, italic))
    assert mono.fixed_pitch is True and sans.fixed_pitch is False
    request = Font("Misleading Mono")
    standin = StandInFontResolver({request: sans.path}).resolve(request)
    assert standin.fixed_pitch is False
    assert standin.powerpoint_typeface.name == "Misleading Mono"


def test_svg_lists_local_and_generic_fallbacks_for_fixed_pitch():
    from xml.etree import ElementTree as ET

    from deckkit.views import Code, VStack

    layout = (
        Compiler(ClarityTheme())
        .compile_view(VStack(Code("iiiWWW"), Text("iiiWWW")))
        .drawable
    )

    def families(embed):
        root = ET.fromstring(svg.render(layout, embed_fonts=embed))
        return [n.get("font-family") for n in root.findall(".//{*}text")]

    assert families(False) == ["'Source Code Pro', monospace", "'Source Sans 3'"]
    embedded = families(True)
    assert [value.split(", ", 1)[1] for value in embedded] == families(False)


def test_embedded_aliases_are_stable_across_exports_and_distinct_between_faces():
    from xml.etree import ElementTree as ET

    from deckkit.views import Code, VStack

    compiler = Compiler(ClarityTheme())

    def aliases(view):
        root = ET.fromstring(
            svg.render(compiler.compile_view(view).drawable, embed_fonts=True)
        )
        return [n.get("font-family").split(", ")[0] for n in root.findall(".//{*}text")]

    (code,) = aliases(Code("a"))
    (body,) = aliases(Text("b"))
    assert body != code
    assert aliases(VStack(Text("hello"), Code("world"))) == [body, code]


def test_sample_matches_the_actual_resolved_face_for_each_fallback_run(glyph_fallbacks):
    compiler, style = glyph_fallbacks
    scene = compiler.compile_view(Text("A→A").font(style), inspect=True).inspect()
    samples = scene.layout.font_samples()
    assert [s.resolved.family for s in samples] == [
        "Primary Face",
        "First Face",
        "Primary Face",
    ]
    assert "".join(s.text for s in samples) == "A→A"


@pytest.mark.parametrize("length,expected", [(8, None), (32, True), (34, True)])
def test_font_discovery_needs_only_the_fixed_post_header(tmp_path, length, expected):
    from struct import pack_into, unpack_from

    from deckkit._bundled_fonts import DefaultFontResolver

    face = DefaultFontResolver().resolve(Font("Source Code Pro"))
    data = bytearray(Path(face.path).read_bytes())
    count = unpack_from(">H", data, 4)[0]
    directory = next(
        i for i in range(12, 12 + 16 * count, 16) if data[i : i + 4] == b"post"
    )
    pack_into(">I", data, directory + 12, length)
    (tmp_path / "test.ttf").write_bytes(data)
    discovered = SystemFontResolver((tmp_path,)).resolve(Font("Source Code Pro"))
    assert discovered.fixed_pitch is expected


def test_explicit_and_fallback_faces_produce_the_same_line_box():
    from deckkit.measurement import StyledTextLine, StyledTextSpan, layout_styled_text

    compiler = Compiler(ClarityTheme())
    mono = Font("Source Code Pro")
    sans = Font("Source Sans 3")

    def measure(second, fallbacks):
        line = StyledTextLine(
            (
                StyledTextSpan("A", mono, pt(21), 1.1, "#000000"),
                StyledTextSpan(
                    "Ɓ", second, pt(20), 1.1, "#000000", fallback_fonts=fallbacks
                ),
            )
        )
        return layout_styled_text(
            PillowMeasurer(), compiler.font_resolver, (line,), pt(200), "verbatim"
        ).lines[0]

    automatic = measure(mono, (sans,))
    explicit = measure(sans, ())
    assert automatic.runs[-1].font == explicit.runs[-1].font
    assert automatic.height == explicit.height
    assert automatic.baseline == explicit.baseline


def test_verbatim_shaping_is_reused_across_proposals(make_font, monkeypatch):
    from deckkit import _font_metrics

    request = Font("Intrinsic advances")
    face = FileFontResolver({request: str(make_font(request.family))}).resolve(request)
    calls = []
    shape = _font_metrics._shape

    def track(text, font):
        calls.append(text)
        return shape(text, font)

    monkeypatch.setattr(_font_metrics, "_shape", track)
    for width in (10, 100, 200):
        metrics = PillowMeasurer.measure("AA", face, pt(20), pt(width), flow="verbatim")
        assert metrics.width == pt(24)
        assert metrics.carets == (0, 12, 24)
    assert calls == ["AA"]


@pytest.mark.parametrize("margin", [-1e-4, -1e-8, 0, 1])
def test_plain_and_styled_words_share_wrapping_and_shaping(font, margin):
    from deckkit.measurement import StyledTextLine, StyledTextSpan, layout_styled_text

    request = Font("Fixture")
    resolver = FileFontResolver({request: font})
    face = resolver.resolve(request)
    size = pt(20)
    measure = PillowMeasurer.measure
    exact = measure("A A", face, size, pt(100), flow="verbatim").width
    limit = exact + pt(margin)
    text = " A   A \n\n A"
    plain = measure(text, face, size, limit)
    lines = tuple(
        StyledTextLine((StyledTextSpan(line, request, size, 1.1, "#000000"),))
        for line in text.split("\n")
    )
    styled = layout_styled_text(PillowMeasurer(), resolver, lines, limit, "wrapped")
    assert plain.lines == tuple(
        "".join(run.text for run in line.runs) for line in styled.lines
    )
    assert plain.width == styled.width
    assert plain.height.points == pytest.approx(styled.height.points)
    assert len(plain.lines) == (4 if margin < -1e-6 else 3)


def test_discarded_spaces_do_not_require_unused_faces(compiler):
    from deckkit.views import TextLine, TextSpan

    def line(space):
        ignored = TextSpan(space, style=SpanStyle(face=Font("Missing")))
        return Text(TextLine(ignored, "peak ", ignored, "40\u00a0MB", ignored))

    result = compiler.compile_view(line(" "))
    assert result.drawable.children[0].metrics.lines == ("peak 40\u00a0MB",)
    with pytest.raises(FontNotFoundError, match="Missing"):
        compiler.compile_view(line("\u00a0"))


def test_cached_shaping_respects_current_warning_filters(make_font):
    import warnings

    request = Font("Incomplete")
    face = FileFontResolver({request: str(make_font(request.family))}).resolve(request)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        PillowMeasurer.measure("→", face, pt(20), pt(80), flow="verbatim")
        warnings.simplefilter("error")
        with pytest.raises(UserWarning, match="Incomplete.*missing glyphs.*→"):
            PillowMeasurer.measure("→", face, pt(20), pt(110))


def test_wrapped_words_share_kerning_and_carets_with_the_rendered_line(make_font):
    from fontTools.feaLib.builder import addOpenTypeFeaturesFromString
    from fontTools.ttLib import TTFont

    from deckkit.measurement import StyledTextLine, StyledTextSpan, layout_styled_text

    request = Font("Kerned separator")
    path = make_font(request.family)
    with TTFont(path) as font:
        addOpenTypeFeaturesFromString(font, "feature kern { pos space A -100; } kern;")
        font.save(path)
    resolver = FileFontResolver({request: str(path)})
    measurer = PillowMeasurer()
    face = resolver.resolve(request)
    assert measurer.measure("A A", face, pt(20), pt(29)).lines == ("A A",)
    assert measurer.measure("A A", face, pt(20), pt(27)).lines == ("A", "A")
    line = StyledTextLine(
        (
            StyledTextSpan("A   ", request, pt(20), 1.1, "#000000"),
            StyledTextSpan("A", request, pt(20), 1.1, "#ff0000"),
        )
    )
    measured = layout_styled_text(measurer, resolver, (line,), pt(29), "wrapped")
    (row,) = measured.lines
    assert row.width == pt(28)
    assert row.source_offsets == (1, 2, 5)
    assert row.runs[-1].x == pt(16)


def test_non_latin_prefix_preserves_latin_shaping_and_logical_offsets(make_font):
    from fontTools.feaLib.builder import addOpenTypeFeaturesFromString
    from fontTools.ttLib import TTFont

    from deckkit._characters import script_ranges

    request = Font("Several scripts")
    path = make_font(request.family, extra_advances={"Α": 600})
    with TTFont(path) as font:
        addOpenTypeFeaturesFromString(
            font, "languagesystem latn dflt; feature kern { pos A A -100; } kern;"
        )
        font.save(path)
    face = FileFontResolver({request: str(path)}).resolve(request)
    result = PillowMeasurer.measure("Α AA", face, pt(20), pt(41), flow="verbatim")
    assert result.carets == (0, 12, 18, 28, 40)
    assert PillowMeasurer.measure("Α AA", face, pt(20), pt(41)).lines == ("Α AA",)
    assert list(script_ranges(" (Ά) AA")) == [(0, 6), (6, 8)]


@pytest.mark.parametrize("wrapped", [True, False])
def test_coverage_warnings_belong_to_accepted_lines(make_font, wrapped):
    from deckkit.measurement import StyledTextLine, StyledTextSpan, layout_styled_text

    class Delegating(PillowMeasurer):
        def measure(self, *args):
            return super().measure(*args)

    measurer = Delegating() if wrapped else PillowMeasurer()
    request = Font("Missing middle")
    resolver = FileFontResolver({request: str(make_font(request.family))})
    face = resolver.resolve(request)
    text = "A A A A A A A → A A A A A A A"
    with pytest.warns(UserWarning, match="missing glyphs in '→'") as warnings:
        PillowMeasurer.measure(text, face, pt(20), pt(13))
    assert len(warnings) == 1
    span = StyledTextSpan(text, request, pt(20), 1.1, "#000000")
    with pytest.warns(UserWarning, match="missing glyphs in '→'") as warnings:
        layout_styled_text(
            measurer, resolver, (StyledTextLine((span,)),), pt(13), "wrapped"
        ).check_coverage()
    assert len(warnings) == 1


def test_canvas_coverage_warns_only_for_painted_legend_lines():
    from deckkit.charts import Chart, Legend, LegendEntry, RuleMark
    from deckkit.themes import Color

    legend = Legend(
        position="top",
        entries=(LegendEntry("a b c d e f g ❄ h i j k l m n", Color("#dd0000")),),
    )
    chart = Chart(RuleMark(y=1), x_axis=None, y_axis=None, legend=legend).frame(
        width=pt(65), height=pt(700)
    )
    with pytest.warns(UserWarning, match="missing glyphs.*❄") as warnings:
        Compiler(ClarityTheme()).compile_view(chart)
    assert len(warnings) == 1


def test_negative_kern_does_not_produce_negative_selection_extents(make_font):
    from fontTools.feaLib.builder import addOpenTypeFeaturesFromString
    from fontTools.ttLib import TTFont

    from deckkit.drawables import DrawableRectangle

    request = Font("Overlapping separator")
    path = make_font(request.family)
    with TTFont(path) as font:
        addOpenTypeFeaturesFromString(font, "feature kern { pos space A -325; } kern;")
        font.save(path)
    resolver = FileFontResolver({request: str(path)})
    face = resolver.resolve(request)
    result = PillowMeasurer.measure("A A", face, pt(20), pt(30), flow="verbatim")
    assert result.carets == (0, 12, 12, 23.5)
    compiler = Compiler(ClarityTheme(font=request), font_resolver=resolver)
    drawing = compiler.compile_view(
        Text("A A").font(size=pt(20)).highlight(" ")
    ).drawable
    boxes = [r.bounds for r in drawing.walk() if isinstance(r, DrawableRectangle)]
    assert boxes and all(box.width >= pt(0) for box in boxes)

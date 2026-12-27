from dataclasses import dataclass
from io import BytesIO
from pathlib import PurePosixPath
from struct import unpack_from
from xml.etree import ElementTree as ET
from zipfile import ZipFile

import pytest
from fontTools.ttLib import TTCollection, TTFont
from pptx import Presentation

from deckkit import Deck
from deckkit.animation import SlideTimeline
from deckkit.fonts import (
    EmbeddedFont,
    FileFontResolver,
    Font,
    FontEmbeddingError,
    FontFile,
    StandInFontResolver,
    SystemFontResolver,
)
from deckkit.themes import BodyTextStyle, ClarityTheme, CodeFont, Typography
from deckkit.units import pt
from deckkit.views import Context, Slide, Text, View, VStack


@dataclass(frozen=True)
class FontSlide(Slide):
    request: Font

    def body(self, context):
        return Text("AAA").font(Typography(self.request, pt(30)))


def test_default_fonts_are_resolved_offline_and_embedded_across_builds(
    monkeypatch, tmp_path
):
    def unexpected_system_lookup(self, source):
        pytest.fail(f"Unexpected system font lookup for {source}")

    monkeypatch.setattr(SystemFontResolver, "resolve", unexpected_system_lookup)

    class BuildSlide(Slide):
        def timeline(self) -> SlideTimeline:
            return SlideTimeline.steps(2)

        def body(self, context: Context) -> View:
            code_font = Font(context.environment[CodeFont].family, "bold", italic=True)
            return VStack(
                Text("Results").font(BodyTextStyle),
                Text("return 42").font(Typography(code_font, pt(16)))
                if context.state["step"]
                else None,
            )

    output = tmp_path / "default-fonts.pptx"
    Deck([BuildSlide()], theme=ClarityTheme()).write_pptx(output)

    with ZipFile(output) as archive:
        root = ET.fromstring(archive.read("ppt/presentation.xml"))
        assert {
            entry[0].get("typeface"): [style.tag.split("}")[1] for style in entry[1:]]
            for entry in root.findall("./{*}embeddedFontLst/{*}embeddedFont")
        } == {"Source Sans 3": ["regular"], "Source Code Pro": ["boldItalic"]}


def test_deck_packages_open_type_faces_for_each_powerpoint_style(make_font, tmp_path):
    family = "DeckKit Document"
    semibold = "DeckKit Document SemiBold"
    regular = make_font(family)
    bold = make_font(family, weight=700, fs_type=0x108)
    italic = make_font(family, italic=True, fs_type=4)
    bold_italic = make_font(family, weight=700, italic=True)
    semi_file = make_font(family, weight=600, legacy_family=semibold)
    collection_path = tmp_path / "collection.ttc"
    collection = TTCollection()
    with TTFont(regular) as regular_face, TTFont(semi_file) as semi_face:
        collection.fonts = [regular_face, semi_face]
        collection.save(collection_path)
    collection_face = FontFile(str(collection_path), index=1)
    regular_request = Font(family)
    semi_request = Font(family, 600)
    # Regular temporarily measures with a stand-in, while its intended face is
    # available to the final export. The SemiBold slide measures the actual face.
    resolver = StandInFontResolver(
        {regular_request: str(semi_file)},
        fallback=FileFontResolver({semi_request: collection_face}),
    )
    deck = Deck(
        [FontSlide(regular_request), FontSlide(semi_request)], theme=ClarityTheme()
    )
    output = tmp_path / "portable.pptx"
    deck.write_pptx(
        output,
        font_resolver=resolver,
        embed_fonts=True,
        embedded_fonts=[
            EmbeddedFont(family, regular, bold, italic, bold_italic),
        ],
    )
    presentation = Presentation(output)
    assert [
        slide.shapes[0].text_frame.paragraphs[0].runs[0].font.name
        for slide in presentation.slides
    ] == [family, semibold]

    rel_ns = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
    with ZipFile(output) as archive:
        root = ET.fromstring(archive.read("ppt/presentation.xml"))
        assert root.get("embedTrueTypeFonts") == "1"
        assert root.get("saveSubsetFonts") == "0"
        rels = ET.fromstring(archive.read("ppt/_rels/presentation.xml.rels"))
        targets = {
            rel.attrib["Id"]: rel.attrib["Target"]
            for rel in rels
            if rel.get("Type") == f"{rel_ns}/font"
        }
        assert len(targets) == 5
        content_types = ET.fromstring(archive.read("[Content_Types].xml"))
        defaults = {
            element.attrib["Extension"]: element.attrib["ContentType"]
            for element in content_types.findall("./{*}Default")
        }
        overrides = {
            element.attrib["PartName"]: element.attrib["ContentType"]
            for element in content_types.findall("./{*}Override")
        }
        assert all(
            overrides.get(f"/ppt/{target}", defaults.get("fntdata"))
            == "application/x-fontdata"
            for target in targets.values()
        )

        entries = root.findall("./{*}embeddedFontLst/{*}embeddedFont")
        assert [entry[0].get("typeface") for entry in entries] == [family, semibold]
        assert [style.tag.split("}")[1] for style in list(entries[0])[1:]] == [
            "regular",
            "bold",
            "italic",
            "boldItalic",
        ]
        for entry, file_paths in (
            (entries[0], (regular, bold, italic, bold_italic)),
            (entries[1], (None,)),
        ):
            typeface = entry[0].get("typeface")
            for style, path in zip(list(entry)[1:], file_paths):
                target = targets[style.attrib[f"{{{rel_ns}}}id"]]
                blob = archive.read(str(PurePosixPath("ppt", target)))
                size, font_size, version, flags = unpack_from("<4I", blob)
                assert size == len(blob)
                assert (version, flags) == (0x00020001, 0)
                assert unpack_from("<H", blob, 34) == (0x504C,)
                padding, family_size = unpack_from("<HH", blob, 80)
                assert padding == 0
                assert blob[84 : 84 + family_size].decode("utf-16le") == typeface
                payload = blob[-font_size:]
                if path is not None:
                    assert payload == path.read_bytes()
                with TTFont(BytesIO(payload)) as extracted:
                    assert extracted["name"].getDebugName(1) == typeface
                    assert unpack_from("<I", blob, 60) == (
                        extracted["head"].checkSumAdjustment,
                    )
                    assert unpack_from("<H", blob, 32) == (extracted["OS/2"].fsType,)
                    if typeface == semibold:
                        assert extracted["OS/2"].usWeightClass == 600


@pytest.mark.parametrize("embed_fonts", [False, True])
def test_pptx_embeds_used_custom_faces_only_when_requested(
    make_font, tmp_path, embed_fonts
):
    request = Font("DeckKit Custom")
    used = make_font(request.family)
    fallback_request = Font("DeckKit Fallback")
    fallback = make_font(fallback_request.family, extra_advances={"B": 700})
    unused_request = Font("DeckKit Unused")
    unused = make_font(unused_request.family)
    resolver = FileFontResolver(
        {
            request: str(used),
            fallback_request: str(fallback),
            unused_request: str(unused),
        }
    )

    class FallbackSlide(Slide):
        def body(self, context: Context) -> View:
            return Text("AB").font(
                Typography(request, pt(30), fallback_fonts=(fallback_request,))
            )

    output = tmp_path / "custom.pptx"
    Deck([FallbackSlide()], theme=ClarityTheme()).write_pptx(
        output, font_resolver=resolver, embed_fonts=embed_fonts
    )

    with ZipFile(output) as archive:
        root = ET.fromstring(archive.read("ppt/presentation.xml"))
        entries = root.findall("./{*}embeddedFontLst/{*}embeddedFont")
        assert [entry[0].get("typeface") for entry in entries] == (
            [request.family, fallback_request.family] if embed_fonts else []
        )
        if embed_fonts:
            parts = [
                archive.read(name)
                for name in archive.namelist()
                if name.endswith(".fntdata")
            ]
            assert len(parts) == 2
            for source in (used, fallback):
                assert any(part.endswith(source.read_bytes()) for part in parts)


def test_pptx_reports_conflicting_resolved_faces(make_font, tmp_path):
    first, second = Font("First Request"), Font("Second Request")
    regular = make_font("Shared Typeface").rename(tmp_path / "first.ttf")
    alternate = make_font("Shared Typeface", extra_advances={"B": 800})
    resolver = FileFontResolver({first: str(regular), second: str(alternate)})
    output = tmp_path / "conflict.pptx"
    deck = Deck([FontSlide(first), FontSlide(second)], theme=ClarityTheme())
    with pytest.raises(FontEmbeddingError, match="Shared Typeface.*uses two faces"):
        deck.write_pptx(output, font_resolver=resolver, embed_fonts=True)
    assert not output.exists()


def test_pptx_reports_restricted_resolved_face(make_font, tmp_path):
    request = Font("Restricted Face")
    restricted = make_font(request.family, fs_type=2)
    resolver = FileFontResolver({request: str(restricted)})
    output = tmp_path / "restricted.pptx"
    deck = Deck([FontSlide(request)], theme=ClarityTheme())
    with pytest.raises(FontEmbeddingError, match="forbid embedding"):
        deck.write_pptx(output, font_resolver=resolver, embed_fonts=True)
    assert not output.exists()


@pytest.mark.parametrize(
    ("embedding", "expected"),
    [
        ("restricted", "forbid embedding"),
        ("bitmap", "bitmap embedding only"),
        ("wrong_family", "do not match PowerPoint typeface"),
        ("duplicate", "Duplicate embedded PowerPoint typeface"),
        ("missing", "Cannot embed font"),
    ],
)
def test_pptx_rejects_unusable_font_configuration_before_writing(
    make_font, tmp_path, embedding, expected
):
    request = Font("DeckKit Document")
    valid = make_font(request.family)
    if embedding == "duplicate":
        fonts = [
            EmbeddedFont(request.family, regular=valid),
            EmbeddedFont(request.family.upper(), regular=valid),
        ]
    else:
        invalid = {
            "restricted": lambda: make_font(request.family, fs_type=2),
            "bitmap": lambda: make_font(request.family, fs_type=0x200),
            "wrong_family": lambda: make_font("Other Family"),
            "missing": lambda: tmp_path / "missing.ttf",
        }[embedding]()
        fonts = [EmbeddedFont(request.family, regular=invalid)]

    output = tmp_path / "blocked.pptx"
    deck = Deck([FontSlide(request)], theme=ClarityTheme())
    with pytest.raises(FontEmbeddingError, match=expected):
        deck.write_pptx(
            output,
            font_resolver=FileFontResolver({request: str(valid)}),
            embedded_fonts=fonts,
        )
    assert not output.exists()


def test_native_table_embeds_the_font_of_an_interword_space_at_a_wrap(tmp_path):
    from deckkit.themes import SpanStyle
    from deckkit.views.semantic import Table, TableColumn

    table = Table(
        ["hello gemm"],
        columns=[
            TableColumn(
                "ID",
                str,
                width=pt(120),
                cell=lambda s: Text(s).style(" ", SpanStyle(face=CodeFont)),
            )
        ],
        pptx="native",
    )
    output = tmp_path / "wrap.pptx"
    Deck([Slide(table)]).write_pptx(output)
    with ZipFile(output) as archive:
        root = ET.fromstring(archive.read("ppt/presentation.xml"))
        assert "Source Code Pro" in {
            entry[0].get("typeface")
            for entry in root.findall("./{*}embeddedFontLst/{*}embeddedFont")
        }


def test_native_chart_embeds_tick_font_even_when_every_label_is_thinned(tmp_path):
    from deckkit.charts import Axis, BarMark, Chart, value
    from deckkit.themes import ChartTickTextStyle

    labels = ["too long" * 10, "another long name" * 10]
    chart = (
        Chart(
            BarMark(labels, x=value("X", str), y=value("Y", len)),
            pptx="native",
            x_axis=Axis(),
            y_axis=None,
            legend=None,
        )
        .font(for_role=ChartTickTextStyle, face=CodeFont)
        .frame(width=pt(200), height=pt(200))
    )
    deck = Deck([Slide(chart)])
    assert not deck.inspect().slide(1).state().layout.font_samples()
    output = tmp_path / "ticks.pptx"
    deck.write_pptx(output)
    with ZipFile(output) as archive:
        root = ET.fromstring(archive.read("ppt/presentation.xml"))
        assert "Source Code Pro" in {
            entry[0].get("typeface")
            for entry in root.findall("./{*}embeddedFontLst/{*}embeddedFont")
        }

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
from deckkit.fonts import (
    EmbeddedFont,
    FileFontResolver,
    Font,
    FontEmbeddingError,
    FontFile,
    StandInFontResolver,
)
from deckkit.themes import ClarityTheme, Typography
from deckkit.units import pt
from deckkit.views import Slide, Text


@dataclass(frozen=True)
class FontSlide(Slide):
    request: Font

    def body(self, context):
        return Text("AAA").font(Typography(self.request, pt(30)))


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
        embedded_fonts=[
            EmbeddedFont(family, regular, bold, italic, bold_italic),
            EmbeddedFont(semibold, regular=collection_face),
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

import os
from pathlib import Path

import pytest

from deckkit import Compiler
from deckkit.fonts import FileFontResolver, Font
from deckkit.themes import ClarityTheme


@pytest.fixture
def font():
    candidates = [
        os.environ.get("DECKKIT_FONT", ""),
        "/System/Library/Fonts/Helvetica.ttc",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "C:/Windows/Fonts/arial.ttf",
    ]
    for candidate in candidates:
        if candidate and Path(candidate).is_file():
            return candidate
    pytest.fail("Set DECKKIT_FONT to a TrueType/OpenType font file")


@pytest.fixture
def compiler(font):
    return Compiler(
        ClarityTheme(),
        font_resolver=FileFontResolver(
            {Font("Source Sans 3"): font, Font("Source Code Pro"): font}
        ),
    )


@pytest.fixture
def gallery_compiler():
    from examples.render import gallery_deck

    return Compiler(gallery_deck().theme)


@pytest.fixture
def make_font(tmp_path):
    """Write a small TrueType face with controlled names and embedding flags."""
    from fontTools.fontBuilder import FontBuilder
    from fontTools.pens.ttGlyphPen import TTGlyphPen

    def make(
        family,
        *,
        weight=400,
        legacy_family=None,
        italic=False,
        fs_type=0,
        fs_selection=None,
        extra_advances=None,
    ):
        linked_family = legacy_family or family
        bold = weight == 700 and linked_family == family
        subfamily = (
            ("Bold " if bold else "") + ("Italic" if italic else "")
        ).strip() or "Regular"
        if fs_selection is None:
            fs_selection = (0x20 if bold else 0) | (1 if italic else 0)
        postscript_name = f"{linked_family}-{subfamily}".replace(" ", "")
        builder = FontBuilder(1000, isTTF=True)
        extra_advances = extra_advances or {}
        extra_glyphs = {
            ord(character): f"uni{ord(character):04X}" for character in extra_advances
        }
        builder.setupGlyphOrder([".notdef", "space", "A", *extra_glyphs.values()])
        builder.setupCharacterMap({32: "space", 65: "A", **extra_glyphs})
        pen = TTGlyphPen(None)
        empty = pen.glyph()
        pen.moveTo((40, 0))
        pen.lineTo((280, 720))
        pen.lineTo((530, 0))
        pen.closePath()
        visible = pen.glyph()
        builder.setupGlyf(
            {
                ".notdef": empty,
                "space": empty,
                "A": visible,
                **dict.fromkeys(extra_glyphs.values(), visible),
            }
        )
        builder.setupHorizontalMetrics(
            {
                ".notdef": (600, 0),
                "space": (300, 0),
                "A": (600, 40),
                **{
                    extra_glyphs[ord(character)]: (width, 40)
                    for character, width in extra_advances.items()
                },
            }
        )
        builder.setupHorizontalHeader(ascent=800, descent=-200)
        builder.setupNameTable(
            {
                "familyName": linked_family,
                "styleName": subfamily,
                "fullName": f"{linked_family} {subfamily}",
                "psName": postscript_name,
                "version": "Version 1.0",
                "typographicFamily": family,
            }
        )
        builder.setupOS2(
            usWeightClass=weight,
            fsType=fs_type,
            fsSelection=fs_selection,
            sTypoAscender=800,
            sTypoDescender=-200,
            usWinAscent=800,
            usWinDescent=200,
        )
        builder.setupHead(
            macStyle=(1 if fs_selection & 0x20 else 0) | (2 if italic else 0),
            created=3_786_912_000,
            modified=3_786_912_000,
        )
        builder.setupPost(italicAngle=-12 if italic else 0)
        path = tmp_path / f"{postscript_name}-{weight}-{fs_type}.ttf"
        builder.save(path)
        return path

    return make

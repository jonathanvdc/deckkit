"""Package full OpenType faces as Embedded OpenType parts in PowerPoint."""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from contextlib import nullcontext
from io import BytesIO
from os import PathLike
from pathlib import Path
from struct import Struct, pack
from typing import TYPE_CHECKING

from fontTools.ttLib import TTFont

from .._bundled_fonts import is_bundled_face
from ..drawables import Drawable, DrawableText
from ..drawables.chart import DrawableChart
from ..drawables.math import DrawableMath
from ..drawables.table import DrawableTable
from ..fonts import EmbeddedFont, FontEmbeddingError, FontFile, ResolvedFont
from ..structure import SlideLocation
from ._font_embedding import open_embeddable_font

if TYPE_CHECKING:
    from pptx.presentation import Presentation


# EOT 2.1 fixed header through Reserved4, followed by UTF-16LE name records.
_EOT_HEADER = Struct("<4I10sBBIHH11I")
_FONT_CONTENT_TYPE = "application/x-fontdata"
_FontUse = tuple[SlideLocation, int]
_FontKey = tuple[str, bool, bool]


def _faces(scene: Drawable) -> Iterable[ResolvedFont]:
    for node in scene.walk():
        if isinstance(node, DrawableText):
            yield node.font
        elif isinstance(node, DrawableMath):
            yield node.geometry.font
        elif isinstance(node, DrawableChart) and node.native_error is None:
            # Office draws its own ticks even when the preview thinned all
            # of them. Retain every face actually referenced by chart XML.
            data = node.data
            for style in (data.ticks, data.titles, data.legend_text, data.label_text):
                if style is not None:
                    yield style.font
        elif isinstance(node, DrawableTable):
            for cell in node.wrap_spaces:
                for space in cell:
                    if space is not None:
                        yield space.font


def collect_embedded_fonts(
    scenes: Iterable[tuple[SlideLocation, int, Drawable]],
    explicit: Sequence[EmbeddedFont],
    *,
    include_custom: bool,
) -> tuple[tuple[EmbeddedFont, ...], dict[_FontKey, _FontUse]]:
    """Collect measured faces for each typeface the caller has not supplied."""
    explicit_names = {font.typeface.casefold() for font in explicit}
    families: dict[str, tuple[str, dict[tuple[bool, bool], FontFile]]] = {}
    uses: dict[_FontKey, _FontUse] = {}
    for location, step, scene in scenes:
        for face in _faces(scene):
            typeface = face.powerpoint_typeface
            name_key = typeface.name.casefold()
            style = (typeface.bold, typeface.italic)
            if name_key in explicit_names:
                uses.setdefault((name_key, *style), (location, step))
                continue
            if not include_custom and not is_bundled_face(face):
                continue
            uses.setdefault((name_key, *style), (location, step))
            _, styles = families.setdefault(name_key, (typeface.name, {}))
            source = FontFile(face.path, face.index)
            previous = styles.setdefault(style, source)
            if previous != source:
                style_name = ("Bold " if typeface.bold else "") + (
                    "Italic" if typeface.italic else ""
                )
                with location.context(step):
                    raise FontEmbeddingError(
                        f"PowerPoint typeface {typeface.name!r} ({style_name.strip() or 'Regular'}) "
                        f"uses two faces: {previous.path!r} (index {previous.index}) and "
                        f"{source.path!r} (index {source.index}). "
                        "Select one with embedded_fonts or use distinct typeface names."
                    )
    fonts = (
        *explicit,
        *(
            EmbeddedFont(
                name,
                regular=faces.get((False, False)),
                bold=faces.get((True, False)),
                italic=faces.get((False, True)),
                bold_italic=faces.get((True, True)),
            )
            for name, faces in families.values()
        ),
    )
    return fonts, uses


def _font_part(source: FontFile | str | PathLike[str], typeface: str) -> bytes:
    path = Path(source.path if isinstance(source, FontFile) else source).expanduser()
    index = source.index if isinstance(source, FontFile) else 0

    with open_embeddable_font(path, index, allow_preview_print=True) as font:
        if "head" not in font or "name" not in font or "fvar" in font:
            raise FontEmbeddingError(
                f"{path}: PowerPoint embedding requires a static OpenType face"
            )
        names = font["name"]
        aliases = set()
        for record in names.names:
            if record.nameID in (1, 4):
                try:
                    aliases.add(record.toUnicode().casefold())
                except UnicodeError:
                    continue
        if typeface.casefold() not in aliases:
            raise FontEmbeddingError(
                f"{path}: font names do not match PowerPoint typeface {typeface!r}"
            )

        os2 = font["OS/2"]
        panose = Struct(">10B").pack(
            os2.panose.bFamilyType,
            os2.panose.bSerifStyle,
            os2.panose.bWeight,
            os2.panose.bProportion,
            os2.panose.bContrast,
            os2.panose.bStrokeVariation,
            os2.panose.bArmStyle,
            os2.panose.bLetterForm,
            os2.panose.bMidline,
            os2.panose.bXHeight,
        )
        records = bytearray()
        for name_id in (1, 2, 5, 4):
            name = (names.getDebugName(name_id) or "").encode("utf-16le")
            records.extend(pack("<HH", 0, len(name)))
            records.extend(name)
        records.extend(pack("<HH", 0, 0))  # Padding and empty document root string.

        font.reader.file.seek(0)
        payload: bytes = font.reader.file.read()
        checksum = font["head"].checkSumAdjustment
        if payload.startswith(b"ttcf"):
            buffer = BytesIO()
            font.save(buffer)
            payload = buffer.getvalue()
            buffer.seek(0)
            with TTFont(buffer, lazy=True) as extracted:
                checksum = extracted["head"].checkSumAdjustment
        if payload[:4] not in (b"\x00\x01\x00\x00", b"OTTO", b"true"):
            raise FontEmbeddingError(
                f"{path}: expected a TrueType or OpenType font file"
            )

        return (
            _EOT_HEADER.pack(
                _EOT_HEADER.size + len(records) + len(payload),
                len(payload),
                0x00020001,
                0,  # Uncompressed plaintext OpenType data.
                panose,
                1,  # DEFAULT_CHARSET
                int(bool(os2.fsSelection & 0x0001)),
                os2.usWeightClass,
                os2.fsType,
                0x504C,
                os2.ulUnicodeRange1,
                os2.ulUnicodeRange2,
                os2.ulUnicodeRange3,
                os2.ulUnicodeRange4,
                getattr(os2, "ulCodePageRange1", 0),
                getattr(os2, "ulCodePageRange2", 0),
                checksum,
                0,
                0,
                0,
                0,
            )
            + records
            + payload
        )


def embed_font_parts(
    presentation: Presentation,
    fonts: Sequence[EmbeddedFont],
    uses: Mapping[_FontKey, _FontUse],
) -> None:
    """Add the font list and the relationships to its font parts."""
    from pptx.opc.constants import RELATIONSHIP_TYPE as RT
    from pptx.opc.package import Part
    from pptx.oxml.ns import qn
    from pptx.oxml.xmlchemy import OxmlElement

    if not fonts:
        return
    part = presentation.part
    package = part.package
    names = set()
    font_list = OxmlElement("p:embeddedFontLst")
    for font in fonts:
        name = font.typeface.casefold()
        if name in names:
            raise FontEmbeddingError(
                f"Duplicate embedded PowerPoint typeface {font.typeface!r}"
            )
        names.add(name)
        item = OxmlElement("p:embeddedFont")
        family = OxmlElement("p:font")
        family.set("typeface", font.typeface)
        item.append(family)
        for style, bold, italic, source in (
            ("regular", False, False, font.regular),
            ("bold", True, False, font.bold),
            ("italic", False, True, font.italic),
            ("boldItalic", True, True, font.bold_italic),
        ):
            if source is None:
                continue
            use = uses.get((name, bold, italic))
            with use[0].context(use[1]) if use is not None else nullcontext():
                blob = _font_part(source, font.typeface)
            path = package.next_partname("/ppt/fonts/font%d.fntdata")
            font_part = Part(path, _FONT_CONTENT_TYPE, package, blob)
            child = OxmlElement(f"p:{style}")
            child.set(qn("r:id"), part.relate_to(font_part, RT.FONT))
            item.append(child)
        font_list.append(item)

    root = presentation.element
    root.insert_element_before(
        font_list,
        "p:custShowLst",
        "p:photoAlbum",
        "p:custDataLst",
        "p:kinsoku",
        "p:defaultTextStyle",
        "p:modifyVerifier",
        "p:extLst",
    )
    root.set("embedTrueTypeFonts", "1")
    root.set("saveSubsetFonts", "0")

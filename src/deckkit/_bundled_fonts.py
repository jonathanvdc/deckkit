"""Pinned fonts used by the default Clarity theme."""

from pathlib import Path

from .fonts import (
    FileFontResolver,
    Font,
    PptxTypeface,
    ResolvedFont,
    SystemFontResolver,
)

SOURCE_SANS = Font("Source Sans 3")
SOURCE_CODE = Font("Source Code Pro")
STIX_MATH = Font("STIX Two Math")

_DIRECTORY = Path(__file__).resolve().with_name("_font_assets")
_FILES = {
    Font(family.family, weight, italic): str(_DIRECTORY / f"{stem}-{style}.ttf")
    for family, stem in ((SOURCE_SANS, "SourceSans3"), (SOURCE_CODE, "SourceCodePro"))
    for weight, italic, style in (
        (400, False, "Regular"),
        (700, False, "Bold"),
        (400, True, "It"),
        (700, True, "BoldIt"),
    )
}
_FILES[STIX_MATH] = str(_DIRECTORY / "STIXTwoMath-Regular.ttf")
_TYPEFACES = {
    path: PptxTypeface(font.family, font.numeric_weight == 700, font.italic)
    for font, path in _FILES.items()
}
_REQUESTS = {
    (font.family.casefold(), font.numeric_weight, font.italic): font for font in _FILES
}
_FILES_RESOLVER = FileFontResolver(_FILES)


class DefaultFontResolver:
    """Use the packaged faces first, then resolve other faces on the system."""

    def __init__(self) -> None:
        self._system = SystemFontResolver()

    def resolve(self, source: Font) -> ResolvedFont:
        bundled = _REQUESTS.get(
            (source.family.casefold(), source.numeric_weight, source.italic)
        )
        if bundled is not None:
            return _FILES_RESOLVER.resolve(bundled)
        return self._system.resolve(source)


def is_bundled_face(face: ResolvedFont) -> bool:
    """Check that the resolved file is bundled with its original typeface."""
    return face.index == 0 and _TYPEFACES.get(face.path) == face.powerpoint_typeface

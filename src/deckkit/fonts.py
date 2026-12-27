"""Font requests and deterministic discovery of installed font faces."""

from __future__ import annotations

import os
import sys
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, replace
from functools import lru_cache
from os import PathLike
from pathlib import Path
from types import MappingProxyType
from typing import Literal, Protocol

from fontTools.ttLib import TTFont, TTLibError
from PIL import ImageFont


@dataclass(frozen=True)
class Font:
    family: str
    weight: Literal["regular", "bold"] | int = "regular"
    italic: bool = False

    def __post_init__(self) -> None:
        if not self.family.strip():
            raise ValueError("Font family must not be empty")
        if self.weight not in ("regular", "bold") and (
            type(self.weight) is not int or not 1 <= self.weight <= 1000
        ):
            raise ValueError(
                "Font weight must be 'regular', 'bold', or an integer from 1 to 1000"
            )

    @property
    def numeric_weight(self) -> int:
        if self.weight == "regular":
            return 400
        if self.weight == "bold":
            return 700
        return self.weight


@dataclass(frozen=True)
class PptxTypeface:
    """The typeface name and style PowerPoint will request for editable text."""

    name: str
    bold: bool = False
    italic: bool = False

    def __post_init__(self) -> None:
        if not self.name.strip():
            raise ValueError("PowerPoint typeface must not be empty")


@dataclass(frozen=True)
class FontFile:
    path: str
    index: int = 0
    pptx_typeface: PptxTypeface | None = None

    def __post_init__(self) -> None:
        if self.index < 0:
            raise ValueError("Font face index must be nonnegative")


@dataclass(frozen=True)
class EmbeddedFont:
    """Files for the styles of one typeface used in a PowerPoint export."""

    typeface: str
    regular: FontFile | str | PathLike[str] | None = None
    bold: FontFile | str | PathLike[str] | None = None
    italic: FontFile | str | PathLike[str] | None = None
    bold_italic: FontFile | str | PathLike[str] | None = None

    def __post_init__(self) -> None:
        if not self.typeface.strip():
            raise ValueError("Embedded font typeface must not be empty")
        if all(
            face is None
            for face in (self.regular, self.bold, self.italic, self.bold_italic)
        ):
            raise ValueError("An embedded font requires at least one face")


@dataclass(frozen=True)
class ResolvedFont:
    path: str
    index: int
    family: str
    style: str
    bold: bool
    italic: bool
    pptx_typeface: PptxTypeface | None = None
    weight: int | None = None
    typographic_family: str | None = None
    fixed_pitch: bool | None = None
    """The resolved face's fixed-pitch declaration, if available."""

    @property
    def numeric_weight(self) -> int:
        return self.weight if self.weight is not None else (700 if self.bold else 400)

    @property
    def preferred_family(self) -> str:
        """Typographic family for measurement and CSS, falling back to the legacy name."""
        return self.typographic_family or self.family

    @property
    def powerpoint_typeface(self) -> PptxTypeface:
        return self.pptx_typeface or PptxTypeface(self.family, self.bold, self.italic)


class FontNotFoundError(ValueError):
    pass


class FontEmbeddingError(ValueError):
    """A font cannot be packaged for the requested export."""


class FontResolver(Protocol):
    def resolve(self, source: Font) -> ResolvedFont: ...


_STYLE_LINKS = {
    "regular": (False, False),
    "roman": (False, False),
    "normal": (False, False),
    "book": (False, False),
    "bold": (True, False),
    "italic": (False, True),
    "oblique": (False, True),
    "bold italic": (True, True),
    "bold oblique": (True, True),
}


@lru_cache(maxsize=2048)
def _face(path: str, index: int) -> ResolvedFont:
    face = ImageFont.truetype(path, 16, index=index)
    family, style = face.getname()
    if not family or not style:
        raise ValueError(f"Font lacks family/style metadata: {path}")
    normalized = style.casefold()
    default_face = ResolvedFont(
        path,
        index,
        family,
        style,
        "bold" in normalized,
        "italic" in normalized or "oblique" in normalized,
    )
    try:
        with TTFont(path, fontNumber=index, lazy=True) as font:
            # isFixedPitch occupies bytes 12..15 in the common post
            # header. Avoid parsing every glyph name during discovery.
            header = font.getTableData("post") if "post" in font else b""
            if len(header) >= 16:
                default_face = replace(
                    default_face, fixed_pitch=bool(int.from_bytes(header[12:16], "big"))
                )
            if "OS/2" not in font or "name" not in font:
                return default_face
            names = font["name"]
            os2 = font["OS/2"]
            legacy_family = names.getDebugName(1) or family
            italic = bool(os2.fsSelection & 0x0201) or default_face.italic
            bold = bool(os2.fsSelection & 0x0020)
            linked_style = (names.getDebugName(2) or "").casefold()
            linked_bold, linked_italic = _STYLE_LINKS.get(linked_style, (bold, italic))
            return replace(
                default_face,
                bold=bold,
                italic=italic,
                pptx_typeface=PptxTypeface(legacy_family, linked_bold, linked_italic),
                weight=os2.usWeightClass,
                typographic_family=names.getDebugName(16),
            )
    except TTLibError as error:
        raise ValueError(f"Cannot read font metadata: {path}") from error


def _system_directories() -> tuple[Path, ...]:
    home = Path.home()
    if sys.platform == "darwin":
        return (
            home / "Library/Fonts",
            Path("/Library/Fonts"),
            Path("/System/Library/Fonts"),
        )
    if sys.platform == "win32":
        return (
            Path(os.environ.get("LOCALAPPDATA", str(home))) / "Microsoft/Windows/Fonts",
            Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts",
        )
    return (
        home / ".fonts",
        Path(os.environ.get("XDG_DATA_HOME", str(home / ".local/share"))) / "fonts",
        *(
            Path(p) / "fonts"
            for p in os.environ.get(
                "XDG_DATA_DIRS", "/usr/local/share:/usr/share"
            ).split(":")
        ),
    )


class SystemFontResolver:
    """Search standard font directories, or an explicitly supplied directory set.

    Exact family, weight and italic face matching; no substitution,
    synthetic styles or variable-axis instancing. First directory wins ties.
    """

    def __init__(self, directories: tuple[Path, ...] | None = None) -> None:
        self.directories = (
            directories if directories is not None else _system_directories()
        )
        self._faces: tuple[ResolvedFont, ...] | None = None
        self._cache: dict[Font, ResolvedFont] = {}

    def _discover(self) -> tuple[ResolvedFont, ...]:
        if self._faces is None:
            faces = []
            for directory in self.directories:
                for path in sorted(directory.rglob("*")):
                    if path.suffix.lower() not in (".ttf", ".otf", ".ttc", ".otc"):
                        continue
                    count = 256 if path.suffix.lower() in (".ttc", ".otc") else 1
                    for index in range(count):
                        try:
                            faces.append(_face(str(path.resolve()), index))
                        except (OSError, ValueError):
                            break
            self._faces = tuple(faces)
        return self._faces

    def resolve(self, source: Font) -> ResolvedFont:
        if source in self._cache:
            return self._cache[source]
        if isinstance(source, Font):
            matches = [
                face
                for face in self._discover()
                if face.italic == source.italic and _matches_face(source, face)
            ]
            if not matches:
                raise FontNotFoundError(
                    f"Font {source.family!r} ({source.weight}, italic={source.italic}) "
                    "is not installed in the searched directories. Install it, configure FileFontResolver, "
                    "or supply a FontResolver. No font was substituted."
                )
            result = matches[0]
        else:
            raise TypeError('Expected Font("Family")')
        self._cache[source] = result
        return result


def _matches_face(request: Font, face: ResolvedFont) -> bool:
    family = request.family.casefold()
    typeface = face.powerpoint_typeface
    legacy_family = typeface.name.casefold()
    typographic_family = face.preferred_family.casefold()
    if request.numeric_weight == face.numeric_weight:
        return family in (face.family.casefold(), typographic_family, legacy_family)
    return (
        family == legacy_family
        and legacy_family != typographic_family
        and request.numeric_weight == (700 if typeface.bold else 400)
    )


def _font_key(request: Font) -> tuple[str, int, bool]:
    return request.family, request.numeric_weight, request.italic


_FILE_FONT_PATHS: ContextVar[dict[str, str] | None] = ContextVar(
    "_FILE_FONT_PATHS", default=None
)


@contextmanager
def _cache_file_font_paths() -> Iterator[None]:
    # Resolve symlinks again on the next compilation, even when a resolver
    # instance is shared by several compilations.
    token = _FILE_FONT_PATHS.set({})
    try:
        yield
    finally:
        _FILE_FONT_PATHS.reset(token)


def _file_font_path(path: str) -> str:
    paths = _FILE_FONT_PATHS.get()
    if paths is None:
        return str(Path(path).expanduser().resolve())
    path = os.fspath(path)
    if "~" in path:
        path = str(Path(path).expanduser())
    # Include the current working directory in the key for relative paths.
    # Keep any '..' components until after symlinks have been resolved.
    absolute = (
        path
        if os.name != "nt" and os.path.isabs(path)
        else os.path.join(os.getcwd(), path)
    )
    resolved = paths.get(absolute)
    if resolved is None:
        resolved = paths[absolute] = str(Path(absolute).resolve())
    return resolved


class FileFontResolver:
    """Resolve named requests using pinned files, without searching system fonts.

    Mapping keys may be logical aliases. Exports default to the loaded face's
    actual metadata. FontFile can specify a different PowerPoint typeface.
    """

    def __init__(self, files: Mapping[Font, FontFile | str]) -> None:
        self.files = MappingProxyType(
            {
                key: FontFile(value) if isinstance(value, str) else value
                for key, value in files.items()
            }
        )
        self._files: dict[tuple[str, int, bool], FontFile] = {}
        for request, location in self.files.items():
            key = _font_key(request)
            if self._files.setdefault(key, location) != location:
                raise ValueError(f"Multiple file mappings for {request!r}")

    def resolve(self, source: Font) -> ResolvedFont:
        try:
            location = self._files[_font_key(source)]
        except KeyError:
            raise FontNotFoundError(
                f"No file mapping for {source!r}; add it to FileFontResolver"
            ) from None
        try:
            face = _face(_file_font_path(location.path), location.index)
        except (OSError, ValueError) as error:
            raise FontNotFoundError(
                f"Cannot load {location.path!r}, face {location.index}"
            ) from error
        if location.pptx_typeface is not None:
            return replace(face, pptx_typeface=location.pptx_typeface)
        return face


class StandInFontResolver(FileFontResolver):
    """Measure explicit substitutions and preserve the requested PPTX typeface."""

    def __init__(
        self,
        files: Mapping[Font, FontFile | str],
        *,
        fallback: FontResolver | None = None,
    ) -> None:
        from ._bundled_fonts import DefaultFontResolver

        super().__init__(files)
        self._fallback = fallback if fallback is not None else DefaultFontResolver()

    def resolve(self, source: Font) -> ResolvedFont:
        location = self._files.get(_font_key(source))
        if location is None:
            return self._fallback.resolve(source)
        face = super().resolve(source)
        typeface = location.pptx_typeface or PptxTypeface(
            source.family, bold=source.numeric_weight == 700, italic=source.italic
        )
        return replace(face, pptx_typeface=typeface)

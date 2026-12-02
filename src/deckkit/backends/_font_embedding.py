"""OpenType embedding permissions shared by the two exporters."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from fontTools.ttLib import TTFont, TTLibError

from ..fonts import FontEmbeddingError


@contextmanager
def open_embeddable_font(
    path: str | Path, index: int = 0, *, allow_preview_print: bool = False
) -> Iterator[TTFont]:
    try:
        with TTFont(path, fontNumber=index, lazy=True, recalcTimestamp=False) as font:
            if "OS/2" not in font:
                raise FontEmbeddingError(
                    f"{path}: font lacks OS/2 embedding permissions"
                )
            os2 = font["OS/2"]
            flags = os2.fsType
            permission = flags & 0x000F
            if os2.version < 3:
                # Legacy versions allow multiple levels with the least restrictive
                # one taking precedence. Version 0 and 1 omit the higher flags.
                permission = next((bit for bit in (8, 4, 2, 1) if permission & bit), 0)
            if permission not in (0, 4, 8):
                raise FontEmbeddingError(f"{path}: font permissions forbid embedding")
            if os2.version >= 2 and flags & 0x0200:
                raise FontEmbeddingError(f"{path}: font permits bitmap embedding only")
            if permission == 4 and not allow_preview_print:
                raise FontEmbeddingError(
                    f"{path}: font permits Preview & Print embedding only"
                )
            yield font
    except (OSError, TTLibError) as error:
        raise FontEmbeddingError(f"Cannot embed font {str(path)!r}: {error}") from error

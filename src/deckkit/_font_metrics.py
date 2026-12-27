"""Measure glyphs and vertical metrics in a single resolved typeface."""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from functools import lru_cache
from pathlib import Path
from typing import Literal, Protocol
from warnings import warn

import uharfbuzz as hb
from PIL import ImageFont

from ._characters import (
    expand_tabs,
    word_parts,
)
from ._line_breaks import wrap_words
from .fonts import ResolvedFont
from .units import Length, pt, require_length

TextFlow = Literal["wrapped", "verbatim"]


@dataclass(frozen=True)
class MeasuredText:
    lines: tuple[str, ...]
    width: Length
    height: Length
    ascent: Length
    line_height: Length
    family: str
    style: str
    cap_height: Length | None = None
    descent: Length | None = None
    carets: tuple[float, ...] = field(default=(), compare=False, repr=False)

    def fragment(
        self, text: str, start: int, end: int, left: Length, width: Length
    ) -> MeasuredText:
        """Rebase the caret positions of a fragment without reshaping it."""
        return replace(
            self,
            lines=(text,),
            width=width,
            carets=tuple(c - left.points for c in self.carets[start : end + 1]),
        )

    @property
    def baseline(self) -> Length:
        """Distance from the top of a line to its baseline."""
        return baseline_offset(self.ascent, self.descent, self.line_height)

    def with_line_height(self, height: Length | None) -> MeasuredText:
        """Apply an exact line height while preserving the measured glyph metrics."""
        if height is None:
            return self
        return replace(self, line_height=height, height=height * len(self.lines))


def baseline_offset(ascent: Length, descent: Length | None, height: Length) -> Length:
    if descent is None:
        return ascent
    return ascent + (height - ascent - descent) / 2


class TextMeasurer(Protocol):
    """Measure in points. Verbatim text retains its intrinsic width.

    The optional carets on a single verbatim line give advances in points at
    character boundaries in the returned line after tab expansion, starting
    with zero and ending at the measured width.
    """

    def measure(
        self,
        text: str,
        face: ResolvedFont,
        size: Length,
        width: Length,
        line_spacing: float,
        flow: TextFlow = "wrapped",
    ) -> MeasuredText: ...


@lru_cache(maxsize=128)
def _shaping_font(path: str, index: int) -> hb.Font:
    return hb.Font(hb.Face(Path(path).read_bytes(), index))


def _shape(text: str, font: hb.Font) -> hb.Buffer:
    buffer = hb.Buffer()
    buffer.add_str(text)
    buffer.guess_segment_properties()
    hb.shape(font, buffer)
    return buffer


@lru_cache(maxsize=2048)
def missing_clusters(
    text: str, face: ResolvedFont
) -> tuple[frozenset[int], frozenset[int]]:
    if not text:
        return frozenset(), frozenset()
    glyphs = _shape(text, _shaping_font(face.path, face.index)).glyph_infos
    return (
        frozenset(glyph.cluster for glyph in glyphs),
        frozenset(glyph.cluster for glyph in glyphs if glyph.codepoint == 0),
    )


class PillowMeasurer:
    @staticmethod
    @lru_cache(maxsize=128)
    def _font(path: str, index: int, size: float) -> ImageFont.FreeTypeFont:
        return ImageFont.truetype(
            path, round(size * 4), index=index, layout_engine=ImageFont.Layout.BASIC
        )

    @staticmethod
    def measure(
        text: str,
        face: ResolvedFont,
        size: Length,
        width: Length,
        line_spacing: float = 1.1,
        flow: TextFlow = "wrapped",
    ) -> MeasuredText:
        require_length(size)
        require_length(width)

        def shape(value: str) -> MeasuredText:
            metrics, missing = _measure_line(value, face, size, line_spacing)
            if missing:
                warn(
                    f"Measured font {(metrics.family, metrics.style)} is missing glyphs in {value!r}",
                    stacklevel=2,
                )
            return metrics

        paragraphs = text.split("\n")
        if flow == "verbatim":
            rows = [
                shape(expand_tabs(row)[0] if "\t" in row else row) for row in paragraphs
            ]
            if len(rows) == 1:
                return rows[0]
        else:
            rows = []
            for paragraph in paragraphs:
                parts = (
                    (space, shape(" " if space else paragraph[a:b]))
                    for a, b, space in word_parts(paragraph)
                )
                for _, pieces in wrap_words(parts, width):
                    row = pieces[0] if pieces else shape("")
                    if len(pieces) > 1:
                        row = replace(
                            row,
                            lines=("".join(p.lines[0] for p in pieces),),
                            width=sum((p.width for p in pieces), pt(0)),
                            carets=(),
                        )
                    rows.append(row)
        return replace(
            rows[0],
            lines=tuple(row.lines[0] for row in rows),
            width=max(row.width for row in rows),
            height=rows[0].line_height * len(rows),
            carets=(),
        )


def _carets(value: str, font: hb.Font, size: Length) -> tuple[tuple[float, ...], bool]:
    if not value:
        return (0.0,), False
    buffer = _shape(value, font)
    missing = any(info.codepoint == 0 for info in buffer.glyph_infos)
    # Keep advances from a single shaping pass. Divide a multi-character
    # cluster across its source units in logical order.
    advances: dict[int, int] = {}
    for info, pos in zip(buffer.glyph_infos, buffer.glyph_positions):
        advances[info.cluster] = advances.get(info.cluster, 0) + pos.x_advance
    stops = sorted(advances) + [len(value)]
    total = 0
    carets = [0.0]
    for a, b in zip(stops, stops[1:]):
        for i in range(1, b - a + 1):
            carets.append(
                (total + advances[a] * i / (b - a)) * size.points / font.face.upem
            )
        total += advances[a]
    return tuple(carets), missing


@lru_cache(maxsize=2048)
def _measure_line(
    text: str, face: ResolvedFont, size: Length, line_spacing: float
) -> tuple[MeasuredText, bool]:
    """Intrinsic glyph advances are independent of the layout proposal."""
    font = PillowMeasurer._font(face.path, face.index, size.points)
    shaping_font = _shaping_font(face.path, face.index)
    carets, missing = _carets(text, shaping_font, size)
    ascent, descent = (v / 4 for v in font.getmetrics())
    line_height = (ascent + descent) * line_spacing
    family, style = font.getname()
    cap_height = shaping_font.get_metric_position(hb.OTMetricsTag.CAP_HEIGHT)
    if cap_height is None or cap_height <= 0:
        glyph = shaping_font.get_nominal_glyph(ord("H"))
        extents = shaping_font.get_glyph_extents(glyph) if glyph is not None else None
        cap_height = extents.y_bearing if extents is not None else None
    return MeasuredText(
        (text,),
        pt(carets[-1]),
        pt(line_height),
        pt(ascent),
        pt(line_height),
        family or face.family,
        style or "Regular",
        pt(cap_height * size.points / shaping_font.face.upem)
        if cap_height is not None and cap_height > 0
        else None,
        descent=pt(descent),
        carets=carets,
    ), missing

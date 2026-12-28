"""OpenType MATH metrics. All layout coordinates are local points, y down."""

from __future__ import annotations

from dataclasses import dataclass, replace
from functools import lru_cache
from math import ceil
from unicodedata import lookup, name

import uharfbuzz as hb

from .._font_metrics import _shape, _shaping_font
from ..fonts import ResolvedFont
from .expressions import Symbol


@dataclass(frozen=True)
class Glyph:
    index: int
    x: float
    y: float
    scale: float

    def shifted(self, dx: float, dy: float) -> Glyph:
        return replace(self, x=self.x + dx, y=self.y + dy)


@dataclass(frozen=True)
class GlyphRun:
    width: float
    ascent: float
    descent: float
    glyphs: tuple[Glyph, ...]
    italic: float = 0

    @property
    def height(self) -> float:
        return self.ascent + self.descent

    def shifted(self, x: float, y: float) -> tuple[Glyph, ...]:
        return tuple(g.shifted(x, y) for g in self.glyphs)


@lru_cache(maxsize=512)
def _italic(char: str) -> str:
    if char == "ϵ":
        return "𝜖"
    if char == "h":
        return "ℎ"
    glyph = name(char, "")
    for prefix in ("LATIN ", "GREEK "):
        if glyph.startswith(prefix):
            try:
                return lookup(
                    "MATHEMATICAL ITALIC " + glyph[len(prefix) :].replace("LETTER ", "")
                )
            except KeyError:
                break
    return char


def symbol_text(symbol: Symbol) -> str:
    if symbol.kind == "variable":
        return "".join(_italic(c) for c in symbol.value)
    return symbol.value


def math_font(face: ResolvedFont) -> hb.Font:
    font = _shaping_font(face.path, face.index)
    if not font.face.has_math_data:
        raise ValueError(
            f"{face.family} lacks an OpenType MATH table. Choose a mathematical face with MathFont."
        )
    return font


def _assemble(
    font: hb.Font, index: int, target: float
) -> tuple[tuple[int, float], ...]:
    """Stack bottom-to-top pieces, distributing overlap across extensible joins."""
    parts, _ = font.get_math_glyph_assembly(index, "ttb")
    extender = hb.OTMathGlyphPartFlags.EXTENDER
    minimum = font.get_math_min_connector_overlap("ttb")
    fixed = minimum + sum(
        p.full_advance - minimum for p in parts if not p.flags & extender
    )
    added = sum(p.full_advance - minimum for p in parts if p.flags & extender)
    if not parts or added <= 0:
        return ()
    count = max(0, ceil((target - fixed) / added))
    if count > 4096:
        raise ValueError("Mathematical delimiter exceeds the supported height")
    stack = [p for p in parts for _ in range(count if p.flags & extender else 1)]
    if len(stack) < 2:
        return ()
    overlap = min(
        min(p.end_connector_length, q.start_connector_length)
        for p, q in zip(stack, stack[1:])
    )
    overlap = max(
        minimum,
        min(overlap, (sum(p.full_advance for p in stack) - target) / (len(stack) - 1)),
    )
    offsets = []
    y = 0.0
    for part in stack:
        offsets.append((int(part.glyph), y))
        y -= part.full_advance - overlap
    return tuple(offsets)


def _run(font: hb.Font, glyphs: tuple[Glyph, ...], advance: float) -> GlyphRun:
    left = 0.0
    right = advance
    top, bottom = float("inf"), float("-inf")
    for glyph in glyphs:
        bounds = font.get_glyph_extents(glyph.index)
        if bounds is None:
            continue
        x = glyph.x + glyph.scale * bounds.x_bearing
        y = glyph.y - glyph.scale * bounds.y_bearing
        left = min(left, x)
        right = max(right, x + glyph.scale * bounds.width)
        top = min(top, y)
        bottom = max(bottom, y - glyph.scale * bounds.height)
    if top > bottom:
        top = bottom = 0.0
    italic = 0.0
    if len(glyphs) == 1:
        italic = glyphs[0].scale * font.get_math_glyph_italics_correction(
            glyphs[0].index
        )
    return GlyphRun(
        right - left,
        -top,
        bottom,
        tuple(g.shifted(-left, 0) for g in glyphs) if left else glyphs,
        italic,
    )


@dataclass(frozen=True)
class MathMetrics:
    face: ResolvedFont
    size: float

    @property
    def scale(self) -> float:
        return self.size / int(math_font(self.face).face.upem)

    def constant(self, key: hb.OTMathConstant) -> float:
        return float(math_font(self.face).get_math_constant(key)) * self.scale

    def percent(self, key: hb.OTMathConstant) -> float:
        return float(math_font(self.face).get_math_constant(key)) / 100

    def shape(self, text: str) -> GlyphRun:
        return _shape_run(self.face, self.scale, text)

    def vertical(self, value: str, minimum: float) -> GlyphRun:
        """Choose a larger glyph or assemble one without distorting its strokes."""
        font = math_font(self.face)
        natural = self.shape(value)
        if len(natural.glyphs) != 1 or natural.height >= minimum:
            return natural
        idx = natural.glyphs[0].index
        scale = self.scale
        target = minimum / scale
        variants = font.get_math_glyph_variants(idx, "ttb")
        pieces: tuple[tuple[int, float], ...] = ()
        if not variants or variants[-1].advance < target:
            pieces = _assemble(font, idx, target)
        if not pieces:
            if not variants:
                return natural
            selected = next((v for v in variants if v.advance >= target), variants[-1])
            pieces = ((selected.glyph, 0.0),)
        glyphs = tuple(Glyph(k, 0, y * scale, scale) for k, y in pieces)
        return _run(
            font, glyphs, max(font.get_glyph_h_advance(k) * scale for k, _ in pieces)
        )


@lru_cache(maxsize=4096)
def _shape_run(face: ResolvedFont, scale: float, text: str) -> GlyphRun:
    font = math_font(face)
    buffer = _shape(text, font)
    glyphs = []
    pen = 0.0
    for info, pos in zip(buffer.glyph_infos, buffer.glyph_positions):
        if not info.codepoint:
            raise ValueError(
                f"{face.family} has no math glyph for {text[info.cluster]!r}"
            )
        glyphs.append(
            Glyph(
                info.codepoint,
                pen + pos.x_offset * scale,
                -pos.y_offset * scale,
                scale,
            )
        )
        pen += pos.x_advance * scale
    return _run(font, tuple(glyphs), pen)

"""Measure glyphs and vertical metrics in a single resolved typeface."""

from __future__ import annotations

from collections.abc import Callable
from contextvars import ContextVar
from dataclasses import dataclass, field, replace
from functools import lru_cache
from itertools import accumulate
from pathlib import Path
from typing import Literal, Protocol
from warnings import warn

import uharfbuzz as hb
from PIL import ImageFont

from ._characters import expand_tabs, script_ranges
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

    A custom measurer can declare `monotone_sizes = True` when increasing
    font sizes never decreases verbatim advances, ascent, descent or leading.
    Otherwise font fitting checks candidates in descending order.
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


@dataclass(frozen=True)
class _Clusters:
    advances: tuple[tuple[int, int], ...]
    missing: frozenset[int]
    unsafe: frozenset[int]


@lru_cache(maxsize=128)
def _clusters(
    text: str, path: str, index: int, *, check_breaks: bool = False
) -> _Clusters:
    """Use the same glyph clusters for fallback, advances and carets."""
    font = _shaping_font(path, index)
    advances: dict[int, int] = {}
    missing: set[int] = set()
    unsafe: set[int] = set()
    for start, end in script_ranges(text):
        buffer = _shape(text[start:end], font)
        for info, pos in zip(buffer.glyph_infos, buffer.glyph_positions):
            cluster = start + info.cluster
            advances[cluster] = advances.get(cluster, 0) + pos.x_advance
            if check_breaks and info.flags & hb.GlyphFlags.UNSAFE_TO_BREAK:
                unsafe.add(cluster)
            if info.codepoint == 0:
                missing.add(cluster)
    return _Clusters(
        tuple(sorted(advances.items())), frozenset(missing), frozenset(unsafe)
    )


def covers_line(text: str, face: ResolvedFont) -> bool:
    """Whether a verbatim line can be displayed in a single resolved face."""
    value = expand_tabs(text)[0] if "\t" in text else text
    return not _clusters(value, face.path, face.index).missing


def missing_clusters(
    text: str, face: ResolvedFont
) -> tuple[frozenset[int], frozenset[int]]:
    result = _clusters(text, face.path, face.index)
    return frozenset(offset for offset, _ in result.advances), result.missing


# A custom measurer may delegate to the public PillowMeasurer.measure.
# Outside such a probe, that API reports missing glyphs immediately.
_probing: ContextVar[bool | None] = ContextVar("deckkit_missing_glyphs", default=None)


@dataclass(frozen=True)
class RunMeasurement:
    """Intrinsic measurements and deferred coverage for one shaped fragment."""

    metrics: MeasuredText
    missing_glyphs: bool = False

    @property
    def width(self) -> Length:
        return self.metrics.width

    def check_coverage(self) -> None:
        if self.missing_glyphs:
            if _probing.get() is not None:
                _probing.set(True)
                return
            result = self.metrics
            warn(
                f"Measured font {(result.family, result.style)} is missing glyphs in {result.lines[0]!r}",
                stacklevel=2,
            )


class PillowMeasurer:
    @property
    def monotone_sizes(self) -> bool:
        # Subclasses providing new metrics must make their own guarantee.
        return _builtin(self)

    @staticmethod
    @lru_cache(maxsize=128)
    def _font(path: str, index: int, size: float) -> ImageFont.FreeTypeFont:
        return ImageFont.truetype(
            path,
            max(1, round(size * 4)),
            index=index,
            layout_engine=ImageFont.Layout.BASIC,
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

        def shape(value: str) -> RunMeasurement:
            return _measure_line(value, face, size, line_spacing)

        paragraphs = text.split("\n")
        if flow == "verbatim":
            rows = [
                shape(expand_tabs(row)[0] if "\t" in row else row) for row in paragraphs
            ]
        else:
            rows = []
            for paragraph in paragraphs:
                rows.extend(
                    row
                    for _, row in wrap_words(
                        paragraph, width, lambda value, offsets: shape(value)
                    )
                )
        for row in rows:
            row.check_coverage()
        if flow == "verbatim" and len(rows) == 1:
            return rows[0].metrics
        return replace(
            rows[0].metrics,
            lines=tuple(row.metrics.lines[0] for row in rows),
            width=max(row.width for row in rows),
            height=rows[0].metrics.line_height * len(rows),
            carets=(),
        )


def _carets(
    clusters: _Clusters, length: int, size: Length, upem: int
) -> tuple[float, ...]:
    # Divide each shaped cluster over its source units in logical order.
    total = 0
    reversed_advance = False
    carets = [0.0]
    for i, (start, advance) in enumerate(clusters.advances):
        end = clusters.advances[i + 1][0] if i + 1 < len(clusters.advances) else length
        for count in range(1, end - start + 1):
            carets.append(
                (total + advance * count / (end - start)) * size.points / upem
            )
        total += advance
        reversed_advance |= advance < 0
    if reversed_advance:
        # Strong negative kerning (e.g. a narrow space) can move a pen
        # backwards. Keep logical selection intervals within the run.
        extent = max(0.0, carets[-1])
        return tuple(min(extent, right) for right in accumulate(carets, max))
    return tuple(carets)


@lru_cache(maxsize=2048)
def _measure_line(
    text: str, face: ResolvedFont, size: Length, line_spacing: float
) -> RunMeasurement:
    """Intrinsic glyph advances are independent of the layout proposal."""
    font = PillowMeasurer._font(face.path, face.index, size.points)
    shaping_font = _shaping_font(face.path, face.index)
    clusters = _clusters(text, face.path, face.index)
    carets = _carets(clusters, len(text), size, shaping_font.face.upem)
    ascent, descent = (v / 4 for v in font.getmetrics())
    line_height = (ascent + descent) * line_spacing
    family, style = font.getname()
    cap_height = shaping_font.get_metric_position(hb.OTMetricsTag.CAP_HEIGHT)
    if cap_height is None or cap_height <= 0:
        glyph = shaping_font.get_nominal_glyph(ord("H"))
        extents = shaping_font.get_glyph_extents(glyph) if glyph is not None else None
        cap_height = extents.y_bearing if extents is not None else None
    return RunMeasurement(
        MeasuredText(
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
        ),
        missing_glyphs=bool(clusters.missing),
    )


def _builtin(measurer: TextMeasurer) -> bool:
    return measurer.measure is PillowMeasurer.measure


def measure_run(
    measurer: TextMeasurer,
    text: str,
    face: ResolvedFont,
    size: Length,
    width: Length,
    line_spacing: float,
) -> RunMeasurement:
    """Probe a single expanded run. Only accepted rows report missing glyphs."""
    if _builtin(measurer):
        return _measure_line(text, face, size, line_spacing)
    token = _probing.set(False)
    try:
        metrics = measurer.measure(text, face, size, width, line_spacing, "verbatim")
        return RunMeasurement(metrics, missing_glyphs=bool(_probing.get()))
    finally:
        _probing.reset(token)


def monotone_sizes(measurer: TextMeasurer) -> bool:
    """Whether this measurer promises monotone metrics for verbatim text."""
    return getattr(measurer, "monotone_sizes", False) is True


def reusable_advances(
    measurer: TextMeasurer,
    text: str,
    face: ResolvedFont,
    size: Length,
    positions: tuple[int, ...],
) -> Callable[[int, int], Length] | None:
    """Exact substring advances when the shaping plan survives every cut.

    Restrict this shortcut to one ASCII script. A slice that loses its only
    Latin letters could select a different script during segment inference.
    """
    if not _builtin(measurer) or not text.isascii():
        return None
    script = any(c.isalpha() for c in text)
    if script and any(
        not any(c.isalpha() for c in text[a:b])
        for a, b in zip(positions, positions[1:])
    ):
        return None
    clusters = _clusters(text, face.path, face.index, check_breaks=True)
    if clusters.missing or not clusters.unsafe.isdisjoint(positions[1:-1]):
        return None
    # A cut inside a ligature is not a cluster boundary.
    if len(clusters.advances) != len(text) or any(v < 0 for _, v in clusters.advances):
        return None
    units = tuple(accumulate((v for _, v in clusters.advances), initial=0))
    upem = _shaping_font(face.path, face.index).face.upem

    def width(start: int, end: int) -> Length:
        return pt((units[end] - units[start]) * size.points / upem)

    return width

"""Real shaped font metrics behind a replaceable measurement interface."""

from __future__ import annotations

from bisect import bisect_right
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field, replace
from functools import lru_cache
from itertools import groupby
from pathlib import Path
from re import finditer
from typing import Literal, Protocol
from warnings import warn

import uharfbuzz as hb
from PIL import ImageFont

from ._characters import expand_tabs, grapheme_ends, logical_columns, span_ranges
from ._line_breaks import NO_BREAKS, BreakPoint, Breaks, RowMetrics, plan_rows
from .fonts import Font, FontResolver, ResolvedFont
from .units import Length, exceeds, pt, require_length

TextFlow = Literal["wrapped", "verbatim"]


@dataclass(frozen=True)
class StyledTextSpan:
    text: str
    font: Font
    size: Length
    line_spacing: float
    color: str
    background: str | None = None
    line_height: Length | None = None
    fallback_fonts: tuple[Font, ...] = ()
    underline: tuple[str, Length] | None = None
    strikethrough: tuple[str, Length] | None = None


@dataclass(frozen=True)
class StyledTextLine:
    spans: tuple[StyledTextSpan, ...]
    background: str | None = None


@dataclass(frozen=True)
class MeasuredTextRun:
    text: str
    x: Length
    width: Length
    metrics: MeasuredText
    font: ResolvedFont
    requested_font: Font
    font_size: Length
    color: str
    background: str | None
    explicit_typeface: bool = False
    underline: tuple[str, Length] | None = None
    strikethrough: tuple[str, Length] | None = None
    # Split runs and measurers without carets need the original shaping context.
    _piece: _TextPiece | None = field(default=None, repr=False, compare=False)
    _start: int = field(default=0, repr=False, compare=False)

    def sliced(self, start: int, end: int, measurer: TextMeasurer) -> MeasuredTextRun:
        """Retain shaped advances and original offsets when clipping a run."""
        if not 0 <= start <= end <= len(self.text):
            raise ValueError("Expected a source slice within this text run")
        if start == 0 and end == len(self.text):
            return self
        left = self.prefix_width(start, measurer)
        width = self.prefix_width(end, measurer) - left
        value = self.text[start:end]
        return replace(
            self,
            text=value,
            x=self.x + left,
            width=width,
            _start=self._start + start,
            metrics=self.metrics.fragment(value, start, end, left, width),
        )

    def prefix_width(self, count: int, measurer: TextMeasurer) -> Length:
        if (
            self._piece is not None
            and not self.metrics.carets
            and 0 < count < len(self.text)
        ):
            # A custom measurer without carets must see the original prefix,
            # including any kerned pairs that straddle a paint boundary.
            return self._piece.prefix_width(
                self._start + count, measurer
            ) - self._piece.prefix_width(self._start, measurer)
        return _prefix_width(
            self.text, self.font, self.font_size, self.metrics, count, measurer
        )


@dataclass(frozen=True)
class WrapSpace:
    """A shaped inter-word space omitted from paint at a soft wrap."""

    run: MeasuredTextRun
    source_end: int = field(compare=False)


@dataclass(frozen=True)
class MeasuredTextLine:
    runs: tuple[MeasuredTextRun, ...]
    width: Length
    height: Length
    baseline: Length
    background: str | None
    # A wrapped line omits the preceding inter-word space from paint and
    # geometry. Reflowable exports still need that space with its own style.
    wrap_space: WrapSpace | None = field(default=None, repr=False, compare=False)

    @property
    def indent(self) -> Length:
        return self.runs[0].x if self.runs else pt(0)

    def reflow_runs(self) -> Iterator[MeasuredTextRun]:
        """Runs in source order, including the separator trimmed by wrapping."""
        if self.wrap_space is not None:
            yield self.wrap_space.run
        yield from self.runs

    def glyph_runs(self) -> Iterator[MeasuredTextRun]:
        """Paint glyphs independently of highlight and decoration boundaries."""

        def shaping_key(run: MeasuredTextRun) -> tuple[int, str]:
            return id(run._piece or run), run.color

        for _, group in groupby(self.runs, shaping_key):
            first, *rest = group
            if not rest:
                yield first
                continue
            # Use the visible runs, not the complete source piece. The last
            # one may be truncated by a typing animation.
            text = first.text + "".join(run.text for run in rest)
            width = rest[-1].x + rest[-1].width - first.x
            metrics = replace(first.metrics, lines=(text,), width=width, carets=())
            yield replace(
                first,
                text=text,
                width=width,
                metrics=metrics,
                background=None,
                underline=None,
                strikethrough=None,
            )


@dataclass(frozen=True)
class MeasuredRichText:
    lines: tuple[MeasuredTextLine, ...]
    width: Length
    height: Length
    source_offsets: tuple[tuple[int, ...], ...] = field(
        default=(), repr=False, compare=False
    )
    logical_line_starts: tuple[int, ...] = field(default=(), repr=False, compare=False)
    empty_row_offsets: tuple[tuple[int, int], ...] = field(
        default=(), repr=False, compare=False
    )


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
        return _baseline_offset(self.ascent, self.descent, self.line_height)

    def with_line_height(self, height: Length | None) -> MeasuredText:
        """Apply an exact line height while preserving the measured glyph metrics."""
        if height is None:
            return self
        return replace(self, line_height=height, height=height * len(self.lines))


def _baseline_offset(ascent: Length, descent: Length | None, height: Length) -> Length:
    if descent is None:
        return ascent
    return ascent + (height - ascent - descent) / 2


class TextMeasurer(Protocol):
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
def _missing_clusters(
    text: str, face: ResolvedFont
) -> tuple[frozenset[int], frozenset[int]]:
    if not text:
        return frozenset(), frozenset()
    glyphs = _shape(text, _shaping_font(face.path, face.index)).glyph_infos
    return (
        frozenset(glyph.cluster for glyph in glyphs),
        frozenset(glyph.cluster for glyph in glyphs if glyph.codepoint == 0),
    )


def _font_runs(
    text: str, source: StyledTextSpan, resolver: FontResolver, font_sample: str
) -> Iterator[tuple[str, Font, ResolvedFont]]:
    primary = resolver.resolve(source.font)
    if not source.fallback_fonts or not text:
        yield text, source.font, primary
        return

    if font_sample:
        # A live field can only carry one typeface, even if its value changes.
        for request in (source.font, *source.fallback_fonts):
            face = resolver.resolve(request)
            if not _missing_clusters(font_sample, face)[1]:
                yield text, request, face
                return
        yield text, source.font, primary
        return

    clusters, missing = _missing_clusters(text, primary)
    if not missing:
        yield text, source.font, primary
        return

    # Split only at boundaries shared by HarfBuzz and Unicode grapheme clusters.
    boundaries = [0]
    boundaries.extend(i for i in grapheme_ends(text) if i < len(text) and i in clusters)
    boundaries.append(len(text))
    missing_starts = iter(sorted(missing))
    next_missing = next(missing_starts, len(text))
    run_start = 0
    current = (source.font, primary)
    for start, end in zip(boundaries, boundaries[1:]):
        selected = (source.font, primary)
        if next_missing < end:
            while next_missing < end:
                next_missing = next(missing_starts, len(text))
            for request in source.fallback_fonts:
                face = resolver.resolve(request)
                if not _missing_clusters(text[start:end], face)[1]:
                    selected = (request, face)
                    break
        if start == 0:
            current = selected
        elif current != selected:
            yield text[run_start:start], *current
            run_start, current = start, selected
    yield text[run_start:], *current


class PillowMeasurer:
    @staticmethod
    @lru_cache(maxsize=128)
    def _font(path: str, index: int, size: float) -> ImageFont.FreeTypeFont:
        return ImageFont.truetype(
            path, round(size * 4), index=index, layout_engine=ImageFont.Layout.BASIC
        )

    @staticmethod
    @lru_cache(maxsize=2048)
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
        font = PillowMeasurer._font(face.path, face.index, size.points)
        shaping_font = _shaping_font(face.path, face.index)

        carets: list[float] = []

        def length(value: str, *, check_coverage: bool = False) -> float:
            if not value:
                return 0.0
            buffer = _shape(value, shaping_font)
            if check_coverage and any(
                info.codepoint == 0 for info in buffer.glyph_infos
            ):
                warn(
                    f"Measured font {font.getname()} is missing glyphs in {value!r}",
                    stacklevel=2,
                )
            # Keep the advance at each source boundary from this shaping
            # pass. Divide a multi-character cluster across its source units.
            if flow == "verbatim" and check_coverage and len(lines) == 1:
                advances: dict[int, int] = {}
                for info, pos in zip(buffer.glyph_infos, buffer.glyph_positions):
                    advances[info.cluster] = (
                        advances.get(info.cluster, 0) + pos.x_advance
                    )
                stops = sorted(advances) + [len(value)]
                total = 0
                carets.append(0.0)
                for a, b in zip(stops, stops[1:]):
                    for i in range(1, b - a + 1):
                        carets.append(
                            (total + advances[a] * i / (b - a))
                            * size.points
                            / shaping_font.face.upem
                        )
                    total += advances[a]
            return float(
                sum(p.x_advance for p in buffer.glyph_positions)
                * size.points
                / shaping_font.face.upem
            )

        if flow == "verbatim":
            lines = [
                expand_tabs(row)[0] if "\t" in row else row for row in text.split("\n")
            ]
        else:
            lines = []
            for paragraph in text.split("\n"):
                line = ""
                for word in paragraph.split():
                    candidate = f"{line} {word}" if line else word
                    if line and length(candidate) > width.points:
                        lines.append(line)
                        line = word
                    else:
                        line = candidate
                lines.append(line)
        ascent, descent = (v / 4 for v in font.getmetrics())
        line_height = (ascent + descent) * line_spacing
        family, style = font.getname()
        cap_height = shaping_font.get_metric_position(hb.OTMetricsTag.CAP_HEIGHT)
        if cap_height is None or cap_height <= 0:
            glyph = shaping_font.get_nominal_glyph(ord("H"))
            extents = (
                shaping_font.get_glyph_extents(glyph) if glyph is not None else None
            )
            cap_height = extents.y_bearing if extents is not None else None
        return MeasuredText(
            tuple(lines),
            pt(max((length(line, check_coverage=True) for line in lines), default=0)),
            pt(len(lines) * line_height),
            pt(ascent),
            pt(line_height),
            family or face.family,
            style or "Regular",
            pt(cap_height * size.points / shaping_font.face.upem)
            if cap_height is not None and cap_height > 0
            else None,
            descent=pt(descent),
            carets=tuple(carets),
        )


def _prefix_width(
    text: str,
    font: ResolvedFont,
    size: Length,
    metrics: MeasuredText,
    count: int,
    measurer: TextMeasurer,
) -> Length:
    if count == 0:
        return pt(0)
    if count == len(text):
        return metrics.width
    if metrics.carets:
        return pt(metrics.carets[count])
    # Custom measurers can omit shaped positions.
    return measurer.measure(
        text[:count], font, size, metrics.width, 1, "verbatim"
    ).width


@dataclass(frozen=True)
class _TextPiece:
    text: str
    source: StyledTextSpan
    font: ResolvedFont
    requested_font: Font
    metrics: MeasuredText
    offsets: tuple[int, ...]

    @property
    def width(self) -> Length:
        return self.metrics.width

    def prefix_width(self, count: int, measurer: TextMeasurer) -> Length:
        return _prefix_width(
            self.text, self.font, self.source.size, self.metrics, count, measurer
        )


def _align_graphemes(line: StyledTextLine) -> StyledTextLine:
    """A style boundary inside a grapheme takes effect after that grapheme."""
    if len(line.spans) < 2:
        return line
    text = "".join(span.text for span in line.spans)
    if text.isascii():
        return line
    ranges = span_ranges(text, (len(span.text) for span in line.spans))
    spans = tuple(
        replace(span, text=text[start:end])
        for span, (start, end) in zip(line.spans, ranges)
        if end > start or not span.text
    )
    return replace(line, spans=spans)


def layout_styled_text(
    measurer: TextMeasurer,
    resolver: FontResolver,
    lines: tuple[StyledTextLine, ...],
    width: Length,
    flow: TextFlow,
    *,
    font_sample: str = "",
    breaks: Breaks = NO_BREAKS,
) -> MeasuredRichText:
    """Shape and wrap styled logical lines into positioned visual runs."""

    def measure_pieces(
        text: str,
        source: StyledTextSpan,
        offsets: tuple[int, ...] = (),
    ) -> Iterator[_TextPiece]:
        start = 0
        for value, request, font in _font_runs(text, source, resolver, font_sample):
            metrics = measurer.measure(
                value, font, source.size, width, source.line_spacing, "verbatim"
            )
            yield _TextPiece(
                value,
                source,
                font,
                request,
                metrics.with_line_height(source.line_height),
                offsets[start : start + len(value)],
            )
            start += len(value)

    def words(
        line: StyledTextLine, offset: int
    ) -> list[tuple[_TextPiece | None, list[_TextPiece]]]:
        result: list[tuple[_TextPiece | None, list[_TextPiece]]] = []
        pending_space: _TextPiece | None = None
        current: list[_TextPiece] = []
        for span in line.spans:
            for match in finditer(r"\s+|\S+", span.text):
                value = match.group()
                if value.isspace():
                    if current:
                        result.append((pending_space, current))
                        current = []
                        pending_space = None
                    # Keep the first inter-word space even if one whitespace
                    # sequence crosses multiple typography spans.
                    if pending_space is None:
                        pending_space = next(
                            measure_pieces(" ", span, (offset + match.start() + 1,))
                        )
                else:
                    current.extend(
                        measure_pieces(
                            value,
                            span,
                            tuple(
                                range(
                                    offset + match.start() + 1, offset + match.end() + 1
                                )
                            ),
                        )
                    )
            offset += len(span.text)
        if current:
            result.append((pending_space, current))
        return result

    def preserved(line: StyledTextLine, offset: int, column: int) -> list[_TextPiece]:
        result: list[_TextPiece] = []
        for span in line.spans:
            value, offsets, column = expand_tabs(
                span.text, initial=column, offset=offset
            )
            offset += len(span.text)
            if value or not result:
                result.extend(measure_pieces(value, span, offsets))
        return result

    # Paint boundaries must not change kerning, fallback or wrapping.
    paints: list[StyledTextSpan] = []

    def metric_key(
        span: StyledTextSpan,
    ) -> tuple[Font, Length, float, Length | None, tuple[Font, ...]]:
        return (
            span.font,
            span.size,
            span.line_spacing,
            span.line_height,
            span.fallback_fonts,
        )

    def merge_metrics(line: StyledTextLine) -> StyledTextLine:
        if len(line.spans) == 1:
            return line
        merged = []
        for _, group in groupby(line.spans, metric_key):
            spans = list(group)
            merged.append(replace(spans[0], text="".join(s.text for s in spans)))
        return StyledTextLine(tuple(merged), line.background)

    def paint_at(
        end: int,
    ) -> tuple[str, str | None, tuple[str, Length] | None, tuple[str, Length] | None]:
        # The original span text and semantic boundaries have no bearing
        # on paint. The shaped piece already fixes the typography.
        span = paints[end - 1]
        return span.color, span.background, span.underline, span.strikethrough

    def paint_runs(item: _TextPiece, x: Length) -> Iterator[MeasuredTextRun]:
        left = pt(0)
        start = 0
        for (color, background, underline, strike), group in groupby(
            item.offsets, paint_at
        ):
            end = start + sum(1 for _ in group)
            right = item.prefix_width(end, measurer)
            value = item.text[start:end]
            metrics = item.metrics
            if start or end != len(item.text):
                metrics = metrics.fragment(value, start, end, left, right - left)
            yield MeasuredTextRun(
                value,
                x + left,
                right - left,
                metrics,
                item.font,
                item.requested_font,
                item.source.size,
                color,
                background,
                bool(item.source.fallback_fonts),
                underline,
                strike,
                _piece=item
                if metrics is not item.metrics or not metrics.carets
                else None,
                _start=start,
            )
            left = right
            start = end
        if not item.offsets:
            yield MeasuredTextRun(
                "",
                x,
                item.width,
                item.metrics,
                item.font,
                item.requested_font,
                item.source.size,
                item.source.color,
                item.source.background,
                bool(item.source.fallback_fonts),
            )

    visual_lines: list[MeasuredTextLine] = []
    source_offsets: list[tuple[int, ...]] = []
    empty_row_offsets: list[tuple[int, int]] = []

    def add_visual_line(
        pieces: list[_TextPiece],
        background: str | None,
        fallback: StyledTextSpan,
        line_start: int,
        indent: Length = pt(0),
        *,
        wrap_space: WrapSpace | None = None,
    ) -> None:
        if not pieces:
            pieces = [next(measure_pieces("", fallback))]
        ascent = max((item.metrics.ascent for item in pieces), default=pt(0))
        height = max((item.metrics.line_height for item in pieces), default=pt(0))
        if any(item.requested_font != item.source.font for item in pieces):
            height = max(
                [
                    height,
                    *(
                        ascent + item.metrics.line_height - item.metrics.ascent
                        for item in pieces
                        if item.source.line_height is None
                    ),
                ]
            )
        descents = [item.metrics.descent for item in pieces]
        descent = (
            max(value for value in descents if value is not None)
            if None not in descents
            else None
        )
        baseline = _baseline_offset(ascent, descent, height)
        x = indent
        runs: list[MeasuredTextRun] = []
        for item in pieces:
            runs.extend(paint_runs(item, x))
            x += item.width
        visual_lines.append(
            MeasuredTextLine(tuple(runs), x, height, baseline, background, wrap_space)
        )
        offsets = tuple(offset for piece in pieces for offset in piece.offsets)
        if not offsets:
            empty_row_offsets.append((len(source_offsets), line_start))
        source_offsets.append(offsets)

    logical_starts = []
    offset = 0
    for line in lines:
        authored = _align_graphemes(line)
        for span in authored.spans:
            paints.extend([span] * len(span.text))
        paints.append(authored.spans[-1])  # logical newline
        logical = merge_metrics(authored)
        logical_starts.append(len(visual_lines))
        line_start = offset
        offset += sum(len(span.text) for span in logical.spans) + 1  # Logical newline.
        if flow == "verbatim":
            local = breaks.within(line_start, offset - 1) if breaks else ()
            original = preserved(logical, line_start, 0)
            if local and exceeds(sum((p.width for p in original), pt(0)), width):
                style = next(
                    (span for span in logical.spans if span.text.strip()),
                    logical.spans[0],
                )
                space = next(measure_pieces(" ", style)).width
                for pieces, indent in _reflow(
                    logical,
                    line_start,
                    local,
                    width,
                    space,
                    preserved,
                    measurer,
                    original,
                ):
                    add_visual_line(
                        pieces, logical.background, logical.spans[0], line_start, indent
                    )
            else:
                add_visual_line(
                    original,
                    logical.background,
                    logical.spans[0],
                    line_start,
                )
            continue
        current: list[_TextPiece] = []
        current_width = pt(0)
        wrap_space = None
        for separator, word in words(logical, line_start):
            separator_width = (
                separator.width if separator is not None and current else pt(0)
            )
            word_width = sum((item.width for item in word), pt(0))
            if current and exceeds(current_width + separator_width + word_width, width):
                add_visual_line(
                    current,
                    logical.background,
                    logical.spans[0],
                    line_start,
                    wrap_space=wrap_space,
                )
                assert separator is not None
                wrap_space = WrapSpace(
                    next(paint_runs(separator, pt(0))), separator.offsets[0]
                )
                current, current_width = [], pt(0)
                separator_width = pt(0)
            if separator is not None and current:
                current.append(separator)
                current_width += separator_width
            current.extend(word)
            current_width += word_width
        add_visual_line(
            current,
            logical.background,
            logical.spans[0],
            line_start,
            wrap_space=wrap_space,
        )
    return MeasuredRichText(
        tuple(visual_lines),
        max((line.width for line in visual_lines), default=pt(0)),
        sum((line.height for line in visual_lines), pt(0)),
        tuple(source_offsets),
        (*logical_starts, len(visual_lines)),
        tuple(empty_row_offsets),
    )


def _reflow(
    line: StyledTextLine,
    start: int,
    breaks: tuple[BreakPoint, ...],
    width: Length,
    space: Length,
    shape: Callable[[StyledTextLine, int, int], list[_TextPiece]],
    measurer: TextMeasurer,
    original: list[_TextPiece],
) -> Iterator[tuple[list[_TextPiece], Length]]:
    """Shape candidate rows in their own context, retaining logical tab stops."""
    columns = logical_columns("".join(s.text for s in line.spans))
    spans = []
    left = start
    for span in line.spans:
        right = left + len(span.text)
        spans.append((left, right, span))
        left = right

    end = left

    # A dense set of hints can have quadratically many distinct fragments,
    # each with per-character offsets and shaped carets. Bound that working set.
    @lru_cache(maxsize=64)
    def pieces(a: int, b: int) -> list[_TextPiece]:
        if a == start and b == end:
            return original
        fragment = StyledTextLine(
            tuple(
                replace(span, text=span.text[max(a - lo, 0) : b - lo])
                for lo, hi, span in spans
                if (a < hi and b > lo) or a == lo == start
            ),
            line.background,
        )
        return shape(fragment, a, columns[a - start])

    def measure(a: int, b: int) -> RowMetrics:
        fragment = pieces(a, b)

        def caret(at: int) -> Length:
            # Keep kerning and ligatures across the alignment caret.
            x = pt(0)
            for piece in fragment:
                count = bisect_right(piece.offsets, at)
                x += piece.prefix_width(count, measurer)
                if count < len(piece.text):
                    break
            return x

        return RowMetrics(sum((p.width for p in fragment), pt(0)), caret)

    for row in plan_rows(start, end, breaks, width, measure, space):
        yield pieces(row.start, row.end), row.indent

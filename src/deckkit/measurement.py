"""Real shaped font metrics behind a replaceable measurement interface."""

from __future__ import annotations

from bisect import bisect_left, bisect_right
from collections.abc import Iterator
from dataclasses import dataclass, field, replace
from functools import cached_property, lru_cache
from itertools import accumulate, groupby

from ._characters import (
    expand_tabs,
    grapheme_ends,
    logical_columns,
    span_ranges,
)
from ._font_metrics import (
    MeasuredText,
    PillowMeasurer,
    RunMeasurement,
    TextFlow,
    TextMeasurer,
    baseline_offset,
    covers_line,
    measure_run,
    missing_clusters,
    reusable_advances,
)
from ._line_breaks import (
    NO_BREAKS,
    BreakPoint,
    Breaks,
    RowMetrics,
    plan_rows,
    wrap_words,
)
from .fonts import Font, FontResolver, ResolvedFont
from .geometry import Bounds
from .structure import SlideLink
from .units import Length, exceeds, pt

__all__ = [
    "InlineBox",
    "MeasuredRichText",
    "MeasuredText",
    "MeasuredTextLine",
    "MeasuredTextRun",
    "PillowMeasurer",
    "StyledTextLine",
    "StyledTextSpan",
    "TextFlow",
    "TextMeasurer",
    "layout_styled_text",
]


# PowerPoint keeps the original point size on superscript/subscript runs.
# Use a reduced em for shaping and SVG while retaining that nominal size.
def _glyph_size(size: Length, baseline_shift: float) -> Length:
    return size * 0.65 if baseline_shift else size


@dataclass(frozen=True)
class InlineBox:
    """The shaped advance and first baseline of one indivisible object."""

    width: Length
    height: Length
    baseline: Length

    def metrics(self, face: ResolvedFont) -> MeasuredText:
        return MeasuredText(
            ("\ufffc",),
            self.width,
            self.height,
            self.baseline,
            self.height,
            face.family,
            face.style,
            descent=self.height - self.baseline,
            carets=(0, self.width.points),
        )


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
    link: SlideLink | None = None
    baseline_shift: float = 0.0
    inline_index: int | None = None

    @property
    def glyph_size(self) -> Length:
        return _glyph_size(self.size, self.baseline_shift)

    @property
    def rise(self) -> Length:
        return self.size * self.baseline_shift


@dataclass(frozen=True)
class StyledTextLine:
    spans: tuple[StyledTextSpan, ...]
    background: str | None = None

    @property
    def monotone_height(self) -> bool:
        """Whether increasing all sizes can only increase this unwrapped row."""
        if any(
            span.baseline_shift or span.inline_index is not None for span in self.spans
        ):
            return False
        # Aligning mixed ascents adds the difference to each natural height.
        # With compressed leading, a rounded ascent can grow faster than the
        # line height, making the aligned row shorter at the next size.
        if all(
            span.line_height is not None or span.line_spacing >= 1
            for span in self.spans
        ):
            return True
        first = self.spans[0]
        return all(
            not span.fallback_fonts
            and span.font == first.font
            and span.size == first.size
            for span in self.spans
        )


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
    link: SlideLink | None = None
    # One source end per display character. Expanded tabs can repeat an end.
    source_offsets: tuple[int, ...] = field(default=(), repr=False, compare=False)
    # Split runs and measurers without carets need the original shaping context.
    _piece: _TextPiece | None = field(default=None, repr=False, compare=False)
    _start: int = field(default=0, repr=False, compare=False)

    baseline_shift: float = 0.0
    inline_index: int | None = None

    @property
    def glyph_size(self) -> Length:
        return _glyph_size(self.font_size, self.baseline_shift)

    @property
    def rise(self) -> Length:
        return self.font_size * self.baseline_shift

    def _joined(self, rest: list[MeasuredTextRun]) -> MeasuredTextRun:
        # Retain only the visible part of this shaping piece. Typing
        # animations can truncate its last run.
        text = self.text + "".join(run.text for run in rest)
        width = rest[-1].x + rest[-1].width - self.x
        return replace(
            self,
            text=text,
            source_offsets=tuple(
                end for run in (self, *rest) for end in run.source_offsets
            ),
            width=width,
            metrics=replace(self.metrics, lines=(text,), width=width, carets=()),
        )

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
            source_offsets=self.source_offsets[start:end],
            _start=self._start + start,
            metrics=self.metrics.fragment(value, start, end, left, width),
        )

    def prefix_width(self, count: int, measurer: TextMeasurer) -> Length:
        if not 0 <= count <= len(self.text):
            raise ValueError("Prefix must end within this text run")
        if count == 0:
            return pt(0)
        if count == len(self.text):
            return self.width
        if self.metrics.carets:
            return pt(self.metrics.carets[count])
        if self._piece is None:
            raise ValueError(
                "A run needs caret positions or its original shaping context"
            )
        return self._piece.prefix_width(
            self._start + count, measurer
        ) - self._piece.prefix_width(self._start, measurer)


@dataclass(frozen=True)
class MeasuredTextLine:
    runs: tuple[MeasuredTextRun, ...]
    width: Length
    height: Length
    baseline: Length
    background: str | None
    # Source offset of a new logical line, including empty ones. A visual
    # continuation of the preceding logical line has no separate start.
    logical_start: int | None = field(default=0, repr=False, compare=False)
    # A wrapped line omits the preceding inter-word space from paint and
    # geometry. Reflowable exports still need that space with its own style.
    wrap_space: MeasuredTextRun | None = field(default=None, repr=False, compare=False)

    @cached_property
    def source_offsets(self) -> tuple[int, ...]:
        """Authored offsets of the characters present in visual geometry."""
        return tuple(end for run in self.runs for end in run.source_offsets)

    @property
    def indent(self) -> Length:
        return self.runs[0].x if self.runs else pt(0)

    # Keep this property when a line is split at an inline object's position.
    # The remaining runs still occupy individual boxes on the same baseline.
    positioned_runs: bool = field(default=False, repr=False)

    def __post_init__(self) -> None:
        if not self.positioned_runs and any(
            run.baseline_shift or run.inline_index is not None for run in self.runs
        ):
            object.__setattr__(self, "positioned_runs", True)

    def run_bounds(self, run: MeasuredTextRun) -> Bounds:
        """Run box relative to this visual line, including baseline displacement."""
        return Bounds(
            run.x,
            self.baseline - run.rise - run.metrics.baseline,
            run.width,
            run.metrics.line_height if self.positioned_runs else self.height,
        )

    def reflow_runs(self) -> Iterator[MeasuredTextRun]:
        """Runs in source order, including the separator trimmed by wrapping."""
        if self.wrap_space is not None:
            yield self.wrap_space
        yield from self.runs

    def glyph_runs(self) -> Iterator[MeasuredTextRun]:
        """Paint glyphs independently of highlight and decoration boundaries."""

        def shaping_key(run: MeasuredTextRun) -> tuple[int, str, SlideLink | None]:
            # A font alias or an unused fallback chain can change the request
            # inside a ligature without changing its resolved face.
            return id(run._piece or run), run.color, run.link

        for _, group in groupby(self.runs, shaping_key):
            first, *rest = group
            if not rest:
                yield first
                continue
            yield replace(
                first._joined(rest),
                explicit_typeface=first.explicit_typeface
                or any(r.explicit_typeface for r in rest),
                background=None,
                underline=None,
                strikethrough=None,
            )

    def paint_runs(self) -> Iterator[MeasuredTextRun]:
        """Retain all visible styles while ignoring action boundaries."""

        def key(run: MeasuredTextRun) -> tuple[object, ...]:
            return (
                id(run._piece or run),
                run.requested_font,
                run.explicit_typeface,
                run.color,
                run.background,
                run.underline,
                run.strikethrough,
            )

        for _, group in groupby(self.runs, key):
            first, *rest = group
            painted = first._joined(rest) if rest else first
            yield replace(painted, link=None) if painted.link is not None else painted


@dataclass(frozen=True)
class MeasuredRichText:
    lines: tuple[MeasuredTextLine, ...]
    width: Length
    height: Length

    _missing: tuple[RunMeasurement, ...] = field(default=(), repr=False, compare=False)

    def check_coverage(self) -> None:
        """Issue missing glyph warnings for the chosen layout after probing."""
        for measurement in self._missing:
            measurement.check_coverage()

    @cached_property
    def has_links(self) -> bool:
        """Include authored separators that a native editor may reflow."""
        return any(run.link for line in self.lines for run in line.reflow_runs())

    @cached_property
    def logical_line_starts(self) -> tuple[int, ...]:
        """Visual row indices delimiting each authored line and the end."""
        return (
            *(
                i
                for i, line in enumerate(self.lines)
                if i == 0 or line.logical_start is not None
            ),
            len(self.lines),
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
            if covers_line(font_sample, face):
                yield text, request, face
                return
        yield text, source.font, primary
        return

    clusters, missing = missing_clusters(text, primary)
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
                if covers_line(text[start:end], face):
                    selected = (request, face)
                    break
        if start == 0:
            current = selected
        elif current != selected:
            yield text[run_start:start], *current
            run_start, current = start, selected
    yield text[run_start:], *current


@dataclass(frozen=True)
class _TextPiece:
    text: str
    source: StyledTextSpan
    font: ResolvedFont
    requested_font: Font
    measurement: RunMeasurement
    offsets: tuple[int, ...]
    # Share glyph advances across compatible runs, retaining the authored
    # requests for export, inspection and vertical alignment.
    parts: tuple[_TextPiece, ...] = ()

    def requests(self) -> Iterator[tuple[int, Font, bool]]:
        """Display offsets where the requested face or script policy ends."""
        if not self.parts:
            yield len(self.text), self.requested_font, bool(self.source.fallback_fonts)
            return
        end = 0
        for (request, explicit), group in groupby(
            self.parts, lambda p: (p.requested_font, bool(p.source.fallback_fonts))
        ):
            end += sum(len(part.text) for part in group)
            yield end, request, explicit

    @cached_property
    def metrics(self) -> MeasuredText:
        return self.measurement.metrics.with_line_height(self.source.line_height)

    @property
    def width(self) -> Length:
        return self.metrics.width

    @cached_property
    def _prefixes(self) -> dict[int, Length]:
        return {0: pt(0), len(self.text): self.width}

    def prefix_width(self, count: int, measurer: TextMeasurer) -> Length:
        if not 0 <= count <= len(self.text):
            raise ValueError("Prefix must end within this shaped piece")
        if self.metrics.carets:
            return pt(self.metrics.carets[count])
        # Without carets, shaping an isolated prefix can make it wider
        # than a longer one (a ligature may only form in the latter).
        # Bisect in a fixed order and bound each estimate by its neighbours.
        # This gives monotone, query-order-independent positions, measuring
        # at most logarithmically many prefixes for a single caret.
        positions = self._prefixes
        lo, hi = 0, len(self.text)
        while count not in positions:
            mid = (lo + hi) // 2
            if mid not in positions:
                estimate = measure_run(
                    measurer,
                    self.text[:mid],
                    self.font,
                    self.source.glyph_size,
                    self.width,
                    self.source.line_spacing,
                ).width
                positions[mid] = max(positions[lo], min(estimate, positions[hi]))
            if count < mid:
                hi = mid
            else:
                lo = mid
        return positions[count]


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


@dataclass(frozen=True)
class _ShapedRow:
    pieces: list[_TextPiece]
    indent: Length = pt(0)
    separator: _TextPiece | None = None

    @property
    def width(self) -> Length:
        return sum((piece.width for piece in self.pieces), self.indent)

    def metrics(self) -> tuple[Length, Length]:
        """Height and baseline of a visual row."""
        pieces = [part for item in self.pieces for part in (item.parts or (item,))]
        objects = [p for p in pieces if p.source.inline_index is not None]
        if not objects:
            return self._text_metrics(pieces)
        text = [p for p in pieces if p.source.inline_index is None]
        height, above = self._text_metrics(text) if text else (pt(0), pt(0))
        below = height - above
        for obj in objects:
            above = max(above, obj.metrics.baseline)
            below = max(below, obj.metrics.line_height - obj.metrics.baseline)
        return above + below, above

    @staticmethod
    def _text_metrics(pieces: list[_TextPiece]) -> tuple[Length, Length]:
        if any(
            item.source.baseline_shift and item.source.line_height is None
            for item in pieces
        ):
            # Reserve both sides of the common baseline, even on a row
            # containing only raised or only lowered fragments.
            offsets = [
                (
                    p.metrics.baseline
                    + (p.source.rise if p.source.line_height is None else pt(0)),
                    p.metrics.line_height,
                )
                for p in pieces
            ]
            above = max(pt(0), *(offset for offset, _ in offsets))
            below = max(
                pt(0),
                *(extent - offset for offset, extent in offsets),
            )
            return above + below, above
        # A fallback face shares the same baseline and leading as an
        # explicitly requested run of that face. Respect exact line heights.
        ascent = max(item.metrics.ascent for item in pieces)
        height = max(
            item.metrics.line_height
            if item.source.line_height is not None
            else item.metrics.line_height + (ascent - item.metrics.ascent)
            for item in pieces
        )
        descents = [item.metrics.descent for item in pieces]
        descent = (
            max(value for value in descents if value is not None)
            if None not in descents
            else None
        )
        baseline = baseline_offset(ascent, descent, height)
        return height, baseline


@dataclass(frozen=True)
class _Shaper:
    """Shape typography and plan visual rows independently from paint."""

    measurer: TextMeasurer
    resolver: FontResolver
    width: Length
    font_sample: str
    inline_boxes: tuple[InlineBox, ...]

    def pieces(
        self,
        text: str,
        source: StyledTextSpan,
        offsets: tuple[int, ...] = (),
    ) -> Iterator[_TextPiece]:
        if source.inline_index is not None:
            if text != "\ufffc":
                raise ValueError("An inline object must occupy a standalone grapheme")
            box = self.inline_boxes[source.inline_index]
            face = self.resolver.resolve(source.font)
            yield _TextPiece(
                text,
                source,
                face,
                source.font,
                RunMeasurement(box.metrics(face)),
                offsets,
            )
            return
        start = 0
        for value, request, font in _font_runs(
            text, source, self.resolver, self.font_sample
        ):
            measurement = measure_run(
                self.measurer,
                value,
                font,
                source.glyph_size,
                self.width,
                source.line_spacing,
            )
            yield _TextPiece(
                value,
                source,
                font,
                request,
                measurement,
                offsets[start : start + len(value)],
            )
            start += len(value)

    def row(self, pieces: list[_TextPiece]) -> _ShapedRow:
        """Shape adjacent characters in the same resolved face and size together."""
        if len(pieces) < 2:
            return _ShapedRow(pieces)

        def key(
            piece: _TextPiece,
        ) -> tuple[ResolvedFont, Length, float, bool, int | None]:
            return (
                piece.font,
                piece.source.size,
                piece.source.baseline_shift,
                bool(piece.text),
                piece.source.inline_index,
            )

        runs = []
        for _, group in groupby(pieces, key):
            spans = list(group)
            if len(spans) == 1:
                runs.append(spans[0])
                continue
            tallest = max(spans, key=lambda item: item.metrics.line_height)
            text = "".join(span.text for span in spans)
            measured = measure_run(
                self.measurer,
                text,
                tallest.font,
                tallest.source.glyph_size,
                self.width,
                tallest.source.line_spacing,
            )
            runs.append(
                replace(
                    tallest,
                    text=text,
                    measurement=measured,
                    offsets=tuple(end for span in spans for end in span.offsets),
                    parts=tuple(spans),
                )
            )
        return _ShapedRow(runs)

    def wrapped(self, line: StyledTextLine, offset: int) -> Iterator[_ShapedRow]:
        text = "".join(span.text for span in line.spans)
        ends = tuple(
            accumulate((len(span.text) for span in line.spans), initial=offset)
        )[1:]

        def shape(value: str, offsets: tuple[int, ...]) -> _ShapedRow:
            if not offsets:
                return _ShapedRow([next(self.pieces("", line.spans[0]))])
            pieces: list[_TextPiece] = []
            start = 0
            while start < len(value):
                index = bisect_left(ends, offsets[start])
                stop = bisect_right(offsets, ends[index], lo=start)
                pieces.extend(
                    self.pieces(
                        value[start:stop], line.spans[index], offsets[start:stop]
                    )
                )
                start = stop
            return self.row(pieces)

        for position, row in wrap_words(text, self.width, shape, offset=offset):
            if position is not None:
                span = line.spans[bisect_left(ends, position)]
                row = replace(row, separator=next(self.pieces(" ", span, (position,))))
            yield row

    def preserved(
        self, line: StyledTextLine, offset: int, column: int
    ) -> list[_TextPiece]:
        result: list[_TextPiece] = []
        for span in line.spans:
            value, offsets, column = expand_tabs(
                span.text, initial=column, offset=offset
            )
            offset += len(span.text)
            if value or not result:
                result.extend(self.pieces(value, span, offsets))
        return result

    def rows(
        self,
        line: StyledTextLine,
        start: int,
        flow: TextFlow,
        breaks: tuple[BreakPoint, ...],
    ) -> Iterator[_ShapedRow]:
        if flow == "wrapped":
            yield from self.wrapped(line, start)
            return

        original = self.row(self.preserved(line, start, 0))
        if not breaks or not exceeds(original.width, self.width):
            yield original
            return
        style = next((span for span in line.spans if span.text.strip()), line.spans[0])
        space = next(self.pieces(" ", style)).width
        yield from _reflow(self, line, start, breaks, space, original)


def _metric_key(
    span: StyledTextSpan,
) -> tuple[Font, Length, float, Length | None, tuple[Font, ...], float, int | None]:
    return (
        span.font,
        span.size,
        span.line_spacing,
        span.line_height,
        span.fallback_fonts,
        span.baseline_shift,
        span.inline_index,
    )


def _merge_metrics(line: StyledTextLine) -> StyledTextLine:
    if len(line.spans) == 1:
        return line
    merged = []
    for _, group in groupby(line.spans, _metric_key):
        spans = list(group)
        merged.append(replace(spans[0], text="".join(s.text for s in spans)))
    return StyledTextLine(tuple(merged), line.background)


def _paint_key(
    span: StyledTextSpan,
) -> tuple[
    str,
    str | None,
    tuple[str, Length] | None,
    tuple[str, Length] | None,
    SlideLink | None,
]:
    return span.color, span.background, span.underline, span.strikethrough, span.link


class _LinePaint:
    """Index paint once per authored line without splitting shaped clusters."""

    def __init__(
        self, line: StyledTextLine, offset: int, measurer: TextMeasurer
    ) -> None:
        self.measurer = measurer
        self.background = line.background
        self.ends: list[int] = []
        self.styles: list[StyledTextSpan] = []
        for span in line.spans:
            if not span.text:
                continue
            offset += len(span.text)
            if self.styles and _paint_key(span) == _paint_key(self.styles[-1]):
                self.ends[-1] = offset
            else:
                self.ends.append(offset)
                self.styles.append(span)
        self.end = offset

    def _segments(
        self, item: _TextPiece
    ) -> Iterator[tuple[int, Font, bool, StyledTextSpan]]:
        """Intersect paint and font request boundaries in display order."""
        if not item.offsets:
            yield (
                len(item.text),
                item.requested_font,
                bool(item.source.fallback_fonts),
                item.source,
            )
            return
        start = 0
        for end, request, explicit in item.requests():
            while start < end:
                index = bisect_left(self.ends, item.offsets[start])
                start = bisect_right(item.offsets, self.ends[index], lo=start, hi=end)
                yield start, request, explicit, self.styles[index]

    def _runs(self, item: _TextPiece, x: Length) -> Iterator[MeasuredTextRun]:
        segments = self._segments(item)
        stop, request, explicit, style = next(segments)
        full = MeasuredTextRun(
            item.text,
            x,
            item.width,
            # An exact pitch belongs to the visual row. Applying it again
            # to a shifted script displaces a full row of highlight paint.
            item.measurement.metrics if item.source.baseline_shift else item.metrics,
            item.font,
            request,
            item.source.size,
            style.color,
            style.background,
            explicit,
            style.underline if item.text else None,
            style.strikethrough if item.text else None,
            link=style.link if item.text else None,
            source_offsets=item.offsets,
            baseline_shift=item.source.baseline_shift,
            inline_index=item.source.inline_index,
            _piece=item if stop < len(item.text) or not item.metrics.carets else None,
        )
        yield full.sliced(0, stop, self.measurer)
        start = stop
        for stop, request, explicit, style in segments:
            yield replace(
                full.sliced(start, stop, self.measurer),
                requested_font=request,
                explicit_typeface=explicit,
                color=style.color,
                background=style.background,
                underline=style.underline,
                strikethrough=style.strikethrough,
                link=style.link,
            )
            start = stop

    def position(self, row: _ShapedRow, logical_start: int | None) -> MeasuredTextLine:
        x = row.indent
        runs: list[MeasuredTextRun] = []
        for item in row.pieces:
            runs.extend(self._runs(item, x))
            x += item.width
        trimmed = row.separator
        wrap_space = None if trimmed is None else next(self._runs(trimmed, pt(0)))
        height, baseline = row.metrics()
        return MeasuredTextLine(
            tuple(runs),
            x,
            height,
            baseline,
            self.background,
            logical_start=logical_start,
            wrap_space=wrap_space,
        )


def layout_styled_text(
    measurer: TextMeasurer,
    resolver: FontResolver,
    lines: tuple[StyledTextLine, ...],
    width: Length,
    flow: TextFlow,
    *,
    font_sample: str = "",
    breaks: Breaks = NO_BREAKS,
    inline_boxes: tuple[InlineBox, ...] = (),
) -> MeasuredRichText:
    """Shape and wrap styled logical lines into positioned visual runs."""

    shaper = _Shaper(measurer, resolver, width, font_sample, inline_boxes)
    visual_lines: list[MeasuredTextLine] = []
    missing = []
    offset = 0
    for line in lines:
        authored = _align_graphemes(line)
        paint = _LinePaint(authored, offset, measurer)
        local = breaks.within(offset, paint.end) if breaks else ()
        rows = shaper.rows(_merge_metrics(authored), offset, flow, local)
        for index, row in enumerate(rows):
            if row.separator and row.separator.measurement.missing_glyphs:
                missing.append(row.separator.measurement)
            missing.extend(
                piece.measurement
                for piece in row.pieces
                if piece.measurement.missing_glyphs
            )
            visual_lines.append(paint.position(row, offset if index == 0 else None))
        offset = paint.end + 1  # Logical newline
    return MeasuredRichText(
        tuple(visual_lines),
        max((line.width for line in visual_lines), default=pt(0)),
        sum((line.height for line in visual_lines), pt(0)),
        tuple(missing),
    )


def _reflow(
    shaper: _Shaper,
    line: StyledTextLine,
    start: int,
    breaks: tuple[BreakPoint, ...],
    space: Length,
    original: _ShapedRow,
) -> Iterator[_ShapedRow]:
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
    def shape(a: int, b: int) -> _ShapedRow:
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
        return shaper.row(shaper.preserved(fragment, a, columns[a - start]))

    # Use the original shaped advances only for independently breakable
    # clusters. Final rows are always shaped and painted in their own right.
    advances = None
    if (
        len(original.pieces) == len(line.spans) == 1
        and not line.spans[0].fallback_fonts
    ):
        run = original.pieces[0]
        cuts = (0, *(columns[hint.offset - start] for hint in breaks), columns[-1])
        advances = reusable_advances(
            shaper.measurer, run.text, run.font, run.source.glyph_size, cuts
        )

    def measure(a: int, b: int) -> RowMetrics:
        if advances is not None:
            width_at = advances
            left = columns[a - start]
            return RowMetrics(
                width_at(left, columns[b - start]),
                lambda at: width_at(left, columns[at - start]),
            )
        fragment = shape(a, b)

        def caret(at: int) -> Length:
            # Keep kerning and ligatures across the alignment caret.
            x = pt(0)
            for piece in fragment.pieces:
                count = bisect_right(piece.offsets, at)
                x += piece.prefix_width(count, shaper.measurer)
                if count < len(piece.text):
                    break
            return x

        return RowMetrics(fragment.width, caret)

    for row in plan_rows(
        start,
        end,
        breaks,
        shaper.width,
        measure,
        space,
        monotone_widths=advances is not None,
    ):
        yield replace(shape(row.start, row.end), indent=row.indent)

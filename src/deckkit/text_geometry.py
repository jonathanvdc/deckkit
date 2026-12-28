"""Map authored offsets to visual rows, using the final measured glyph runs."""

from __future__ import annotations

from bisect import bisect_right
from dataclasses import dataclass, replace
from functools import cached_property
from itertools import accumulate, groupby

from .geometry import Bounds, Point
from .measurement import MeasuredRichText, MeasuredTextRun, TextMeasurer
from .selection import ResolvedSelection
from .units import Length, pt


@dataclass(frozen=True)
class PositionedText:
    bounds: Bounds
    text: str
    measured: MeasuredRichText


@dataclass(frozen=True)
class PositionedObject:
    bounds: Bounds
    index: int
    background: str | None


@dataclass(frozen=True)
class ParagraphLayout:
    """Visual fragments in reading order. Each object owns exactly one slot."""

    fragments: tuple[PositionedText | PositionedObject, ...]

    @cached_property
    def objects(self) -> tuple[PositionedObject, ...]:
        objects = tuple(f for f in self.fragments if isinstance(f, PositionedObject))
        if any(item.index != i for i, item in enumerate(objects)):
            raise ValueError("Inline objects must occupy distinct graphemes")
        return objects


@dataclass(frozen=True)
class TextGeometry:
    measured: MeasuredRichText
    measurer: TextMeasurer

    @cached_property
    def edges(self) -> tuple[Length, ...]:
        return tuple(
            accumulate((line.height for line in self.measured.lines), initial=pt(0))
        )

    @cached_property
    def paragraph(self) -> ParagraphLayout:
        """Split shaped lines once for both child placement and editable export."""
        parts: list[PositionedText | PositionedObject] = []
        for top, line in zip(self.edges, self.measured.lines):
            for slot, group in groupby(line.runs, lambda run: run.inline_index):
                runs = tuple(group)
                if slot is not None:
                    if len(runs) != 1:
                        raise ValueError(
                            "Inline objects must occupy distinct graphemes"
                        )
                    run = runs[0]
                    parts.append(
                        PositionedObject(
                            line.run_bounds(run).translated(pt(0), top),
                            slot,
                            run.background,
                        )
                    )
                    continue
                extent = (
                    Bounds(pt(0), pt(0), line.width, line.height)
                    if len(runs) == len(line.runs)
                    else Bounds.union(tuple(line.run_bounds(run) for run in runs))
                )
                row = replace(
                    line,
                    runs=tuple(replace(r, x=r.x - extent.x) for r in runs),
                    baseline=line.baseline - extent.y,
                    width=extent.width,
                    height=extent.height,
                    wrap_space=None,
                )
                parts.append(
                    PositionedText(
                        extent.translated(pt(0), top),
                        "".join(run.text for run in runs),
                        MeasuredRichText((row,), extent.width, extent.height),
                    )
                )
        return ParagraphLayout(tuple(parts))

    def logical_line(self, number: int) -> range:
        """Visual rows (zero-based) for a one-based authored line."""
        starts = self.measured.logical_line_starts
        if not 1 <= number < len(starts):
            raise ValueError("Expected a one-based logical line")
        return range(starts[number - 1], starts[number])

    def position_indent(self, end: int) -> tuple[Length, TextGeometry]:
        """Express plain leading space as an offset after shaping and wrapping.

        Keep source offsets on the remaining glyphs so a typing prefix still
        follows the authored text. Painted indentation belongs to the run.
        """
        first, *rest = self.measured.lines
        count = bisect_right(first.source_offsets, end)
        if count == 0 or first.background is not None:
            return pt(0), self
        shift = self._x(0, count)
        if shift <= pt(0) or any(line.indent < shift for line in rest):
            return pt(0), self
        body = []
        skip = count
        for run in first.runs:
            if skip and (run.background or run.underline or run.strikethrough):
                return pt(0), self
            if skip >= len(run.text):
                skip -= len(run.text)
            else:
                body.append(run.sliced(skip, len(run.text), self.measurer))
                skip = 0
        if not body:
            # Keep the editable blank row and its baseline. Only its translation
            # changes when the author reindents an otherwise empty line.
            run = first.runs[-1]
            n = len(run.text)
            body.append(run.sliced(n, n, self.measurer))
            first = replace(first, logical_start=end)
        lines = tuple(
            replace(
                line,
                runs=tuple(replace(r, x=r.x - shift) for r in line.runs),
                width=line.width - shift,
            )
            for line in (replace(first, runs=tuple(body)), *rest)
        )
        measured = replace(
            self.measured,
            lines=lines,
            width=self.measured.width - shift,
        )
        return shift, replace(self, measured=measured)

    def prefix_counts(self, end: int) -> list[int]:
        counts = []
        for line in self.measured.lines:
            if line.source_offsets:
                count = bisect_right(line.source_offsets, end)
                if not count:
                    break
            elif line.logical_start is not None and line.logical_start <= end:
                count = 0
            else:
                break
            counts.append(count)
        return counts

    def prefix_width(self, run: MeasuredTextRun, count: int) -> Length:
        return run.prefix_width(count, self.measurer)

    @cached_property
    def _run_starts(self) -> tuple[tuple[int, ...], ...]:
        return tuple(
            tuple(accumulate((len(run.text) for run in line.runs), initial=0))
            for line in self.measured.lines
        )

    def _x(self, row: int, index: int) -> Length:
        line = self.measured.lines[row]
        starts = self._run_starts[row]
        i = bisect_right(starts, index) - 1
        if i == len(line.runs):
            return line.width
        run = line.runs[i]
        return run.x + self.prefix_width(run, index - starts[i])

    def caret(self, offset: int) -> Point:
        """Insertion point at the top of its row, preferring the preceding glyph."""
        for i, line in enumerate(self.measured.lines):
            offsets = line.source_offsets
            if line.logical_start is not None and i and offset < line.logical_start:
                # The remainder of the preceding line collapsed at a hard break.
                return Point(self.measured.lines[i - 1].width, self.edges[i - 1])
            if (offsets and offset <= offsets[-1]) or (
                not offsets and line.logical_start == offset
            ):
                return Point(self._x(i, bisect_right(offsets, offset)), self.edges[i])
        return Point(self.measured.lines[-1].width, self.edges[-2])

    def fragments(self, selection: ResolvedSelection) -> tuple[Bounds, ...]:
        lines = self.measured.lines
        if selection.lines:
            first, last = selection.lines
            return tuple(
                Bounds(pt(0), self.edges[i], lines[i].width, lines[i].height)
                for i in range(
                    self.logical_line(first).start, self.logical_line(last).stop
                )
            )

        boxes = []
        for row, line in enumerate(lines):
            offsets = line.source_offsets
            if not offsets:
                continue
            # Each offset points just past a rendered source character.
            for r in selection.intersecting(offsets[0] - 1, offsets[-1]):
                first, last = (
                    bisect_right(offsets, r.start),
                    bisect_right(offsets, r.end),
                )
                if first < last:
                    x = self._x(row, first)
                    y, height = self.edges[row], line.height
                    if line.positioned_runs:
                        starts = self._run_starts[row]
                        runs = line.runs[
                            bisect_right(starts, first) - 1 : bisect_right(
                                starts, last - 1
                            )
                        ]
                        extent = Bounds.union(
                            tuple(line.run_bounds(run) for run in runs)
                        )
                        y += extent.y
                        height = extent.height
                    boxes.append(Bounds(x, y, self._x(row, last) - x, height))
        if not boxes:
            # An inter-word space can collapse at an advisory width, e.g.
            # during a grid's minimum-size probe. Keep its insertion point.
            for i, line in enumerate(lines):
                space = line.wrap_space
                if space and selection.intersecting(
                    space.source_offsets[0] - 1, space.source_offsets[0]
                ):
                    previous = lines[i - 1]
                    boxes.append(
                        Bounds(
                            previous.width, self.edges[i - 1], pt(0), previous.height
                        )
                    )
        return tuple(boxes)

    def bounds(self, selection: ResolvedSelection) -> Bounds:
        boxes = self.fragments(selection)
        if not boxes:
            raise ValueError("Selection contains no rendered characters")
        return Bounds.union(boxes)

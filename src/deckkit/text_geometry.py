"""Map authored offsets to visual rows, using the final measured glyph runs."""

from __future__ import annotations

from bisect import bisect_right
from dataclasses import dataclass
from functools import cached_property
from itertools import accumulate

from .geometry import Bounds, Point
from .measurement import MeasuredRichText, MeasuredTextRun, TextMeasurer
from .selection import ResolvedSelection
from .units import Length, pt


def enclosing(boxes: tuple[Bounds, ...]) -> Bounds:
    return Bounds.enclosing(
        tuple(
            p
            for b in boxes
            for p in (Point(b.x, b.y), Point(b.x + b.width, b.y + b.height))
        )
    )


@dataclass(frozen=True)
class TextGeometry:
    measured: MeasuredRichText
    measurer: TextMeasurer

    @cached_property
    def edges(self) -> tuple[Length, ...]:
        return tuple(
            accumulate((line.height for line in self.measured.lines), initial=pt(0))
        )

    def logical_line(self, number: int) -> range:
        """Visual rows (zero-based) for a one-based authored line."""
        starts = self.measured.logical_line_starts
        if not 1 <= number < len(starts):
            raise ValueError("Expected a one-based logical line")
        return range(starts[number - 1], starts[number])

    def prefix_counts(self, end: int) -> list[int]:
        counts = [bisect_right(row, end) for row in self.measured.source_offsets]
        keep = max(
            (
                row + 1
                for row, offset in self.measured.empty_row_offsets
                if offset <= end
            ),
            default=0,
        )
        while len(counts) > keep and not counts[-1]:
            counts.pop()
        return counts

    def prefix_width(self, run: MeasuredTextRun, count: int) -> Length:
        if not count:
            return pt(0)
        if count == len(run.text):
            return run.width
        return self.measurer.measure(
            run.text[:count], run.font, run.font_size, run.width, 1.0, "verbatim"
        ).width

    def _x(self, row: int, index: int) -> Length:
        line = self.measured.lines[row]
        for run in line.runs:
            if index < len(run.text):
                return run.x + self.prefix_width(run, index)
            index -= len(run.text)
        return line.width

    def caret(self, offset: int) -> Point:
        """Insertion point at the top of its row, preferring the preceding glyph."""
        empty = dict(self.measured.empty_row_offsets)
        for i, offsets in enumerate(self.measured.source_offsets):
            if (offsets and offset <= offsets[-1]) or empty.get(i) == offset:
                return Point(self._x(i, bisect_right(offsets, offset)), self.edges[i])
        return Point(self.measured.lines[-1].width, self.edges[-2])

    def visual_rows(self, selection: ResolvedSelection) -> tuple[int, ...]:
        if selection.lines:
            first, last = selection.lines
            return tuple(
                range(self.logical_line(first).start, self.logical_line(last).stop)
            )
        return tuple(
            i
            for i, row in enumerate(self.measured.source_offsets)
            if any(
                bisect_right(row, r.start) < bisect_right(row, r.end)
                for r in selection.ranges
            )
        )

    def fragments(self, selection: ResolvedSelection) -> tuple[Bounds, ...]:
        boxes = []
        for row in self.visual_rows(selection):
            line = self.measured.lines[row]
            if selection.lines:
                boxes.append(Bounds(pt(0), self.edges[row], line.width, line.height))
                continue
            offsets = self.measured.source_offsets[row]
            for r in selection.ranges:
                first, last = (
                    bisect_right(offsets, r.start),
                    bisect_right(offsets, r.end),
                )
                if first < last:
                    x = self._x(row, first)
                    boxes.append(
                        Bounds(x, self.edges[row], self._x(row, last) - x, line.height)
                    )
        return tuple(boxes)

    def bounds(self, selection: ResolvedSelection) -> Bounds:
        boxes = self.fragments(selection)
        if not boxes:
            raise ValueError("Selection contains no rendered characters")
        return enclosing(boxes)

"""Create editable prefixes from the measured visual rows of a text slot."""

from __future__ import annotations

from bisect import bisect_right
from dataclasses import replace

from ..measurement import MeasuredTextRun, TextMeasurer
from ..units import pt
from .drawable import TextSource
from .rich_text import DrawableRichText, measured_text_drawable
from .text import DrawableText


class TextReveal:
    def __init__(
        self,
        node: DrawableText | DrawableRichText,
        source: TextSource,
    ) -> None:
        self.node = node
        self.source = source

    def prefix(
        self, end: int, identity: str, measurer: TextMeasurer
    ) -> DrawableText | DrawableRichText | None:
        if end == 0:
            return None
        counts = [bisect_right(row, end) for row in self.source.offsets]
        empty_rows_end = max(
            (row + 1 for row, offset in self.source.empty_row_offsets if offset <= end),
            default=0,
        )
        while len(counts) > empty_rows_end and not counts[-1]:
            counts.pop()
        if not counts:
            return None
        node = self.node
        if isinstance(node, DrawableText):
            plain_lines = tuple(
                line[:count] for line, count in zip(node.metrics.lines, counts)
            )
            height = node.metrics.line_height * len(plain_lines)
            return replace(
                node,
                identity=identity,
                text="\n".join(plain_lines),
                metrics=replace(node.metrics, lines=plain_lines, height=height),
                content_bounds=replace(node.content_bounds, height=height),
            )

        lines = []
        for line, count in zip(node.metrics.lines, counts):
            remaining = count
            runs = []
            for run in line.runs:
                if len(run.text) <= remaining:
                    runs.append(run)
                    remaining -= len(run.text)
                elif remaining or not runs:
                    runs.append(_prefix_run(run, remaining, measurer))
                    break
                else:
                    break
            width = max((run.x + run.width for run in runs), default=pt(0))
            lines.append(replace(line, runs=tuple(runs), width=width))
        height = sum((line.height for line in lines), pt(0))
        metrics = replace(node.metrics, lines=tuple(lines), height=height)
        return measured_text_drawable(
            identity,
            node.bounds,
            node.metadata,
            replace(node.content_bounds, height=height),
            "\n".join("".join(run.text for run in line.runs) for line in lines),
            metrics,
            node.content_bounds.width,
            gradient=node.gradient,
            rotation=node.rotation,
            place_rows=node.text_placement == "rows",
        )


def _prefix_run(
    run: MeasuredTextRun, count: int, measurer: TextMeasurer
) -> MeasuredTextRun:
    text = run.text[:count]
    width = (
        measurer.measure(text, run.font, run.font_size, run.width, 1, "verbatim").width
        if text
        else pt(0)
    )
    return replace(
        run,
        text=text,
        width=width,
        metrics=replace(run.metrics, lines=(text,), width=width),
    )

from __future__ import annotations

from bisect import bisect_right
from collections.abc import Sequence
from dataclasses import dataclass
from itertools import accumulate

from ..canvas import CanvasContext, CanvasRenderer, CanvasSize, scene_from
from ..context import Environment
from ..drawables import Bounds
from ..geometry import Point
from ..layout import (
    CAP_CENTER,
    FIRST_BASELINE,
    LAST_BASELINE,
    LayoutChild,
    LayoutContext,
    LayoutPlan,
    ProposedSize,
    StackAxis,
)
from ..measurement import (
    MeasuredRichText,
    MeasuredTextLine,
    StyledTextLine,
    TextFlow,
    layout_styled_text,
)
from ..selection import ResolvedSelection
from ..units import Length, pt
from ._content import content


def _caret(line: MeasuredTextLine, index: int, context: LayoutContext) -> Length:
    # Keep shaping and wrapping independent of which anchors were requested.
    for run in line.runs:
        if index == 0:
            return run.x
        if index < len(run.text):
            prefix = context.measurer.measure(
                run.text[:index], run.font, run.font_size, run.width, 1.0, "verbatim"
            )
            return run.x + prefix.width
        index -= len(run.text)
    return line.width


def _range_bounds(
    text: MeasuredRichText, name: str, start: int, end: int, context: LayoutContext
) -> Bounds:
    corners = []
    top = pt(0)
    for line, offsets in zip(text.lines, text.source_offsets):
        # Offsets give the source end of each rendered character. Tabs repeat
        # an offset, and wrapping can discard whitespace altogether.
        first, last = bisect_right(offsets, start), bisect_right(offsets, end)
        if first < last:
            corners.append(Point(_caret(line, first, context), top))
            corners.append(Point(_caret(line, last, context), top + line.height))
        top += line.height
    if not corners:
        raise ValueError(f"Range anchor {name!r} contains no rendered characters")
    return Bounds.enclosing(tuple(corners))


@dataclass(frozen=True)
class TextLayout:
    styled_lines: tuple[StyledTextLine, ...]
    flow: TextFlow = "wrapped"
    font_sample: str = ""
    range_anchors: tuple[tuple[str, ResolvedSelection], ...] = ()

    def measure(
        self,
        proposal: ProposedSize,
        children: Sequence[LayoutChild],
        context: LayoutContext,
    ) -> LayoutPlan:
        measured_text = layout_styled_text(
            context.measurer,
            context.font_resolver,
            self.styled_lines,
            proposal.width if proposal.width is not None else pt(1_000_000_000),
            self.flow,
            font_sample=self.font_sample,
        )
        guides = {}
        if measured_text.lines:
            first, last = measured_text.lines[0], measured_text.lines[-1]
            cap_height = max(
                (
                    run.metrics.cap_height
                    for run in first.runs
                    if run.metrics.cap_height is not None
                ),
                default=None,
            )
            guides = {
                FIRST_BASELINE: first.baseline,
                LAST_BASELINE: measured_text.height - last.height + last.baseline,
                CAP_CENTER: first.baseline - cap_height / 2
                if cap_height is not None
                else first.height / 2,
            }
        anchors = {}
        for name, selected in self.range_anchors:
            if selected.lines:
                first_line, last_line = selected.lines
                edges = tuple(
                    accumulate(
                        (line.height for line in measured_text.lines), initial=pt(0)
                    )
                )
                starts = measured_text.logical_line_starts
                start, end = starts[first_line - 1], starts[last_line]
                width = max(line.width for line in measured_text.lines[start:end])
                anchors[name] = Bounds(
                    pt(0), edges[start], width, edges[end] - edges[start]
                )
            else:
                boxes = [
                    _range_bounds(measured_text, name, r.start, r.end, context)
                    for r in selected.ranges
                ]
                anchors[name] = Bounds.enclosing(
                    tuple(
                        p
                        for box in boxes
                        for p in (
                            Point(box.x, box.y),
                            Point(box.x + box.width, box.y + box.height),
                        )
                    )
                )
        return content(
            measured_text.width,
            measured_text.height,
            measured_text=measured_text,
            line_width=measured_text.width,
            vertical_guides=guides,
            anchors=anchors,
        )


@dataclass(frozen=True)
class ShapeLayout:
    def measure(
        self,
        proposal: ProposedSize,
        children: Sequence[LayoutChild],
        context: LayoutContext,
    ) -> LayoutPlan:
        return content(proposal.width or pt(0), proposal.height or pt(0))


@dataclass(frozen=True)
class DrawingLayout:
    environment: Environment
    intrinsic_size: tuple[Length, Length] | None = None

    def measure(
        self,
        proposal: ProposedSize,
        children: Sequence[LayoutChild],
        context: LayoutContext,
    ) -> LayoutPlan:
        width, height = self.intrinsic_size or (
            proposal.width or pt(0),
            proposal.height or pt(0),
        )
        return content(
            width,
            height,
            canvas_context=CanvasContext(
                self.environment, context.measurer, context.font_resolver
            ),
        )


@dataclass(frozen=True)
class DividerLayout:
    environment: Environment
    thickness: Length
    orientation: StackAxis | None

    def measure(
        self,
        proposal: ProposedSize,
        children: Sequence[LayoutChild],
        context: LayoutContext,
    ) -> LayoutPlan:
        orientation = self.orientation
        if orientation is None:
            orientation = (
                "vertical" if proposal.stack_axis == "horizontal" else "horizontal"
            )
        width, height = (
            (proposal.width or pt(0), self.thickness)
            if orientation == "horizontal"
            else (self.thickness, proposal.height or pt(0))
        )
        return content(
            width,
            height,
            orientation=orientation,
            canvas_context=CanvasContext(
                self.environment, context.measurer, context.font_resolver
            ),
        )


@dataclass(frozen=True)
class SpacerLayout:
    length: Length | None
    minimum: Length

    def measure(
        self,
        proposal: ProposedSize,
        children: Sequence[LayoutChild],
        context: LayoutContext,
    ) -> LayoutPlan:
        def extent(value: Length | None) -> Length:
            return (
                self.length
                if self.length is not None
                else max(self.minimum, value or pt(0))
            )

        width = pt(0) if proposal.stack_axis == "vertical" else extent(proposal.width)
        height = (
            pt(0) if proposal.stack_axis == "horizontal" else extent(proposal.height)
        )
        return content(width, height)


@dataclass(frozen=True)
class CanvasLayout:
    renderer: CanvasRenderer
    environment: Environment

    def measure(
        self,
        proposal: ProposedSize,
        children: Sequence[LayoutChild],
        context: LayoutContext,
    ) -> LayoutPlan:
        width, height = proposal.width or pt(0), proposal.height or pt(0)
        canvas_context = CanvasContext(
            self.environment, context.measurer, context.font_resolver
        )
        scene = scene_from(self.renderer(canvas_context, CanvasSize(width, height)))
        return content(
            width,
            height,
            anchors=scene.measured_anchors(canvas_context),
            canvas_context=canvas_context,
            canvas_scene=scene,
        )


@dataclass(frozen=True)
class ImageLayout:
    width: Length
    height: Length
    fit: str = "contain"

    def measure(
        self,
        proposal: ProposedSize,
        children: Sequence[LayoutChild],
        context: LayoutContext,
    ) -> LayoutPlan:
        if (
            self.fit == "cover"
            and proposal.width is not None
            and proposal.height is not None
        ):
            return content(proposal.width, proposal.height)
        width_scale = proposal.width / self.width if proposal.width is not None else 1
        height_scale = (
            proposal.height / self.height if proposal.height is not None else 1
        )
        scale = min(width_scale, height_scale, 1)
        return content(
            self.width * scale,
            self.height * scale,
        )

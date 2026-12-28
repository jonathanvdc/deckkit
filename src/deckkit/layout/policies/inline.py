"""Place indivisible children in the line breaks chosen by the text shaper."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, replace

from ...measurement import InlineBox, StyledTextLine
from ...selection import ResolvedSelection
from ...text_geometry import ParagraphLayout, TextGeometry
from .. import (
    FIRST_BASELINE,
    LayoutChild,
    LayoutChildInfo,
    LayoutContext,
    LayoutDependencies,
    LayoutPlan,
    LayoutValueKey,
    MeasurementKey,
    ProposedSize,
)


@dataclass(frozen=True)
class _Boxes:
    boxes: tuple[InlineBox, ...]
    hidden: frozenset[int]

    def styled_lines(
        self, lines: tuple[StyledTextLine, ...]
    ) -> tuple[StyledTextLine, ...]:
        if not self.hidden:
            return lines
        return tuple(
            replace(
                line,
                spans=tuple(
                    replace(span, background=None)
                    if span.inline_index in self.hidden
                    else span
                    for span in line.spans
                ),
            )
            for line in lines
        )

    def visible(self, geometry: TextGeometry, selection: ResolvedSelection) -> bool:
        if not self.hidden:
            return True
        if selection.lines:
            first, last = selection.lines
            start = geometry.logical_line(first).start
            stop = geometry.logical_line(last).stop
            return any(
                not line.runs
                or any(run.inline_index not in self.hidden for run in line.runs)
                for line in geometry.measured.lines[start:stop]
            )
        return any(
            run.inline_index not in self.hidden
            and run.source_offsets
            and selection.intersecting(
                run.source_offsets[0] - 1, run.source_offsets[-1]
            )
            for line in geometry.measured.lines
            for run in line.runs
        )


InlineBoxes = MeasurementKey("inline boxes", _Boxes)
InlineFragments = LayoutValueKey("positioned paragraph", ParagraphLayout)


@dataclass(frozen=True)
class InlineLayout:
    @staticmethod
    def dependencies(children: Sequence[LayoutChildInfo]) -> LayoutDependencies:
        return LayoutDependencies.combining(children).providing(InlineBoxes)

    def measure(
        self,
        proposal: ProposedSize,
        children: Sequence[LayoutChild],
        context: LayoutContext,
    ) -> LayoutPlan:
        *objects, paragraph = children
        sizes = [child.measure(ProposedSize()) for child in objects]
        boxes = _Boxes(
            tuple(
                InlineBox(m.width, m.height, m.result.vertical_guide(FIRST_BASELINE))
                for m in sizes
            ),
            frozenset(
                i
                for i, m in enumerate(sizes)
                if m.child.traits.hidden or m.result.forwards_hidden_content
            ),
        )
        text = paragraph.measure(
            proposal, environment=context.environment.with_value(InlineBoxes, boxes)
        )
        slots = text.values.require(InlineFragments).objects
        if len(slots) != len(objects):
            raise ValueError("An inline object was lost during shaping")
        placements = (
            text.place(),
            *(
                sizes[slot.index].place(
                    slot.bounds.x, slot.bounds.y, propagates_guides=False
                )
                for slot in slots
            ),
        )
        return LayoutPlan.enclosing(text.allocation, placements).forwarding(
            placements[0]
        )

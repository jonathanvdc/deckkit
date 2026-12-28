"""Place indivisible children in the line breaks chosen by the text shaper."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, replace

from ...geometry import Point
from ...measurement import InlineBox, StyledTextLine
from ...selection import ResolvedSelection
from ...text_geometry import TextGeometry
from .. import (
    FIRST_BASELINE,
    LayoutChild,
    LayoutChildInfo,
    LayoutContext,
    LayoutDependencies,
    LayoutPlan,
    LayoutValueKey,
    LayoutValues,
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
        if not self.hidden or selection.lines:
            return True
        return any(
            run.inline_index not in self.hidden
            and run.source_offsets
            and selection.intersecting(
                run.source_offsets[0] - 1, run.source_offsets[-1]
            )
            for line in geometry.measured.lines
            for run in line.runs
        )


@dataclass(frozen=True)
class _Positions:
    origins: tuple[Point, ...]


InlineBoxes = MeasurementKey("inline boxes", _Boxes)
_PositionsKey = LayoutValueKey("inline positions", _Positions)


def inline_positions(geometry: TextGeometry) -> LayoutValues:
    origins: list[Point] = []
    for top, line in zip(geometry.edges, geometry.measured.lines):
        for run in line.runs:
            if run.inline_index is None:
                continue
            if run.inline_index != len(origins):
                raise ValueError("Inline objects must occupy distinct graphemes")
            box = line.run_bounds(run)
            origins.append(Point(box.x, top + box.y))
    return LayoutValues().with_value(_PositionsKey, _Positions(tuple(origins)))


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
        paragraph, *objects = children
        sizes = [child.measure(ProposedSize()) for child in objects]
        boxes = _Boxes(
            tuple(
                InlineBox(m.width, m.height, m.result.vertical_guide(FIRST_BASELINE))
                for m in sizes
            ),
            frozenset(i for i, m in enumerate(sizes) if m.child.traits.hidden),
        )
        text = paragraph.measure(
            proposal, environment=context.environment.with_value(InlineBoxes, boxes)
        )
        origins = text.values.require(_PositionsKey).origins
        if len(origins) != len(objects):
            raise ValueError("An inline object was lost during shaping")
        placements = (
            text.place(),
            *(
                m.place(point.x, point.y, propagates_guides=False)
                for m, point in zip(sizes, origins)
            ),
        )
        return LayoutPlan.enclosing(text.allocation, placements).forwarding(
            placements[0]
        )

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, replace

from ..._font_fitting import FontSize
from ..._line_breaks import NO_BREAKS, Breaks
from ...canvas import CanvasContext, CanvasRenderer, CanvasScene, CanvasSize, scene_from
from ...canvas.context import CanvasOverflow
from ...context import Environment
from ...measurement import (
    StyledTextLine,
    TextFlow,
    layout_styled_text,
)
from ...selection import ResolvedSelection
from ...text_geometry import TextGeometry
from ...units import Length, pt
from .. import (
    CAP_CENTER,
    FIRST_BASELINE,
    LAST_BASELINE,
    Dimension,
    LayoutChild,
    LayoutChildInfo,
    LayoutContext,
    LayoutDependencies,
    LayoutDimension,
    LayoutExports,
    LayoutOccurrence,
    LayoutOverflow,
    LayoutPlan,
    LayoutSize,
    LayoutValues,
    LocalAnchor,
    ProposedSize,
    StackAxis,
)
from .containers import FlexWeight, StretchCrossAxis
from .inline import InlineBoxes, InlineFragments


@dataclass(frozen=True)
class TextLayout:
    styled_lines: tuple[StyledTextLine, ...]
    flow: TextFlow = "wrapped"
    font_sample: str = ""
    range_anchors: tuple[tuple[str, ResolvedSelection], ...] = ()

    base_size: Length | None = None
    breaks: Breaks = NO_BREAKS

    def dependencies(self, children: Sequence[LayoutChildInfo]) -> LayoutDependencies:
        keys = frozenset((FontSize,))
        deps = LayoutDependencies(
            keys,
            keys
            if self.flow == "verbatim"
            and not self.breaks
            and all(line.monotone_height for line in self.styled_lines)
            else frozenset(),
            simple_box=True,
        )

        if any(
            s.inline_index is not None for line in self.styled_lines for s in line.spans
        ):
            return deps.reading(InlineBoxes, required=True)
        return deps

    def _lines_at_size(self, size: Length | None) -> tuple[StyledTextLine, ...]:
        if size is None or self.base_size is None or size == self.base_size:
            return self.styled_lines
        scale = size / self.base_size
        return tuple(
            replace(
                line,
                spans=tuple(
                    replace(
                        span,
                        size=size if span.size == self.base_size else span.size * scale,
                        line_height=span.line_height * scale
                        if span.line_height is not None
                        else None,
                    )
                    for span in line.spans
                ),
            )
            for line in self.styled_lines
        )

    def measure(
        self,
        proposal: ProposedSize,
        children: Sequence[LayoutChild],
        context: LayoutContext,
    ) -> LayoutPlan:
        inline = context.environment.get(InlineBoxes)
        lines = self._lines_at_size(context.environment.get(FontSize))
        measured_text = layout_styled_text(
            context.measurer,
            context.font_resolver,
            inline.styled_lines(lines) if inline else lines,
            proposal.width.value if proposal.width is not None else pt(1_000_000_000),
            self.flow,
            font_sample=self.font_sample,
            breaks=self.breaks,
            inline_boxes=inline.boxes if inline else (),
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
        geometry = TextGeometry(measured_text, context.measurer)
        anchors = {
            name: LocalAnchor(
                geometry.bounds(selected),
                visible=inline is None or inline.visible(geometry, selected),
            )
            for name, selected in self.range_anchors
        }
        return LayoutPlan.box(
            measured_text.width,
            measured_text.height,
            presentation_data=geometry,
            values=LayoutValues().with_value(InlineFragments, geometry.paragraph)
            if inline
            else LayoutValues(),
            exports=LayoutExports(anchors=anchors, vertical_guides=guides),
        )


@dataclass(frozen=True)
class ShapeLayout:
    dependencies = staticmethod(LayoutDependencies.boxes)

    def measure(
        self,
        proposal: ProposedSize,
        children: Sequence[LayoutChild],
        context: LayoutContext,
    ) -> LayoutPlan:
        return LayoutPlan.box(proposal.resolved("width"), proposal.resolved("height"))


@dataclass(frozen=True)
class DrawingLayout:
    dependencies = staticmethod(LayoutDependencies.boxes)

    environment: Environment
    intrinsic_size: tuple[Length, Length] | None = None

    def measure(
        self,
        proposal: ProposedSize,
        children: Sequence[LayoutChild],
        context: LayoutContext,
    ) -> LayoutPlan:
        width, height = self.intrinsic_size or (
            proposal.resolved("width"),
            proposal.resolved("height"),
        )
        return LayoutPlan.box(
            width,
            height,
            presentation_data=CanvasContext(
                self.environment, context.measurer, context.font_resolver
            ),
        )


@dataclass(frozen=True)
class DividerPayload:
    context: CanvasContext
    orientation: StackAxis


@dataclass(frozen=True)
class DividerLayout:
    dependencies = staticmethod(LayoutDependencies.boxes)

    environment: Environment
    thickness: Length
    orientation: StackAxis | None

    def preferences(self, children: Sequence[LayoutOccurrence]) -> LayoutValues:
        return LayoutValues().with_value(StretchCrossAxis, True)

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
            (proposal.resolved("width"), self.thickness)
            if orientation == "horizontal"
            else (self.thickness, proposal.resolved("height"))
        )
        return LayoutPlan.box(
            width,
            height,
            presentation_data=DividerPayload(
                CanvasContext(
                    self.environment, context.measurer, context.font_resolver
                ),
                orientation,
            ),
        )


@dataclass(frozen=True)
class SpacerLayout:
    dependencies = staticmethod(LayoutDependencies.boxes)

    length: Length | None
    minimum: Length

    def preferences(self, children: Sequence[LayoutOccurrence]) -> LayoutValues:
        if self.length is None:
            return LayoutValues().with_value(FlexWeight, 1.0)
        return LayoutValues()

    def measure(
        self,
        proposal: ProposedSize,
        children: Sequence[LayoutChild],
        context: LayoutContext,
    ) -> LayoutPlan:
        def extent(axis: Dimension) -> LayoutDimension:
            if self.length is not None:
                return proposal.fixed(axis, self.length, "spacer")
            return proposal.resolved(axis).clamped(minimum=self.minimum, label="spacer")

        width = pt(0) if proposal.stack_axis == "vertical" else extent("width")
        height = pt(0) if proposal.stack_axis == "horizontal" else extent("height")
        return LayoutPlan.box(width, height)


@dataclass(frozen=True)
class CanvasPayload:
    context: CanvasContext
    scene: CanvasScene


@dataclass(frozen=True)
class CanvasLayout:
    dependencies = staticmethod(LayoutDependencies.boxes)

    renderer: CanvasRenderer
    environment: Environment
    ideal_size: CanvasSize | None = None

    def measure(
        self,
        proposal: ProposedSize,
        children: Sequence[LayoutChild],
        context: LayoutContext,
    ) -> LayoutPlan:
        ideal = self.ideal_size
        width = proposal.resolved("width", ideal.width if ideal else pt(0))
        height = proposal.resolved("height", ideal.height if ideal else pt(0))
        canvas_context = CanvasContext(
            self.environment, context.measurer, context.font_resolver
        )
        size = CanvasSize(width.value, height.value)
        try:
            scene = scene_from(self.renderer(canvas_context, size))
        except CanvasOverflow as failed:
            # Only the original offer has the proposal's provenance. A
            # renderer can independently check a smaller local panel.
            available = LayoutSize(width, height)
            if failed.available is not size:
                available = LayoutSize(
                    width.constant(failed.available.width, "local canvas"),
                    height.constant(failed.available.height, "local canvas"),
                )
            raise LayoutOverflow(
                available,
                LayoutSize(
                    width.constant(failed.minimum.width, failed.reason),
                    height.constant(failed.minimum.height, failed.reason),
                ),
                reason=failed.reason,
            ) from failed
        return LayoutPlan.box(
            width,
            height,
            exports=LayoutExports(
                anchors=scene.attachments(canvas_context), hosts_labels=True
            ),
            presentation_data=CanvasPayload(canvas_context, scene),
        )


@dataclass(frozen=True)
class ImageLayout:
    dependencies = staticmethod(LayoutDependencies.boxes)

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
            return LayoutPlan.box(
                proposal.resolved("width"), proposal.resolved("height")
            )
        width_scale = (
            proposal.width.value / self.width if proposal.width is not None else 1
        )
        height_scale = (
            proposal.height.value / self.height if proposal.height is not None else 1
        )
        scale = min(width_scale, height_scale, 1)
        return LayoutPlan.box(
            self.width * scale,
            self.height * scale,
        )

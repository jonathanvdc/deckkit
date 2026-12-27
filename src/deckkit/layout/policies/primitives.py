from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, replace

from ..._font_fitting import FontSize
from ...canvas import CanvasContext, CanvasRenderer, CanvasScene, CanvasSize, scene_from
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
    LayoutPlan,
    LayoutValues,
    LocalAnchor,
    ProposedSize,
    StackAxis,
)
from ..specifications import FlexRange
from .containers import FlexHeight, FlexWeight, FlexWidth, StretchCrossAxis


@dataclass(frozen=True)
class TextLayout:
    guide_exports = (FIRST_BASELINE, LAST_BASELINE, CAP_CENTER)
    styled_lines: tuple[StyledTextLine, ...]
    flow: TextFlow = "wrapped"
    font_sample: str = ""
    initial_column: int = 0
    range_anchors: tuple[tuple[str, ResolvedSelection], ...] = ()

    base_size: Length | None = None

    def dependencies(self, children: Sequence[LayoutChildInfo]) -> LayoutDependencies:
        keys = frozenset((FontSize,))
        return LayoutDependencies(
            keys, keys if self.flow == "verbatim" else frozenset()
        )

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
        measured_text = layout_styled_text(
            context.measurer,
            context.font_resolver,
            self._lines_at_size(context.environment.get(FontSize)),
            proposal.width.value if proposal.width is not None else pt(1_000_000_000),
            self.flow,
            font_sample=self.font_sample,
            initial_column=self.initial_column,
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
            name: LocalAnchor(geometry.bounds(selected))
            for name, selected in self.range_anchors
        }
        return LayoutPlan.box(
            measured_text.width,
            measured_text.height,
            presentation_data=geometry,
            exports=LayoutExports(anchors=anchors, vertical_guides=guides),
        )


@dataclass(frozen=True)
class ShapeLayout:
    guide_exports = ()
    dependencies = staticmethod(LayoutDependencies.preserving)

    def measure(
        self,
        proposal: ProposedSize,
        children: Sequence[LayoutChild],
        context: LayoutContext,
    ) -> LayoutPlan:
        return LayoutPlan.box(proposal.resolved("width"), proposal.resolved("height"))


@dataclass(frozen=True)
class DrawingLayout:
    guide_exports = ()
    dependencies = staticmethod(LayoutDependencies.preserving)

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
    guide_exports = ()
    dependencies = staticmethod(LayoutDependencies.preserving)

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
    guide_exports = ()
    dependencies = staticmethod(LayoutDependencies.preserving)

    length: Length | None
    minimum: Length

    def preferences(self, children: Sequence[LayoutOccurrence]) -> LayoutValues:
        limits = (
            FlexRange(self.minimum)
            if self.length is None
            else FlexRange(self.length, self.length)
        )
        result = (
            LayoutValues().with_value(FlexWidth, limits).with_value(FlexHeight, limits)
        )
        return result.with_value(FlexWeight, 1.0) if self.length is None else result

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
    guide_exports = ()
    dependencies = staticmethod(LayoutDependencies.preserving)

    renderer: CanvasRenderer
    environment: Environment

    def measure(
        self,
        proposal: ProposedSize,
        children: Sequence[LayoutChild],
        context: LayoutContext,
    ) -> LayoutPlan:
        width, height = proposal.resolved("width"), proposal.resolved("height")
        canvas_context = CanvasContext(
            self.environment, context.measurer, context.font_resolver
        )
        scene = scene_from(
            self.renderer(canvas_context, CanvasSize(width.value, height.value))
        )
        return LayoutPlan.box(
            width,
            height,
            exports=LayoutExports(
                anchors={
                    name: LocalAnchor(value)
                    for name, value in scene.measured_anchors(canvas_context).items()
                }
            ),
            presentation_data=CanvasPayload(canvas_context, scene),
        )


@dataclass(frozen=True)
class ImageLayout:
    guide_exports = ()
    dependencies = staticmethod(LayoutDependencies.preserving)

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

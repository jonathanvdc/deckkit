from __future__ import annotations

from collections.abc import Callable, Hashable, Sequence
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from ..inspection.trace import FitCandidate, MeasurementRequest, ProbePhase

from .._font_fitting import FontSize, SharedFontSize, select_font_plan
from ..geometry import Bounds, RelativePoint, Transform
from ..layout import (
    Axes,
    AxisSet,
    FitMeasurement,
    Layout,
    LayoutCapabilities,
    LayoutChild,
    LayoutContext,
    LayoutDecisions,
    LayoutExports,
    LayoutGeometry,
    LayoutOverflow,
    LayoutPlan,
    LayoutViolation,
    Measurement,
    Placement,
    ProposedSize,
)
from ..units import Length, pt
from ..views.modifier_views import (
    EdgeInsets,
    EdgeSet,
    FrameMaximum,
    FrameSpec,
    _padding_insets,
    unbounded,
)


@dataclass(frozen=True)
class LayeredLayout:
    capabilities = staticmethod(LayoutCapabilities.combining)

    alignment: RelativePoint
    in_front: bool

    def measure(
        self,
        proposal: ProposedSize,
        children: Sequence[LayoutChild],
        context: LayoutContext,
    ) -> LayoutPlan:
        primary, decoration = children
        main = primary.measure(proposal)
        layer = decoration.measure(ProposedSize(main.width, main.height))
        foreground = Placement(primary, main)
        secondary = Placement(
            decoration,
            layer,
            (main.width - layer.width) * self.alignment.x,
            (main.height - layer.height) * self.alignment.y,
            propagates_guides=False,
            contributes_to_fit=False,
        )
        placements = (
            (foreground, secondary) if self.in_front else (secondary, foreground)
        )
        return LayoutPlan.box(
            main.width,
            main.height,
            placements,
            fitting_bounds=main.geometry.fitting_bounds,
        ).forwarding(foreground)


@dataclass(frozen=True)
class PlacementLayout:
    capabilities = staticmethod(LayoutCapabilities.combining)

    x: Length
    y: Length
    anchor: RelativePoint | None

    def measure(
        self,
        proposal: ProposedSize,
        children: Sequence[LayoutChild],
        context: LayoutContext,
    ) -> LayoutPlan:
        (child,) = children
        measured = child.measure(proposal)
        x, y = self.x, self.y
        width, height = measured.width, measured.height
        violations: tuple[LayoutViolation, ...] = ()
        fit = measured.geometry.fitting_bounds
        if self.anchor is not None:
            x -= measured.width * self.anchor.x
            y -= measured.height * self.anchor.y
            width = proposal.width if proposal.width is not None else width
            height = proposal.height if proposal.height is not None else height
            placed = fit.translated(x, y)
            overflow = AxisSet(
                proposal.width is not None
                and (placed.x < pt(0) or placed.x + placed.width > width),
                proposal.height is not None
                and (placed.y < pt(0) or placed.y + placed.height > height),
            )
            if overflow:
                violations = (
                    LayoutViolation(
                        overflow,
                        Bounds(pt(0), pt(0), width, height),
                        placed,
                        subject=child.view_identity,
                        kind="containment",
                    ),
                )
            fit = Bounds(
                fit.x if proposal.width is None else pt(0),
                fit.y if proposal.height is None else pt(0),
                fit.width if proposal.width is None else width,
                fit.height if proposal.height is None else height,
            )
        wrapper = LayoutPlan.box(
            width,
            height,
            (
                Placement(
                    child,
                    measured,
                    x,
                    y,
                    propagates_guides=self.anchor is not None,
                    forwards_shadow=True,
                ),
            ),
            violations=violations,
            fitting_bounds=fit,
            exports=LayoutExports(
                vertical_guides=measured.plan.exports.vertical_guides
                if self.anchor is None
                else {}
            ),
        )
        return wrapper.forwarding(wrapper.placements[0])


def _subtract(value: Length | None, amount: Length) -> Length | None:
    return None if value is None else max(pt(0), value - amount)


@dataclass(frozen=True, init=False)
class PaddingLayout:
    capabilities = staticmethod(LayoutCapabilities.preserving)

    insets: EdgeInsets

    def __init__(
        self, amount: Length | EdgeInsets, edges: EdgeSet | None = None
    ) -> None:
        object.__setattr__(self, "insets", _padding_insets(amount, edges))

    def measure(
        self,
        proposal: ProposedSize,
        children: Sequence[LayoutChild],
        context: LayoutContext,
    ) -> LayoutPlan:
        (child,) = children
        insets = self.insets
        measured = child.measure(
            ProposedSize(
                _subtract(proposal.width, insets.horizontal),
                _subtract(proposal.height, insets.vertical),
                proposal.stack_axis,
            )
        )
        return LayoutPlan.wrapping(
            Placement(child, measured, insets.leading, insets.top),
            geometry=measured.geometry.padded(insets.horizontal, insets.vertical),
        )


def _clamp(
    value: Length, minimum: Length | None, maximum: FrameMaximum | None
) -> Length:
    if minimum is not None:
        value = max(value, minimum)
    if isinstance(maximum, Length):
        value = min(value, maximum)
    return value


def _child_dimension(
    proposed: Length | None,
    exact: Length | None,
    minimum: Length | None,
    ideal: Length | None,
    maximum: FrameMaximum | None,
) -> Length | None:
    if exact is not None:
        return exact
    value = ideal if proposed is None and ideal is not None else proposed
    return None if value is None else _clamp(value, minimum, maximum)


def _frame_dimension(
    proposed: Length | None,
    child: Length,
    exact: Length | None,
    minimum: Length | None,
    ideal: Length | None,
    maximum: FrameMaximum | None,
) -> Length:
    if exact is not None:
        return exact
    if maximum is unbounded and proposed is not None:
        return max(proposed, minimum or pt(0))
    if proposed is None and ideal is not None:
        return _clamp(ideal, minimum, maximum)
    return _clamp(child, minimum, maximum)


@dataclass(frozen=True)
class FrameLayout:
    capabilities = staticmethod(LayoutCapabilities.preserving)

    spec: FrameSpec

    def measure(
        self,
        proposal: ProposedSize,
        children: Sequence[LayoutChild],
        context: LayoutContext,
    ) -> LayoutPlan:
        (child,) = children
        s = self.spec
        child_proposal = ProposedSize(
            _child_dimension(
                proposal.width, s.width, s.min_width, s.ideal_width, s.max_width
            ),
            _child_dimension(
                proposal.height, s.height, s.min_height, s.ideal_height, s.max_height
            ),
            proposal.stack_axis,
        )
        measured = child.measure(child_proposal)

        def dimensions(box: Bounds) -> tuple[Length, Length]:
            return (
                _frame_dimension(
                    proposal.width,
                    box.width,
                    s.width,
                    s.min_width,
                    s.ideal_width,
                    s.max_width,
                ),
                _frame_dimension(
                    proposal.height,
                    box.height,
                    s.height,
                    s.min_height,
                    s.ideal_height,
                    s.max_height,
                ),
            )

        return _aligned(
            child,
            measured,
            *dimensions(measured.geometry.bounds),
            s.alignment,
            required=dimensions(measured.geometry.fitting_bounds),
        )


class _Search:
    """Local to one policy invocation, including delegated policies."""

    def __init__(self, proposal: ProposedSize, axes: Axes) -> None:
        self.proposal = proposal
        self.axes = axes
        self.candidates: list[FitCandidate] = []

    def observer(
        self, phase: ProbePhase, size: Length | None = None
    ) -> Callable[[MeasurementRequest], None]:
        def record(request: MeasurementRequest) -> None:
            from ..inspection.trace import FitCandidate

            self.candidates.append(
                FitCandidate(
                    phase,
                    request,
                    request.constraints_for(self.proposal, self.axes),
                    False,
                    size,
                )
            )

        return record

    def select(self, index: int) -> tuple[FitCandidate, ...]:
        self.candidates[index] = replace(self.candidates[index], selected=True)
        return tuple(self.candidates)


@dataclass(frozen=True)
class ViewThatFitsLayout:
    capabilities = staticmethod(LayoutCapabilities.combining)

    axes: Axes
    measurement: FitMeasurement

    def measure(
        self,
        proposal: ProposedSize,
        children: Sequence[LayoutChild],
        context: LayoutContext,
    ) -> LayoutPlan:
        ideal = proposal.ideal(self.axes) if self.measurement == "ideal" else None
        search = _Search(proposal, self.axes) if context.tracing else None
        for child in children[:-1]:
            try:
                if ideal is not None:
                    trial = child.measure(
                        ideal, observe=search.observer("ideal") if search else None
                    )
                    if not trial.fits(proposal, self.axes):
                        continue
                measured = child.measure(
                    proposal, observe=search.observer("proposed") if search else None
                )
            except LayoutOverflow:
                continue
            if measured.fits(proposal, self.axes):
                break
        else:
            child = children[-1]
            measured = child.measure(
                proposal, observe=search.observer("fallback") if search else None
            )
        fit = None
        if search:
            from ..inspection.trace import FitExplanation

            fit = FitExplanation(self.axes, search.select(-1))
        return LayoutPlan.wrapping(Placement(child, measured), fit=fit)


@dataclass(frozen=True)
class FontParticipantLayout:
    def capabilities(self, children: Sequence[LayoutChild]) -> LayoutCapabilities:
        (child,) = children
        inner = child.capabilities
        if inner.dependencies is None:
            return LayoutCapabilities()
        keys = (inner.dependencies - {FontSize}) | {SharedFontSize}
        safe = inner.monotone - {FontSize}
        if inner.is_monotone(FontSize) and inner.is_monotone(SharedFontSize):
            safe |= {SharedFontSize}
        return LayoutCapabilities(keys, safe)

    def measure(
        self,
        proposal: ProposedSize,
        children: Sequence[LayoutChild],
        context: LayoutContext,
    ) -> LayoutPlan:
        (child,) = children
        size = context.environment.get(SharedFontSize)
        if size is None:
            raise ValueError(
                "fit_font() needs an enclosing FontSizeGroup. "
                "For independent fitting, supply minimum and maximum or sizes."
            )
        measured = child.measure(
            proposal, environment=context.environment.with_value(FontSize, size)
        )
        return LayoutPlan.wrapping(
            Placement(child, measured), decisions=LayoutDecisions(font_size=size)
        )


@dataclass(frozen=True)
class FitFontLayout:
    sizes: Sequence[Length]
    axes: Axes

    def capabilities(self, children: Sequence[LayoutChild]) -> LayoutCapabilities:
        (child,) = children
        if not child.capabilities.reads(SharedFontSize):
            raise ValueError(
                "FontSizeGroup has no participants. Call fit_font() on the views "
                "that should share its size."
            )
        keys = child.capabilities.dependencies
        if keys is None:
            return LayoutCapabilities()
        return LayoutCapabilities(keys - {FontSize, SharedFontSize})

    def measure(
        self,
        proposal: ProposedSize,
        children: Sequence[LayoutChild],
        context: LayoutContext,
    ) -> LayoutPlan:
        (child,) = children

        monotone = child.capabilities.is_monotone(SharedFontSize)
        search = _Search(proposal, self.axes) if context.tracing else None

        def probe(size: Length) -> Measurement:
            return child.measure(
                proposal,
                observe=search.observer("font", size) if search else None,
                environment=context.environment.without(FontSize).with_value(
                    SharedFontSize, size
                ),
            )

        size, best = select_font_plan(
            self.sizes,
            probe,
            proposal,
            self.axes,
            monotone=monotone,
        )
        primary = Placement(child, best)
        fit = None
        if search:
            from ..inspection.trace import FitExplanation

            index = next(
                i for i, c in enumerate(search.candidates) if c.font_size == size
            )
            fit = FitExplanation(
                self.axes,
                search.select(index),
                "binary" if monotone else "descending",
                self.sizes[0],
                self.sizes[-1],
            )
        return LayoutPlan.wrapping(
            primary, decisions=LayoutDecisions(font_size=size), fit=fit
        )


@dataclass(frozen=True)
class VariantLayout:
    """Record the selected key while using the ordinary reservation policies."""

    capabilities = staticmethod(LayoutCapabilities.preserving)
    key: Hashable
    content: Layout
    reference_keys: tuple[Hashable, ...] = ()

    def measure(
        self,
        proposal: ProposedSize,
        children: Sequence[LayoutChild],
        context: LayoutContext,
    ) -> LayoutPlan:
        if context._trace:
            context._trace.variant_keys((self.key, *self.reference_keys))
        plan = self.content.measure(proposal, children, context)
        return replace(plan, decisions=replace(plan.decisions, variant=self.key))


@dataclass(frozen=True)
class ReservedSizeLayout:
    capabilities = staticmethod(LayoutCapabilities.preserving)

    axes: Axes
    alignment: RelativePoint

    def measure(
        self,
        proposal: ProposedSize,
        children: Sequence[LayoutChild],
        context: LayoutContext,
    ) -> LayoutPlan:
        # Each view sees the same proposal, including the width for wrapping.
        plans = [child.measure(proposal) for child in children]
        if context._trace:
            context._trace.reserve(self.axes, plans)
        main = plans[0]

        def dimensions(boxes: list[Bounds]) -> tuple[Length, Length]:
            return (
                boxes[0].width
                if not AxisSet.of(self.axes).width
                else max(b.width for b in boxes),
                boxes[0].height
                if not AxisSet.of(self.axes).height
                else max(b.height for b in boxes),
            )

        width, height = dimensions([p.geometry.bounds for p in plans])
        violations: list[LayoutViolation] = []
        for child, ref in zip(children[1:], plans[1:]):
            offset = ref.geometry.aligned(width, height, self.alignment)
            violations.extend(
                ref.plan.reference_violations(
                    child.view_identity, Transform(offset.x, offset.y), self.axes
                )
            )
        return _aligned(
            children[0],
            main,
            width,
            height,
            self.alignment,
            required=dimensions([p.geometry.fitting_bounds for p in plans]),
            violations=tuple(violations),
        )


def _aligned(
    child: LayoutChild,
    measured: Measurement,
    width: Length,
    height: Length,
    alignment: RelativePoint,
    *,
    required: tuple[Length, Length],
    violations: tuple[LayoutViolation, ...] = (),
) -> LayoutPlan:
    offset = measured.geometry.aligned(width, height, alignment)
    geometry = LayoutGeometry.box(
        width,
        height,
        fitting_bounds=measured.geometry.aligned_fit(offset, required, alignment),
    )
    overflow = measured.geometry.exceeds(ProposedSize(width, height))
    placement = Placement(child, measured, offset.x, offset.y)
    if overflow:
        violations += (
            LayoutViolation(
                overflow,
                geometry.bounds,
                placement.fitting_bounds,
                subject=child.view_identity,
            ),
        )
    return LayoutPlan.wrapping(placement, geometry=geometry, violations=violations)


@dataclass(frozen=True)
class RotationLayout:
    capabilities = staticmethod(LayoutCapabilities.combining)

    degrees: float

    def measure(
        self,
        proposal: ProposedSize,
        children: Sequence[LayoutChild],
        context: LayoutContext,
    ) -> LayoutPlan:
        from ..geometry import rotated_size

        (child,) = children
        measured = child.measure(proposal)
        w, h = rotated_size(measured.width, measured.height, self.degrees)
        primary = Placement(
            child,
            measured,
            (w - measured.width) / 2,
            (h - measured.height) / 2,
            rotation=self.degrees,
        )
        return LayoutPlan.box(
            w, h, (primary,), fitting_bounds=primary.fitting_bounds
        ).forwarding(primary)

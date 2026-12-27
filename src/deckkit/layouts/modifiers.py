from __future__ import annotations

from collections.abc import Hashable, Sequence
from dataclasses import dataclass, replace

from .._font_fitting import (
    FontSize,
    FontSizeRange,
    FontSizeSet,
    SharedFontSize,
    select_font_plan,
)
from ..fitting import AlternativeFitDecision, FitSearch, FontFitDecision
from ..geometry import Bounds, RelativePoint, Transform
from ..identity import ViewIdentity
from ..layout import (
    Axes,
    AxisSet,
    Dimension,
    FitMeasurement,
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
from ..sizing import SizeContribution, SizeDerivation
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
            sizing=main.plan.sizing,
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
                        sizing=measured.plan.sizing,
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
            sizing=measured.plan.sizing if self.anchor is None else None,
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
            sizing=context.sizing_of(measured).padded(
                insets.horizontal, insets.vertical
            )
            if context.tracing
            else None,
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

        required = dimensions(measured.geometry.fitting_bounds)
        sizing = None
        if context.tracing:
            source = context.sizing_of(measured)

            def dimension(axis: Dimension, extent: Length) -> SizeContribution:
                offered = getattr(proposal, axis)
                maximum = getattr(s, "max_" + axis)
                if (
                    getattr(s, axis) is not None
                    or (maximum is unbounded and offered is not None)
                    or (offered is None and getattr(s, "ideal_" + axis) is not None)
                ):
                    return SizeContribution(axis, extent, "fixed", label="frame")
                child_size = source.dimension(axis)
                if maximum is not None or getattr(s, "min_" + axis) is not None:
                    return SizeContribution(
                        axis, extent, "clamp", (child_size,), "frame"
                    )
                return child_size

            sizing = SizeDerivation(
                dimension("width", required[0]), dimension("height", required[1])
            )
        return _aligned(
            child,
            measured,
            *dimensions(measured.geometry.bounds),
            s.alignment,
            required=required,
            sizing=sizing,
        )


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
        search = (
            FitSearch[ViewIdentity](proposal, self.axes) if context.tracing else None
        )
        for child in children[:-1]:
            try:
                if ideal is not None:
                    trial = child.measure(
                        ideal,
                        observe=search.observe(child.view_identity, "ideal")
                        if search
                        else None,
                    )
                    if not trial.fits(proposal, self.axes):
                        continue
                measured = child.measure(
                    proposal,
                    observe=search.observe(child.view_identity, "proposed")
                    if search
                    else None,
                )
            except LayoutOverflow:
                continue
            if measured.fits(proposal, self.axes):
                break
        else:
            child = children[-1]
            measured = child.measure(
                proposal,
                observe=search.observe(child.view_identity, "fallback")
                if search
                else None,
            )
        fit = None
        if search:
            fit = AlternativeFitDecision(
                search.axes,
                search.candidates,
                search.index(child.view_identity),
                self.measurement,
            )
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
    sizes: FontSizeRange | FontSizeSet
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
        search = FitSearch[Length](proposal, self.axes) if context.tracing else None

        def probe(size: Length) -> Measurement:
            return child.measure(
                proposal,
                observe=search.observe(size, "font") if search else None,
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
            fit = FontFitDecision(
                search.axes,
                search.candidates,
                search.index(size),
                self.sizes,
                "binary" if monotone else "descending",
            )
        return LayoutPlan.wrapping(
            primary, decisions=LayoutDecisions(font_size=size), fit=fit
        )


@dataclass(frozen=True)
class VariantLayout:
    """Record the selected key while using the ordinary reservation policies."""

    capabilities = staticmethod(LayoutCapabilities.preserving)
    key: Hashable
    reservation: ReservedSizeLayout | None

    def measure(
        self,
        proposal: ProposedSize,
        children: Sequence[LayoutChild],
        context: LayoutContext,
    ) -> LayoutPlan:
        if self.reservation:
            plan = self.reservation.measure(proposal, children, context)
            return replace(plan, decisions=replace(plan.decisions, variant=self.key))
        (child,) = children
        selected = child.measure(proposal)
        return LayoutPlan.wrapping(
            Placement(child, selected),
            decisions=LayoutDecisions(variant=self.key),
            sizing=context.sizing_of(selected, variants=(self.key,))
            if context.tracing
            else None,
        )


@dataclass(frozen=True)
class ReservedSizeLayout:
    capabilities = staticmethod(LayoutCapabilities.preserving)

    axes: Axes
    alignment: RelativePoint
    variants: tuple[Hashable, ...] = ()

    def measure(
        self,
        proposal: ProposedSize,
        children: Sequence[LayoutChild],
        context: LayoutContext,
    ) -> LayoutPlan:
        # Each view sees the same proposal, including the width for wrapping.
        plans = [child.measure(proposal) for child in children]
        axes = AxisSet.of(self.axes)
        sizing = None
        if context.tracing:
            inputs = [
                context.sizing_of(
                    p, variants=(self.variants[i],) if self.variants else ()
                )
                for i, p in enumerate(plans)
            ]
            sizing = SizeDerivation(
                SizeContribution.maximum("width", [s.width for s in inputs])
                if axes.width
                else inputs[0].width,
                SizeContribution.maximum("height", [s.height for s in inputs])
                if axes.height
                else inputs[0].height,
            )
        main = plans[0]

        def dimensions(boxes: list[Bounds]) -> tuple[Length, Length]:
            return (
                boxes[0].width if not axes.width else max(b.width for b in boxes),
                boxes[0].height if not axes.height else max(b.height for b in boxes),
            )

        width, height = dimensions([p.geometry.bounds for p in plans])
        violations: list[LayoutViolation] = []
        for i, (child, ref) in enumerate(zip(children[1:], plans[1:]), 1):
            offset = ref.geometry.aligned(width, height, self.alignment)
            nested = ref.plan.reference_violations(
                child.view_identity, Transform(offset.x, offset.y), self.axes
            )
            if self.variants:
                nested = tuple(
                    replace(v, variants=(self.variants[i], *v.variants)) for v in nested
                )
            violations.extend(nested)
        return _aligned(
            children[0],
            main,
            width,
            height,
            self.alignment,
            required=dimensions([p.geometry.fitting_bounds for p in plans]),
            sizing=sizing,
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
    sizing: SizeDerivation | None = None,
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
                sizing=measured.plan.sizing,
            ),
        )
    return LayoutPlan.wrapping(
        placement, geometry=geometry, violations=violations, sizing=sizing
    )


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
        sizing = None
        if context.tracing:
            source = context.sizing_of(measured)

            def transformed(axis: Dimension) -> SizeContribution:
                parts = tuple(
                    c
                    for c in (source.width, source.height)
                    if AxisSet.of(c.axis).rotated(self.degrees).on(axis)
                )
                return SizeContribution(
                    axis,
                    getattr(primary.fitting_bounds, axis),
                    "transform",
                    parts,
                    f"rotation {self.degrees:g}°",
                )

            sizing = SizeDerivation(transformed("width"), transformed("height"))
        return LayoutPlan.box(
            w, h, (primary,), fitting_bounds=primary.fitting_bounds, sizing=sizing
        ).forwarding(primary)

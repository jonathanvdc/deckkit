from __future__ import annotations

from collections.abc import Hashable, Sequence
from dataclasses import dataclass, replace

from ..._font_fitting import (
    FontFitDecision,
    FontSize,
    FontSizeRange,
    FontSizeSet,
    SharedFontSize,
)
from ...fitting import (
    BinarySearch,
    DescendingSearch,
    select_first_fitting,
    select_largest_fitting,
)
from ...geometry import RelativePoint, Transform, rotated_size
from ...units import Length
from .. import (
    Axes,
    AxisSet,
    Contains,
    Dimension,
    FitMeasurement,
    LayoutChild,
    LayoutChildInfo,
    LayoutContext,
    LayoutDecisions,
    LayoutDependencies,
    LayoutDimension,
    LayoutExports,
    LayoutOccurrence,
    LayoutOverflow,
    LayoutPlan,
    LayoutSize,
    LayoutValueKey,
    LayoutValues,
    LayoutViolation,
    Measurement,
    ProposedSize,
    SharedWidth,
    SharedWidthGroup,
)
from ..specifications import (
    EdgeInsets,
    EdgeSet,
    FlexRange,
    FrameMaximum,
    FrameSpec,
    padding_insets,
    unbounded,
)
from .containers import FlexHeight, FlexWidth


def _content_preferences(children: Sequence[LayoutOccurrence]) -> LayoutValues:
    return children[0].traits.preferences


@dataclass(frozen=True)
class LayeredLayout:
    guide_exports = ()
    preferences = staticmethod(_content_preferences)
    dependencies = staticmethod(LayoutDependencies.combining)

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
        layer = decoration.measure(
            proposal.replacing(
                width=main.allocation.width,
                height=main.allocation.height,
                stack_axis=None,
            )
        )
        foreground = main.place()
        secondary = layer.place(
            (main.width - layer.width) * self.alignment.x,
            (main.height - layer.height) * self.alignment.y,
            propagates_guides=False,
            contributes_to_fit=False,
        )
        placements = (
            (foreground, secondary) if self.in_front else (secondary, foreground)
        )
        return LayoutPlan(main.geometry, placements, forward_from=primary.view_identity)


@dataclass(frozen=True)
class PlacementLayout:
    guide_exports = ()
    dependencies = staticmethod(LayoutDependencies.combining)

    x: Length
    y: Length
    anchor: RelativePoint | None

    def preferences(self, children: Sequence[LayoutOccurrence]) -> LayoutValues:
        values = _content_preferences(children)
        if self.anchor is None:
            return values
        # Positioning fills both offered axes, even around fixed content.
        return values.with_value(FlexWidth, FlexRange()).with_value(
            FlexHeight, FlexRange()
        )

    def measure(
        self,
        proposal: ProposedSize,
        children: Sequence[LayoutChild],
        context: LayoutContext,
    ) -> LayoutPlan:
        (child,) = children
        measured = child.measure(proposal)
        x, y = self.x, self.y
        geometry = measured.geometry
        if self.anchor is not None:
            x -= measured.width * self.anchor.x
            y -= measured.height * self.anchor.y
            geometry = geometry.filling(proposal)
        placement = measured.place(
            x, y, propagates_guides=self.anchor is not None, forwards_shadow=True
        )
        axes = AxisSet(proposal.width is not None, proposal.height is not None)
        return LayoutPlan(
            geometry,
            (placement,),
            forward_from=child.view_identity,
            constraints=(Contains(placement, axes),)
            if self.anchor is not None and axes
            else (),
            exports=LayoutExports(
                vertical_guides=measured.result.exports.vertical_guides
                if self.anchor is None
                else {}
            ),
        )


@dataclass(frozen=True, init=False)
class PaddingLayout:
    guide_exports = ()
    dependencies = staticmethod(LayoutDependencies.preserving)

    insets: EdgeInsets

    def __init__(
        self, amount: Length | EdgeInsets, edges: EdgeSet | None = None
    ) -> None:
        object.__setattr__(self, "insets", padding_insets(amount, edges))

    def preferences(self, children: Sequence[LayoutOccurrence]) -> LayoutValues:
        values = _content_preferences(children)

        width = (values.get(FlexWidth) or FlexRange()).padded(self.insets.horizontal)
        height = (values.get(FlexHeight) or FlexRange()).padded(self.insets.vertical)
        return values.with_value(FlexWidth, width).with_value(FlexHeight, height)

    def measure(
        self,
        proposal: ProposedSize,
        children: Sequence[LayoutChild],
        context: LayoutContext,
    ) -> LayoutPlan:
        (child,) = children
        insets = self.insets
        measured = child.measure(proposal.inset(insets.horizontal, insets.vertical))
        return LayoutPlan.wrapping(
            measured.place(insets.leading, insets.top),
            geometry=measured.geometry.padded(insets.horizontal, insets.vertical),
        )


@dataclass(frozen=True)
class _FrameAxis:
    offered: LayoutDimension | None
    fixed: LayoutDimension | None
    minimum: Length | None
    maximum: Length | None

    @classmethod
    def resolve(
        cls,
        proposal: ProposedSize,
        axis: Dimension,
        exact: Length | None,
        minimum: Length | None,
        ideal: Length | None,
        maximum: FrameMaximum | None,
    ) -> _FrameAxis:
        offered = proposal.dimension(axis)
        if exact is not None:
            fixed = proposal.fixed(axis, exact, "frame")
            return cls(fixed, fixed, None, None)
        limit = maximum if isinstance(maximum, Length) else None
        use_ideal = offered is None and ideal is not None
        if offered is None and ideal is not None:
            offered = proposal.fixed(axis, ideal, "ideal frame")
        if offered and (minimum is not None or limit is not None):
            offered = offered.clamped(minimum, limit, label="frame")
        return cls(
            offered,
            offered if maximum is unbounded or use_ideal else None,
            minimum,
            limit,
        )

    def apply(self, child: LayoutDimension) -> LayoutDimension:
        if self.fixed:
            return self.fixed
        if self.minimum is None and self.maximum is None:
            return child
        return child.clamped(self.minimum, self.maximum, label="frame")


@dataclass(frozen=True)
class FrameLayout:
    guide_exports = ()
    dependencies = staticmethod(LayoutDependencies.preserving)

    spec: FrameSpec

    def preferences(self, children: Sequence[LayoutOccurrence]) -> LayoutValues:
        values = _content_preferences(children)
        spec = self.spec
        width = (values.get(FlexWidth) or FlexRange()).framed(
            spec.width, spec.min_width, spec.max_width
        )
        height = (values.get(FlexHeight) or FlexRange()).framed(
            spec.height, spec.min_height, spec.max_height
        )
        return values.with_value(FlexWidth, width).with_value(FlexHeight, height)

    def measure(
        self,
        proposal: ProposedSize,
        children: Sequence[LayoutChild],
        context: LayoutContext,
    ) -> LayoutPlan:
        (child,) = children
        s = self.spec
        horizontal = _FrameAxis.resolve(
            proposal, "width", s.width, s.min_width, s.ideal_width, s.max_width
        )
        vertical = _FrameAxis.resolve(
            proposal, "height", s.height, s.min_height, s.ideal_height, s.max_height
        )
        measured = child.measure(
            proposal.replacing(width=horizontal.offered, height=vertical.offered)
        )

        def frame(size: LayoutSize) -> LayoutSize:
            return LayoutSize(horizontal.apply(size.width), vertical.apply(size.height))

        return LayoutPlan.framing(
            measured,
            frame(measured.allocation),
            s.alignment,
            required=frame(measured.size),
        )


@dataclass(frozen=True)
class ViewThatFitsLayout:
    guide_exports = ()
    dependencies = staticmethod(LayoutDependencies.combining)

    axes: Axes
    measurement: FitMeasurement

    def measure(
        self,
        proposal: ProposedSize,
        children: Sequence[LayoutChild],
        context: LayoutContext,
    ) -> LayoutPlan:
        return select_first_fitting(
            children, proposal, axes=self.axes, measurement=self.measurement
        ).wrapping()


@dataclass(frozen=True)
class FontParticipantLayout:
    guide_exports = ()
    preferences = staticmethod(_content_preferences)

    def dependencies(self, children: Sequence[LayoutChildInfo]) -> LayoutDependencies:
        (child,) = children
        inner = child.dependencies
        outer = inner.providing(FontSize).reading(SharedFontSize, required=True)
        # Both inputs now receive the same value. Recompute the guarantee
        # even if nested participants already marked their own input safe.
        if inner.is_monotone(FontSize) and inner.is_monotone(SharedFontSize):
            return replace(outer, monotone=outer.monotone | {SharedFontSize})
        return outer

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
            measured.place(), decisions=LayoutDecisions(font_size=size)
        )


@dataclass(frozen=True)
class FitFontLayout:
    guide_exports = ()
    preferences = staticmethod(_content_preferences)
    sizes: FontSizeRange | FontSizeSet
    axes: Axes

    def dependencies(self, children: Sequence[LayoutChildInfo]) -> LayoutDependencies:
        (child,) = children
        if SharedFontSize not in child.dependencies.required:
            raise ValueError(
                "FontSizeGroup has no participants. Call fit_font() on the views "
                "that should share its size."
            )
        return LayoutDependencies.combining(children).providing(
            FontSize, SharedFontSize
        )

    def measure(
        self,
        proposal: ProposedSize,
        children: Sequence[LayoutChild],
        context: LayoutContext,
    ) -> LayoutPlan:
        (child,) = children

        base = context.environment.without(FontSize)
        selection = select_largest_fitting(
            self.sizes,
            child,
            proposal,
            axes=self.axes,
            environment=lambda size: base.with_value(SharedFontSize, size),
            strategy=BinarySearch()
            if child.dependencies.is_monotone(SharedFontSize)
            else DescendingSearch(),
            phase="font",
            describe=lambda search: FontFitDecision.from_search(search, self.sizes),
        )
        return selection.wrapping(decisions=LayoutDecisions(font_size=selection.value))


def _measure_variant(
    child: LayoutChild, proposal: ProposedSize, key: Hashable
) -> Measurement:
    try:
        return child.measure(proposal)
    except LayoutOverflow as error:
        raise error.in_variant(key) from error


@dataclass(frozen=True)
class VariantLayout:
    """Record the selected key while using the ordinary reservation policies."""

    guide_exports = ()
    dependencies = staticmethod(LayoutDependencies.preserving)
    key: Hashable
    reservation: ReservedSizeLayout | None

    def preferences(self, children: Sequence[LayoutOccurrence]) -> LayoutValues:
        # Bounds describe the slot. A variant's weight belongs to that variant.
        values = (
            self.reservation.preferences(children)
            if self.reservation
            else _content_preferences(children)
        )
        return values.selecting(FlexWidth, FlexHeight)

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
        selected = _measure_variant(child, proposal, self.key)
        return LayoutPlan.wrapping(
            selected.place(),
            decisions=LayoutDecisions(variant=self.key),
            geometry=selected.geometry.variant(self.key),
        )


@dataclass(frozen=True)
class ReservedSizeLayout:
    guide_exports = ()
    dependencies = staticmethod(LayoutDependencies.preserving)

    axes: Axes
    alignment: RelativePoint
    variants: tuple[Hashable, ...] = ()

    def preferences(self, children: Sequence[LayoutOccurrence]) -> LayoutValues:
        values = _content_preferences(children)
        axes = AxisSet.of(self.axes)

        def largest(key: LayoutValueKey[FlexRange]) -> FlexRange:
            bounds = [c.traits.preferences.get(key) or FlexRange() for c in children]
            caps = [b.maximum for b in bounds if b.maximum is not None]
            return FlexRange(
                max(b.minimum for b in bounds),
                max(caps) if len(caps) == len(bounds) else None,
            )

        if axes.width:
            values = values.with_value(FlexWidth, largest(FlexWidth))
        if axes.height:
            values = values.with_value(FlexHeight, largest(FlexHeight))
        return values

    def measure(
        self,
        proposal: ProposedSize,
        children: Sequence[LayoutChild],
        context: LayoutContext,
    ) -> LayoutPlan:
        # Each view sees the same proposal, including the width for wrapping.
        plans = [
            _measure_variant(child, proposal, self.variants[i])
            if self.variants
            else child.measure(proposal)
            for i, child in enumerate(children)
        ]
        axes = AxisSet.of(self.axes)
        main = plans[0]
        allocation = LayoutSize.maximum(
            [
                p.allocation.variant(self.variants[i])
                if self.variants
                else p.allocation
                for i, p in enumerate(plans)
            ],
            width=axes.width,
            height=axes.height,
        )
        required = LayoutSize.maximum(
            [
                p.size.variant(self.variants[i]) if self.variants else p.size
                for i, p in enumerate(plans)
            ],
            width=axes.width,
            height=axes.height,
        )
        width, height = allocation.width.value, allocation.height.value
        violations: list[LayoutViolation] = []
        for i, ref in enumerate(plans[1:], 1):
            offset = ref.geometry.aligned(width, height, self.alignment)
            nested = ref.projected_violations(Transform(offset.x, offset.y), self.axes)
            if self.variants:
                nested = tuple(
                    replace(v, variants=(self.variants[i], *v.variants)) for v in nested
                )
            violations.extend(nested)
        return LayoutPlan.framing(
            main,
            allocation,
            self.alignment,
            required=required,
            violations=tuple(violations),
        )


@dataclass(frozen=True)
class RotationLayout:
    guide_exports = ()
    dependencies = staticmethod(LayoutDependencies.combining)

    degrees: float

    def preferences(self, children: Sequence[LayoutOccurrence]) -> LayoutValues:
        values = _content_preferences(children)
        if self.degrees % 180 == 0:
            return values
        w = values.get(FlexWidth) or FlexRange()
        h = values.get(FlexHeight) or FlexRange()
        if self.degrees % 180 == 90:
            return values.with_value(FlexWidth, h).with_value(FlexHeight, w)
        x, y = rotated_size(w.minimum, h.minimum, self.degrees)
        if w.maximum is None or h.maximum is None:
            width, height = FlexRange(x), FlexRange(y)
        else:
            u, v = rotated_size(w.maximum, h.maximum, self.degrees)
            width, height = FlexRange(x, u), FlexRange(y, v)
        return values.with_value(FlexWidth, width).with_value(FlexHeight, height)

    def measure(
        self,
        proposal: ProposedSize,
        children: Sequence[LayoutChild],
        context: LayoutContext,
    ) -> LayoutPlan:
        (child,) = children
        # Quarter turns exchange the two independent limits exactly. An
        # oblique bounding box has no such inverse for an unknown child.
        offer = proposal.transposed() if self.degrees % 180 == 90 else proposal
        return LayoutPlan.rotating(child.measure(offer), self.degrees)


@dataclass(frozen=True)
class SharedWidthLayout:
    """Center one child within the widest ideal width in its group."""

    guide_exports = ()
    group: SharedWidthGroup

    dependencies = staticmethod(LayoutDependencies.combining)

    def relationships(
        self, children: Sequence[LayoutOccurrence]
    ) -> tuple[SharedWidth, ...]:
        (child,) = children
        return (SharedWidth(self.group, child),)

    def measure(
        self,
        proposal: ProposedSize,
        children: Sequence[LayoutChild],
        context: LayoutContext,
    ) -> LayoutPlan:
        (child,) = children
        plan = child.measure(ProposedSize())
        width = context.shared_width(self.group)
        return LayoutPlan.box(
            width,
            plan.allocation.height,
            (plan.place((width.value - plan.width) / 2),),
        )

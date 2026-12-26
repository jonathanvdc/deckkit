from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from .._font_fitting import FontCandidates
from ..geometry import RelativePoint
from ..layout import (
    Axes,
    FitMeasurement,
    LayoutChild,
    LayoutContext,
    LayoutOverflow,
    LayoutPlan,
    Overflow,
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
from ._content import content


@dataclass(frozen=True)
class LayeredLayout:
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
        return content(
            main.width, main.height, placements, fit_size=main.fit_size
        ).forwarding(foreground)


@dataclass(frozen=True)
class PlacementLayout:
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
        plan = child.measure(proposal)
        x, y = self.x, self.y
        width, height = plan.width, plan.height
        overflow = Overflow()
        if self.anchor is not None:
            x -= plan.width * self.anchor.x
            y -= plan.height * self.anchor.y
            width = proposal.width if proposal.width is not None else width
            height = proposal.height if proposal.height is not None else height
            overflow = Overflow(
                proposal.width is not None and (x < pt(0) or x + plan.width > width),
                proposal.height is not None and (y < pt(0) or y + plan.height > height),
            )
        wrapper = LayoutPlan(
            width,
            height,
            (
                Placement(
                    child,
                    plan,
                    x,
                    y,
                    propagates_guides=self.anchor is not None,
                    forwards_shadow=True,
                ),
            ),
            {"content_offset": (x, y), "content_size": (plan.width, plan.height)},
            overflow=overflow,
            vertical_guides=plan.vertical_guides if self.anchor is None else {},
        )
        return wrapper.forwarding(wrapper.placements[0])


def _subtract(value: Length | None, amount: Length) -> Length | None:
    return None if value is None else max(pt(0), value - amount)


@dataclass(frozen=True, init=False)
class PaddingLayout:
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
        plan = child.measure(
            ProposedSize(
                _subtract(proposal.width, insets.horizontal),
                _subtract(proposal.height, insets.vertical),
                proposal.stack_axis,
            )
        )
        wrapper = LayoutPlan(
            plan.width + insets.horizontal,
            plan.height + insets.vertical,
            (Placement(child, plan, insets.leading, insets.top, forwards_shadow=True),),
            {
                "content_offset": (insets.leading, insets.top),
                "content_size": (plan.width, plan.height),
            },
        )
        return wrapper.forwarding(wrapper.placements[0])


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
        plan = child.measure(child_proposal)
        width = _frame_dimension(
            proposal.width, plan.width, s.width, s.min_width, s.ideal_width, s.max_width
        )
        height = _frame_dimension(
            proposal.height,
            plan.height,
            s.height,
            s.min_height,
            s.ideal_height,
            s.max_height,
        )
        return _aligned(child, plan, width, height, s.alignment)


@dataclass(frozen=True)
class ViewThatFitsLayout:
    axes: Axes
    measurement: FitMeasurement

    def measure(
        self,
        proposal: ProposedSize,
        children: Sequence[LayoutChild],
        context: LayoutContext,
    ) -> LayoutPlan:
        ideal = proposal.ideal(self.axes) if self.measurement == "ideal" else None
        for child in children[:-1]:
            try:
                # Ideal size is a preference test. Placement always uses the
                # actual proposal so flexible children can fill their slots.
                if ideal is not None and not child.measure(ideal).fits(
                    proposal, self.axes
                ):
                    continue
                plan = child.measure(proposal)
            except LayoutOverflow:
                continue
            if plan.fits(proposal, self.axes):
                break
        else:
            # Preserve the fallback's actual bounds and overflow diagnostics.
            child = children[-1]
            plan = child.measure(proposal)
        return LayoutPlan.wrapping(Placement(child, plan))


@dataclass(frozen=True)
class FontParticipantLayout:
    monotone_font_fit = True

    def measure(
        self,
        proposal: ProposedSize,
        children: Sequence[LayoutChild],
        context: LayoutContext,
    ) -> LayoutPlan:
        (child,) = children
        size = context.environment.shared_font_size
        if size is None:
            raise ValueError(
                "fit_font() needs an enclosing FontSizeGroup. "
                "For independent fitting, supply minimum and maximum or sizes."
            )
        plan = child.measure(
            proposal, environment=context.environment.with_font_size(size)
        )
        return LayoutPlan.wrapping(Placement(child, plan))


@dataclass(frozen=True)
class FitFontLayout:
    candidates: FontCandidates
    axes: Axes

    def measure(
        self,
        proposal: ProposedSize,
        children: Sequence[LayoutChild],
        context: LayoutContext,
    ) -> LayoutPlan:
        (child,) = children

        def probe(size: Length) -> LayoutPlan:
            return child.measure(
                proposal, environment=context.environment.font_scope(size)
            )

        best = self.candidates.select(
            probe,
            proposal,
            self.axes,
            monotone=child.monotone_font_fit,
        )
        primary = Placement(child, best)
        return LayoutPlan.wrapping(primary)


@dataclass(frozen=True)
class ReservedSizeLayout:
    monotone_font_fit = True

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
        main = plans[0]
        width = main.width if self.axes == "height" else max(p.width for p in plans)
        height = main.height if self.axes == "width" else max(p.height for p in plans)
        overflow = Overflow()
        for ref in plans[1:]:
            overflow |= ref.overflow.on(self.axes)
        return _aligned(
            children[0],
            main,
            width,
            height,
            self.alignment,
            reference_overflow=overflow,
        )


def _aligned(
    child: LayoutChild,
    plan: LayoutPlan,
    width: Length,
    height: Length,
    alignment: RelativePoint,
    *,
    reference_overflow: Overflow | None = None,
) -> LayoutPlan:
    x = (width - plan.width) * alignment.x
    y = (height - plan.height) * alignment.y
    primary = Placement(child, plan, x, y, forwards_shadow=True)
    return LayoutPlan(
        width,
        height,
        (primary,),
        {
            "content_offset": (x, y),
            "content_size": (plan.width, plan.height),
        },
        overflow=(reference_overflow or Overflow())
        | plan.overflow_in(ProposedSize(width, height)),
    ).forwarding(primary)


@dataclass(frozen=True)
class RotationLayout:
    degrees: float

    def measure(
        self,
        proposal: ProposedSize,
        children: Sequence[LayoutChild],
        context: LayoutContext,
    ) -> LayoutPlan:
        from ..geometry import rotated_size

        (child,) = children
        plan = child.measure(proposal)
        w, h = rotated_size(plan.width, plan.height, self.degrees)
        wrapper = content(
            w,
            h,
            (
                Placement(
                    child,
                    plan,
                    (w - plan.width) / 2,
                    (h - plan.height) / 2,
                    rotation=self.degrees,
                ),
            ),
        )
        return wrapper.forwarding(wrapper.placements[0])

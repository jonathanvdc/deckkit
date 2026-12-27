from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from ...geometry import RelativePoint
from ...units import Length, exceeds, matches, pt, require_length, require_positive
from .. import (
    Dimension,
    LayoutChild,
    LayoutChildInfo,
    LayoutContext,
    LayoutDependencies,
    LayoutDimension,
    LayoutOccurrence,
    LayoutPlan,
    LayoutRejection,
    LayoutSize,
    LayoutValueKey,
    LayoutValues,
    Measurement,
    ProposedSize,
    StackAxis,
    VerticalAlignment,
    resolve_vertical_alignment,
)
from ._distribution import distribute

FlexWeight = LayoutValueKey(
    "flex weight", float, validate=lambda w: require_positive(w, "Flex weight")
)
StretchCrossAxis = LayoutValueKey("stretch cross axis", bool)


@dataclass(frozen=True)
class StackLayout:
    axis: StackAxis = "horizontal"
    spacing: Length = pt(16)
    cross_alignment: float = 0.0
    vertical_alignment: VerticalAlignment | None = None

    def dependencies(self, children: Sequence[LayoutChildInfo]) -> LayoutDependencies:
        guide = self.vertical_alignment
        if (
            len(children) > 1
            and guide is not None
            and guide != resolve_vertical_alignment("top")
        ):
            return LayoutDependencies.combining(children)
        if any(
            c.traits.preferences.get(FlexWeight) is not None
            or c.traits.preferences.get(StretchCrossAxis) is True
            for c in children
        ):
            return LayoutDependencies.combining(children)
        return LayoutDependencies.boxes(children)

    def __post_init__(self) -> None:
        if self.axis not in ("horizontal", "vertical"):
            raise ValueError("Stack axis must be horizontal or vertical")
        require_length(self.spacing)
        if self.spacing < pt(0):
            raise ValueError("Spacing must be nonnegative")
        if not 0.0 <= self.cross_alignment <= 1.0:
            raise ValueError("Cross-axis alignment must be between zero and one")
        if self.vertical_alignment is not None and self.axis != "horizontal":
            raise ValueError("Vertical guides require a horizontal stack")

    def measure(
        self,
        proposal: ProposedSize,
        children: Sequence[LayoutChild],
        context: LayoutContext,
    ) -> LayoutPlan:
        return _StackMeasurement(self, proposal, children).plan()


class _StackMeasurement:
    """Negotiate one stack proposal in main and cross coordinates."""

    def __init__(
        self,
        policy: StackLayout,
        proposal: ProposedSize,
        children: Sequence[LayoutChild],
    ) -> None:
        self.policy = policy
        self.proposal = proposal
        self.children = children
        self.horizontal = policy.axis == "horizontal"
        self.main: Dimension = "width" if self.horizontal else "height"
        self.cross: Dimension = "height" if self.horizontal else "width"
        self.stretching: set[int] = set()
        self.weights: dict[int, float] = {}
        self.plans: dict[int, Measurement] = {}
        for i, child in enumerate(children):
            values = child.traits.preferences
            if values.get(StretchCrossAxis):
                self.stretching.add(i)
            weight = values.get(FlexWeight)
            if weight is not None and proposal.dimension(self.main) is not None:
                self.weights[i] = weight

    def probe(
        self,
        i: int,
        main: LayoutDimension | None,
        stretch: LayoutDimension | None = None,
    ) -> Measurement | LayoutRejection:
        cross = stretch if i in self.stretching else self.proposal.dimension(self.cross)
        width, height = (main, cross) if self.horizontal else (cross, main)
        offer = self.proposal.replacing(
            width=width, height=height, stack_axis=self.policy.axis
        )
        child = self.children[i]
        result = child.probe(offer)
        if (
            i in self.stretching
            and stretch is None
            and isinstance(result, LayoutRejection)
            and result.owner == child.view_identity
        ):
            # An unspecified cross size can be too small. Verify the child's
            # own demand as a trial before including it in row/column sizing.
            for limit, demand in result.comparisons:
                if limit.axis == self.cross:
                    return self.probe(i, main, demand)
        return result

    def measure(
        self,
        i: int,
        main: LayoutDimension | None,
        stretch: LayoutDimension | None = None,
    ) -> Measurement:
        result = self.probe(i, main, stretch)
        if isinstance(result, LayoutRejection):
            raise result.exception()
        return result

    def flexible(
        self,
        i: int,
        offer: LayoutDimension,
        stretch: LayoutDimension | None,
        *,
        retry: bool,
    ) -> Measurement | LayoutRejection:
        result = self.probe(i, offer, stretch)
        if isinstance(result, Measurement):
            return result

        # A zero offer can reveal a grid's minimum even if it rejects a
        # finite share. Never lift a descendant's local limit into this axis.
        if offer.value > pt(0):
            probe = self.probe(i, offer.constant(pt(0), "minimum"), stretch)
            if isinstance(probe, Measurement):
                minimum = probe.allocation.dimension(self.main)
                if minimum.value > offer.value:
                    return self.probe(i, minimum, stretch)
        if (
            retry
            and result.owner == self.children[i].view_identity
            and len(result.comparisons) == 1
        ):
            ((limit, demand),) = result.comparisons
            if limit.axis == self.main and matches(limit.value, offer.value):
                return self.probe(i, demand, stretch)
        return result

    def allocate(self, stretch: LayoutDimension | None = None) -> None:
        available = self.proposal.dimension(self.main)
        if available is None or not self.weights:
            return
        gaps = self.policy.spacing * max(0, len(self.children) - 1)
        fixed = [
            p.allocation.dimension(self.main)
            for i, p in self.plans.items()
            if i not in self.weights
        ]
        used = LayoutDimension.total(
            self.main, [self.proposal.fixed(self.main, gaps, "spacing"), *fixed]
        )

        free = (available - used).clamped(minimum=pt(0))

        results = self.split(free, stretch)
        if isinstance(results, LayoutRejection):
            if len(self.weights) == 1:
                raise results.exception()
            # Keep the real rejection unless every child accepts a new
            # split that fits within the original budget.
            trial = self.split(free, stretch, retry=True)
            if isinstance(trial, LayoutRejection):
                raise results.exception()
            sizes = [m.allocation.dimension(self.main) for m in trial.values()]
            if exceeds(LayoutDimension.total(self.main, sizes).value, free.value):
                raise results.exception()
            results = trial
        self.plans.update(results)

    def split(
        self,
        free: LayoutDimension,
        stretch: LayoutDimension | None,
        *,
        retry: bool = False,
    ) -> dict[int, Measurement] | LayoutRejection:
        def respond(
            i: int, offer: LayoutDimension
        ) -> tuple[LayoutDimension, Measurement | LayoutRejection]:
            result = self.flexible(i, offer, stretch, retry=retry)
            if isinstance(result, LayoutRejection):
                # Keep the child active as a capped sibling may release space.
                return offer, result
            return result.allocation.dimension(self.main), result

        plans: dict[int, Measurement] = {}
        failed: dict[int, LayoutRejection] = {}
        for i, result in distribute(free, self.weights, respond).items():
            if isinstance(result, LayoutRejection):
                failed[i] = result
            else:
                plans[i] = result
        if not failed:
            return plans
        # The main-axis requirement may depend on height (or vice versa).
        # Give rejected stretchers one split at their peers' actual size.
        if stretch is None and not self.stretching.isdisjoint(failed):
            peers = {**self.plans, **plans}
            if peers:
                other, _ = self.alignment(peers)
                return self.split(free, other, retry=retry)
        return next(iter(failed.values()))

    def alignment(
        self, plans: dict[int, Measurement]
    ) -> tuple[LayoutDimension, dict[int, Length]]:
        sizes = [p.allocation.dimension(self.cross) for p in plans.values()]
        offsets: dict[int, Length] = {}
        guide = self.policy.vertical_alignment
        if guide is not None:
            guides = {
                i: p.result.vertical_guide(guide)
                for i, p in plans.items()
                if i not in self.stretching
            }
            row_guide = max(guides.values(), default=pt(0))
            offsets = {i: row_guide - value for i, value in guides.items()}
            sizes.extend(
                plans[i].allocation.height.adding(offset, "guide offset")
                for i, offset in offsets.items()
                if offset != pt(0)
            )
        return LayoutDimension.maximum(self.cross, sizes), offsets

    def measure_fixed(self) -> None:
        pending: dict[int, LayoutRejection] = {}
        for i in range(len(self.children)):
            if i in self.weights:
                continue
            initial = self.probe(i, None)
            if isinstance(initial, LayoutRejection):
                if i not in self.stretching:
                    raise initial.exception()
                pending[i] = initial
            else:
                self.plans[i] = initial
        if pending:
            if not self.plans:
                raise next(iter(pending.values())).exception()
            other, _ = self.alignment(self.plans)
            for i in pending:
                self.plans[i] = self.measure(i, None, other)

    def plan(self) -> LayoutPlan:
        self.measure_fixed()
        self.allocate()
        other, offsets = self.alignment(self.plans)
        # Resolve fixed stretchers first. A flexible child's minimum may
        # depend on the cross size, so negotiate its share in allocate().
        changed = not self.stretching.isdisjoint(self.weights)
        for i in sorted(self.stretching.difference(self.weights)):
            initial = self.plans[i]
            final = self.measure(i, None, other)
            self.plans[i] = final
            changed |= not matches(
                initial.allocation.dimension(self.main).value,
                final.allocation.dimension(self.main).value,
            )
            changed |= exceeds(
                final.allocation.dimension(self.cross).value, other.value
            )

        if changed:
            # A transform can couple the axes. Hold the agreed stretch
            # proposal fixed for the new split to avoid circular negotiation.
            self.allocate(stretch=other)
            other, offsets = self.alignment(self.plans)
        return self.arrange(other, offsets)

    def arrange(self, other: LayoutDimension, offsets: dict[int, Length]) -> LayoutPlan:
        ordered = [self.plans[i] for i in range(len(self.children))]
        origins, extent = LayoutDimension.spaced(
            self.main,
            [p.allocation.dimension(self.main) for p in ordered],
            self.policy.spacing,
        )
        placements = []
        for i, (measured, origin) in enumerate(zip(ordered, origins)):
            offset = offsets.get(
                i,
                (other.value - measured.allocation.dimension(self.cross).value)
                * self.policy.cross_alignment,
            )
            placements.append(
                measured.place(
                    origin if self.horizontal else offset,
                    offset if self.horizontal else origin,
                    propagates_guides=i not in self.stretching,
                )
            )
        size = (
            LayoutSize(extent, other) if self.horizontal else LayoutSize(other, extent)
        )
        return LayoutPlan.container(size, placements)


@dataclass(frozen=True)
class OverlayLayout:
    dependencies = staticmethod(LayoutDependencies.combining)

    alignment: RelativePoint = RelativePoint.center

    def measure(
        self,
        proposal: ProposedSize,
        children: Sequence[LayoutChild],
        context: LayoutContext,
    ) -> LayoutPlan:
        offer = proposal.replacing(stack_axis=None)
        initial = LayoutSize.maximum(
            [child.measure(offer).allocation for child in children]
        )
        resolved = offer.replacing(width=initial.width, height=initial.height)
        plans = [child.measure(resolved) for child in children]
        allocation = LayoutSize.maximum([initial, *(p.allocation for p in plans)])
        width, height = allocation.width.value, allocation.height.value
        placements = tuple(
            measured.place(
                (width - measured.width) * self.alignment.x,
                (height - measured.height) * self.alignment.y,
            )
            for measured in plans
        )
        return LayoutPlan.container(allocation, placements)


@dataclass(frozen=True)
class PassthroughLayout:
    forwarded_values: tuple[LayoutValueKey[Any], ...] = ()
    forwarded_preferences: tuple[LayoutValueKey[Any], ...] = ()
    dependencies = staticmethod(LayoutDependencies.boxes)

    def preferences(self, children: Sequence[LayoutOccurrence]) -> LayoutValues:
        (child,) = children
        return child.traits.preferences.selecting(*self.forwarded_preferences)

    def measure(
        self,
        proposal: ProposedSize,
        children: Sequence[LayoutChild],
        context: LayoutContext,
    ) -> LayoutPlan:
        (child,) = children
        measured = child.measure(proposal)
        primary = measured.place()
        if self.forwarded_values:
            return LayoutPlan.wrapping(
                primary, values=measured.values.selecting(*self.forwarded_values)
            )
        return LayoutPlan.wrapping(primary)

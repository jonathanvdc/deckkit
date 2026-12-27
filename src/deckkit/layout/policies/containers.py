from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from ...geometry import RelativePoint
from ...units import Length, pt, require_length
from .. import (
    Dimension,
    LayoutChild,
    LayoutChildInfo,
    LayoutContext,
    LayoutDependencies,
    LayoutDimension,
    LayoutPlan,
    LayoutSize,
    LayoutValueKey,
    Measurement,
    ProposedSize,
    StackAxis,
    VerticalAlignment,
    resolve_vertical_alignment,
)


def _flex_shares(
    children: Sequence[LayoutChild],
    indices: list[int],
    remaining: LayoutDimension,
    axis: StackAxis,
) -> dict[int, LayoutDimension]:
    dimension = 0 if axis == "horizontal" else 1
    floors = {
        i: (children[i].traits.flex_minimum or (pt(0), pt(0)))[dimension]
        for i in indices
    }
    # Reserve the most demanding floors first, then share the remaining space
    # by weight once every unassigned child can receive at least its minimum.
    ordered = sorted(
        indices, key=lambda i: floors[i].points / children[i].traits.flex, reverse=True
    )
    weights = []
    weight = 0.0
    for i in reversed(ordered):
        weight += children[i].traits.flex
        weights.append(weight)
    shares: dict[int, LayoutDimension] = {}
    for index, (child_index, weight) in enumerate(zip(ordered, reversed(weights))):
        child_weight = children[child_index].traits.flex
        floor = floors[child_index]
        if floor <= remaining.value * (child_weight / weight):
            shares.update(
                (i, remaining * (children[i].traits.flex / weight))
                for i in ordered[index:]
            )
            break
        shares[child_index] = remaining.constant(floor, "flex minimum")
        remaining = remaining.subtracting(floor, "flex minimum").clamped(minimum=pt(0))
    return shares


@dataclass(frozen=True)
class StackLayout:
    axis: StackAxis = "horizontal"
    spacing: Length = pt(16)
    cross_alignment: float = 0.0
    vertical_alignment: VerticalAlignment | None = None

    def dependencies(self, children: Sequence[LayoutChildInfo]) -> LayoutDependencies:
        # Only an unmodified top guide is guaranteed to stay at zero.
        # An inherited guide can move even if the child's size stays fixed.
        guide = self.vertical_alignment
        if (
            len(children) > 1
            and guide is not None
            and (
                guide != resolve_vertical_alignment("top")
                or any(guide in c.traits.guide_overrides for c in children)
            )
        ):
            return LayoutDependencies.combining(children)
        if any(c.traits.flex or c.traits.stretches_cross_axis for c in children):
            return LayoutDependencies.combining(children)
        return LayoutDependencies.preserving(children)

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
        horizontal = self.axis == "horizontal"
        main_axis: Dimension = "width" if horizontal else "height"
        cross_axis: Dimension = "height" if horizontal else "width"
        available = proposal.dimension(main_axis)
        cross_proposal = proposal.dimension(cross_axis)

        def request(
            value: LayoutDimension | None, cross_size: LayoutDimension | None
        ) -> ProposedSize:
            width, height = (value, cross_size) if horizontal else (cross_size, value)
            return proposal.replacing(width=width, height=height, stack_axis=self.axis)

        stretching = tuple(child.traits.stretches_cross_axis for child in children)
        plans: dict[int, Measurement] = {}
        gaps = self.spacing * max(0, len(children) - 1)
        flexible = []
        for i, child in enumerate(children):
            if child.traits.flex:
                flexible.append(i)
            else:
                plans[i] = child.measure(
                    request(None, None if stretching[i] else cross_proposal)
                )
        shares = {}
        if available is not None and flexible:
            used = LayoutDimension.total(
                main_axis,
                [
                    proposal.fixed(main_axis, gaps, "spacing"),
                    *(p.allocation.dimension(main_axis) for p in plans.values()),
                ],
            )
            shares = _flex_shares(
                children, flexible, (available - used).clamped(minimum=pt(0)), self.axis
            )
        for i in flexible:
            plans[i] = children[i].measure(
                request(shares.get(i), None if stretching[i] else cross_proposal)
            )
        cross_sizes = [p.allocation.dimension(cross_axis) for p in plans.values()]
        guide_offsets: dict[int, Length] = {}
        if self.vertical_alignment is not None:
            guides = {
                i: measured.result.vertical_guide(self.vertical_alignment)
                for i, measured in plans.items()
                if not stretching[i]
            }
            row_guide = max(guides.values(), default=pt(0))
            guide_offsets = {i: row_guide - value for i, value in guides.items()}
            cross_sizes.extend(
                plans[i].allocation.height.adding(offset, "guide offset")
                for i, offset in guide_offsets.items()
                if offset != pt(0)
            )
        other = LayoutDimension.maximum(cross_axis, cross_sizes)
        # Stretching children establish their minimum before receiving the
        # resolved cross size. Preserve their original main-axis proposals.
        for i, stretches in enumerate(stretching):
            if stretches:
                plans[i] = children[i].measure(request(shares.get(i), other))
        origins, extent = LayoutDimension.spaced(
            main_axis,
            [plans[i].allocation.dimension(main_axis) for i in range(len(children))],
            self.spacing,
        )
        placements = []
        for i in range(len(children)):
            measured = plans[i]
            cross_offset = guide_offsets.get(
                i,
                (other.value - measured.allocation.dimension(cross_axis).value)
                * self.cross_alignment,
            )
            placements.append(
                measured.place(
                    origins[i] if horizontal else cross_offset,
                    cross_offset if horizontal else origins[i],
                    propagates_guides=not stretching[i],
                )
            )
        size = LayoutSize(extent, other) if horizontal else LayoutSize(other, extent)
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
    dependencies = staticmethod(LayoutDependencies.preserving)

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

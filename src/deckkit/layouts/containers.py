from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from ..geometry import RelativePoint
from ..layout import (
    LayoutChild,
    LayoutContext,
    LayoutPlan,
    Placement,
    ProposedSize,
    StackAxis,
)
from ..units import Length, pt, require_length
from ._content import content


def _flex_shares(
    children: Sequence[LayoutChild],
    indices: list[int],
    remaining: Length,
    axis: StackAxis,
) -> dict[int, Length]:
    dimension = 0 if axis == "horizontal" else 1
    floors = {
        i: (getattr(children[i], "flex_minimum", None) or (pt(0), pt(0)))[dimension]
        for i in indices
    }
    # Reserve the most demanding floors first, then share the remaining space
    # by weight once every unassigned child can receive at least its minimum.
    ordered = sorted(
        indices, key=lambda i: floors[i].points / children[i].flex, reverse=True
    )
    weights = []
    weight = 0.0
    for i in reversed(ordered):
        weight += children[i].flex
        weights.append(weight)
    shares: dict[int, Length] = {}
    for index, (child_index, weight) in enumerate(zip(ordered, reversed(weights))):
        child_weight = children[child_index].flex
        floor = floors[child_index]
        if floor <= remaining * (child_weight / weight):
            shares.update(
                (i, remaining * (children[i].flex / weight)) for i in ordered[index:]
            )
            break
        shares[child_index] = floor
        remaining = max(pt(0), remaining - floor)
    return shares


@dataclass(frozen=True)
class StackLayout:
    axis: StackAxis = "horizontal"
    spacing: Length = pt(16)
    cross_alignment: float = 0.0

    def __post_init__(self) -> None:
        if self.axis not in ("horizontal", "vertical"):
            raise ValueError("Stack axis must be horizontal or vertical")
        require_length(self.spacing)
        if self.spacing < pt(0):
            raise ValueError("Spacing must be nonnegative")
        if not 0.0 <= self.cross_alignment <= 1.0:
            raise ValueError("Cross-axis alignment must be between zero and one")

    def measure(
        self,
        proposal: ProposedSize,
        children: Sequence[LayoutChild],
        context: LayoutContext,
    ) -> LayoutPlan:
        horizontal = self.axis == "horizontal"
        available = proposal.width if horizontal else proposal.height
        cross_proposal = proposal.height if horizontal else proposal.width

        def main(plan: LayoutPlan) -> Length:
            return plan.width if horizontal else plan.height

        def cross(plan: LayoutPlan) -> Length:
            return plan.height if horizontal else plan.width

        def request(value: Length | None, cross_size: Length | None) -> ProposedSize:
            return (
                ProposedSize(value, cross_size, self.axis)
                if horizontal
                else ProposedSize(cross_size, value, self.axis)
            )

        stretching = tuple(
            getattr(child, "stretches_cross_axis", False) for child in children
        )
        plans: dict[int, LayoutPlan] = {}
        used = self.spacing * max(0, len(children) - 1)
        flexible = []
        for i, child in enumerate(children):
            if child.flex:
                flexible.append(i)
            else:
                plans[i] = child.measure(
                    request(None, None if stretching[i] else cross_proposal)
                )
                used += main(plans[i])
        shares = (
            _flex_shares(children, flexible, max(pt(0), available - used), self.axis)
            if available is not None
            else {}
        )
        for i in flexible:
            plans[i] = children[i].measure(
                request(shares.get(i), None if stretching[i] else cross_proposal)
            )
        other = max((cross(plan) for plan in plans.values()), default=pt(0))
        # Stretching children establish their minimum before receiving the
        # resolved cross size. Preserve their original main-axis proposals.
        for i, stretches in enumerate(stretching):
            if stretches:
                plans[i] = children[i].measure(request(shares.get(i), other))
        cursor = pt(0)
        placements = []
        for i, child in enumerate(children):
            plan = plans[i]
            cross_offset = (other - cross(plan)) * self.cross_alignment
            placements.append(
                Placement(
                    child,
                    plan,
                    cursor if horizontal else cross_offset,
                    cross_offset if horizontal else cursor,
                )
            )
            cursor += main(plan) + self.spacing
        extent = max(pt(0), cursor - self.spacing)
        width, height = (extent, other) if horizontal else (other, extent)
        return content(width, height, tuple(placements))


@dataclass(frozen=True)
class OverlayLayout:
    alignment: RelativePoint = RelativePoint.center

    def measure(
        self,
        proposal: ProposedSize,
        children: Sequence[LayoutChild],
        context: LayoutContext,
    ) -> LayoutPlan:
        unconstrained_axis = ProposedSize(proposal.width, proposal.height)
        initial = [child.measure(unconstrained_axis) for child in children]
        width = max((plan.width for plan in initial), default=pt(0))
        height = max((plan.height for plan in initial), default=pt(0))
        plans = [child.measure(ProposedSize(width, height)) for child in children]
        width = max([width] + [plan.width for plan in plans])
        height = max([height] + [plan.height for plan in plans])
        placements = tuple(
            Placement(
                child,
                plan,
                (width - plan.width) * self.alignment.x,
                (height - plan.height) * self.alignment.y,
            )
            for child, plan in zip(children, plans)
        )
        return content(width, height, placements)


@dataclass(frozen=True)
class PassthroughLayout:
    def measure(
        self,
        proposal: ProposedSize,
        children: Sequence[LayoutChild],
        context: LayoutContext,
    ) -> LayoutPlan:
        (child,) = children
        plan = child.measure(proposal)
        return content(plan.width, plan.height, (Placement(child, plan),))

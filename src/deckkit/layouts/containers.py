from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, replace

from ..geometry import RelativePoint
from ..layout import (
    Dimension,
    LayoutCapabilities,
    LayoutChild,
    LayoutContext,
    LayoutGeometry,
    LayoutPlan,
    Measurement,
    Placement,
    ProposedSize,
    StackAxis,
    VerticalAlignment,
    resolve_vertical_alignment,
)
from ..sizing import SizeContribution, SizeDerivation
from ..units import Length, pt, require_length


def _container(
    width: Length, height: Length, placements: tuple[Placement, ...]
) -> LayoutPlan:
    fit = None
    if any(p.plan.geometry.fitting_bounds != p.plan.bounds for p in placements):
        fit = LayoutGeometry.union(placements)
    return LayoutPlan.box(width, height, placements, fitting_bounds=fit)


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
    vertical_alignment: VerticalAlignment | None = None

    def capabilities(self, children: Sequence[LayoutChild]) -> LayoutCapabilities:
        # Fixed slots with edge alignment preserve monotonicity. Flex shares,
        # custom guides and cross-axis stretching can change sibling proposals.
        if any(c.flex or c.stretches_cross_axis for c in children) or (
            self.vertical_alignment is not None
            and self.vertical_alignment != resolve_vertical_alignment("top")
        ):
            return LayoutCapabilities.combining(children)
        return LayoutCapabilities.preserving(children)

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
        available = proposal.width if horizontal else proposal.height
        cross_proposal = proposal.height if horizontal else proposal.width

        def main(measured: Measurement) -> Length:
            return measured.width if horizontal else measured.height

        def cross(measured: Measurement) -> Length:
            return measured.height if horizontal else measured.width

        def request(value: Length | None, cross_size: Length | None) -> ProposedSize:
            return (
                ProposedSize(value, cross_size, self.axis)
                if horizontal
                else ProposedSize(cross_size, value, self.axis)
            )

        stretching = tuple(
            getattr(child, "stretches_cross_axis", False) for child in children
        )
        plans: dict[int, Measurement] = {}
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
        other = max((cross(measured) for measured in plans.values()), default=pt(0))
        guide_offsets: dict[int, Length] = {}
        if self.vertical_alignment is not None:
            guides = {
                i: measured.plan.vertical_guide(self.vertical_alignment)
                for i, measured in plans.items()
                if not stretching[i]
            }
            row_guide = max(guides.values(), default=pt(0))
            guide_offsets = {i: row_guide - value for i, value in guides.items()}
            other = max(
                other,
                max(
                    (plans[i].height + offset for i, offset in guide_offsets.items()),
                    default=pt(0),
                ),
            )
        # Stretching children establish their minimum before receiving the
        # resolved cross size. Preserve their original main-axis proposals.
        for i, stretches in enumerate(stretching):
            if stretches:
                plans[i] = children[i].measure(request(shares.get(i), other))
        cursor = pt(0)
        placements = []
        for i, child in enumerate(children):
            measured = plans[i]
            cross_offset = guide_offsets.get(
                i, (other - cross(measured)) * self.cross_alignment
            )
            placements.append(
                Placement(
                    child,
                    measured,
                    cursor if horizontal else cross_offset,
                    cross_offset if horizontal else cursor,
                    propagates_guides=not stretching[i],
                )
            )
            cursor += main(measured) + self.spacing
        extent = max(pt(0), cursor - self.spacing)
        width, height = (extent, other) if horizontal else (other, extent)
        plan = _container(width, height, tuple(placements))
        if context.tracing and placements:
            inputs = [context.sizing_of(p.measurement) for p in placements]
            gaps = self.spacing * (len(placements) - 1)

            def derive(axis: Dimension) -> SizeContribution:
                parts = [item.dimension(axis) for item in inputs]
                main_axis = (axis == "width") == horizontal
                derived = (
                    SizeContribution.total(axis, parts).adding(gaps, "spacing")
                    if main_axis
                    else SizeContribution.maximum(axis, parts)
                )
                actual = getattr(plan.geometry.fitting_bounds, axis)
                if derived.extent != actual or (not main_axis and any(stretching)):
                    return SizeContribution(
                        axis, actual, "transform", tuple(parts), "placed bounds"
                    )
                return derived

            plan = replace(
                plan,
                geometry=replace(
                    plan.geometry,
                    sizing=SizeDerivation(derive("width"), derive("height")),
                ),
            )
        return plan


@dataclass(frozen=True)
class OverlayLayout:
    capabilities = staticmethod(LayoutCapabilities.combining)

    alignment: RelativePoint = RelativePoint.center

    def measure(
        self,
        proposal: ProposedSize,
        children: Sequence[LayoutChild],
        context: LayoutContext,
    ) -> LayoutPlan:
        unconstrained_axis = ProposedSize(proposal.width, proposal.height)
        initial = [child.measure(unconstrained_axis) for child in children]
        width = max((measured.width for measured in initial), default=pt(0))
        height = max((measured.height for measured in initial), default=pt(0))
        plans = [child.measure(ProposedSize(width, height)) for child in children]
        width = max([width] + [measured.width for measured in plans])
        height = max([height] + [measured.height for measured in plans])
        placements = tuple(
            Placement(
                child,
                measured,
                (width - measured.width) * self.alignment.x,
                (height - measured.height) * self.alignment.y,
            )
            for child, measured in zip(children, plans)
        )
        plan = _container(width, height, placements)
        if not context.tracing or not plans:
            return plan
        # Initial probes can establish a larger allocation than the final pass.
        initial_sizes = [context.sizing_of(p, allocation=True) for p in initial]
        final_sizes = [context.sizing_of(p, allocation=True) for p in plans]

        def derive(axis: Dimension) -> SizeContribution:
            extent = getattr(plan.geometry.fitting_bounds, axis)
            if any(p.geometry.fitting_bounds != p.geometry.bounds for p in plans):
                return SizeContribution(
                    axis,
                    extent,
                    "transform",
                    tuple(context.sizing_of(p).dimension(axis) for p in plans),
                    "placed bounds",
                )
            items = [s.dimension(axis) for s in initial_sizes]
            items.extend(
                b.dimension(axis)
                for a, b in zip(initial_sizes, final_sizes)
                if b.dimension(axis).extent > a.dimension(axis).extent
            )
            return SizeContribution.maximum(axis, items)

        return replace(
            plan,
            geometry=replace(
                plan.geometry, sizing=SizeDerivation(derive("width"), derive("height"))
            ),
        )


@dataclass(frozen=True)
class PassthroughLayout:
    capabilities = staticmethod(LayoutCapabilities.preserving)

    def measure(
        self,
        proposal: ProposedSize,
        children: Sequence[LayoutChild],
        context: LayoutContext,
    ) -> LayoutPlan:
        (child,) = children
        measured = child.measure(proposal)
        primary = Placement(child, measured)
        return LayoutPlan.wrapping(primary)

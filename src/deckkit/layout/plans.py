"""Reusable plans and layout composition."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from typing import TYPE_CHECKING, TypeVar

from ..drawables import Bounds
from ..geometry import PathGeometry, RelativePoint, Transform
from ..identity import ViewIdentity
from ..units import Length, pt, require_length
from .axes import Axes, AxisSet
from .constraints import (
    ConstraintFailure,
    FitAssessment,
    FitSummary,
    FitsWithin,
    LayoutConstraint,
    LayoutViolation,
)
from .dimensions import LayoutDimension, LayoutRect, LayoutSize
from .geometry import LayoutGeometry
from .measurement import ChildRole, Measurement
from .placement import (
    LayoutDecisions,
    LayoutExports,
    MemberGeometry,
    NodeGeometry,
    Placement,
    VerticalAlignment,
    VerticalAlignmentName,
    resolve_vertical_alignment,
)
from .proposals import ProposedSize
from .provenance import SizeDerivation

if TYPE_CHECKING:
    from ..fitting import FitDecision


_Payload = TypeVar("_Payload")


@dataclass(frozen=True)
class LayoutPlan:
    geometry: LayoutGeometry
    placements: tuple[Placement, ...] = ()
    payload: object = None
    declared_exports: LayoutExports = field(default_factory=LayoutExports)
    declared_violations: tuple[LayoutViolation, ...] = ()
    decisions: LayoutDecisions = field(default_factory=LayoutDecisions)
    fit: FitDecision[object] | None = field(default=None, compare=False, repr=False)

    constraints: tuple[LayoutConstraint, ...] = ()
    forward_from: ViewIdentity | None = None
    exports: LayoutExports = field(init=False)
    violations: tuple[LayoutViolation, ...] = field(init=False)
    local_overflow: AxisSet = field(init=False)
    overflow: AxisSet = field(init=False)
    _has_selections: bool = field(init=False, repr=False)

    @property
    def sizing(self) -> SizeDerivation | None:
        return self.geometry.sizing

    @classmethod
    def box(
        cls,
        width: Length | LayoutDimension,
        height: Length | LayoutDimension,
        placements: tuple[Placement, ...] = (),
        *,
        fitting_bounds: Bounds | LayoutRect | None = None,
        violations: tuple[LayoutViolation, ...] = (),
        constraints: Sequence[LayoutConstraint] = (),
        payload: object = None,
        exports: LayoutExports | None = None,
    ) -> LayoutPlan:
        geometry = LayoutGeometry.box(width, height, fitting_bounds=fitting_bounds)
        return cls(
            geometry,
            placements,
            payload,
            exports or LayoutExports(),
            violations,
            constraints=tuple(constraints),
        )

    @property
    def width(self) -> Length:
        return self.geometry.bounds.width

    @property
    def height(self) -> Length:
        return self.geometry.bounds.height

    def reference_violations(
        self,
        source: ViewIdentity,
        transform: Transform,
        axes: Axes,
        *,
        offer: ProposedSize | None = None,
    ) -> tuple[LayoutViolation, ...]:
        """Preserve evidence from measured-only children without retaining their plans."""
        if not self.overflow.rotated(transform.angle).on(axes):
            return ()
        # Project axes one placement at a time, exactly as fitting does.
        # Two nested non-orthogonal rotations may cancel geometrically while
        # each still propagates the constraint to both axes.
        evidence = list(self.violations)
        for placement in self.placements:
            if placement.contributes_to_fit and placement.plan.overflow:
                nested = placement.plan.reference_violations(
                    placement.child.view_identity,
                    placement.transform,
                    "both",
                    offer=placement.measurement.proposal,
                )
                if self.decisions.has_variant:
                    nested = tuple(
                        replace(v, variants=(self.decisions.variant, *v.variants))
                        for v in nested
                    )
                evidence.extend(nested)
        return tuple(
            projected.bound(offer.binding) if offer and offer._traced else projected
            for v in evidence
            if (projected := v.projected(source, transform, axes)) is not None
        )

    def require_payload(self, kind: type[_Payload]) -> _Payload:
        if not isinstance(self.payload, kind):
            raise TypeError(
                f"Layout requires a {kind.__name__} payload, got {type(self.payload).__name__}"
            )
        return self.payload

    def fits(self, proposal: ProposedSize, axes: Axes = "both") -> bool:
        return not (self.geometry.fitting.exceeds(proposal) | self.overflow).on(axes)

    def assess(self, proposal: ProposedSize, axes: Axes = "both") -> FitAssessment:
        owner = ViewIdentity.root("measurement")
        return self.summary(owner).assess(proposal, axes)

    def summary(self, owner: ViewIdentity) -> FitSummary:
        failures = self.failures(owner) if self.overflow else ()
        return FitSummary(owner, self.geometry, self.overflow, failures)

    def failures(self, owner: ViewIdentity) -> tuple[ConstraintFailure, ...]:
        return tuple(
            c
            for v in self.reference_violations(owner, Transform(), "both")
            for c in v.failures(owner)
        )

    @classmethod
    def container(
        cls,
        allocation: LayoutSize,
        placements: Sequence[Placement],
        *,
        payload: object = None,
    ) -> LayoutPlan:
        """Fit the contributing children, independent of unused allocation."""
        return cls(
            LayoutGeometry.container(allocation, placements), tuple(placements), payload
        )

    @classmethod
    def enclosing(
        cls,
        allocation: LayoutSize,
        placements: Sequence[Placement],
        *,
        payload: object = None,
    ) -> LayoutPlan:
        """Fit the allocation plus any protruding child requirements."""
        return cls(
            LayoutGeometry.enclosing(allocation, placements), tuple(placements), payload
        )

    @classmethod
    def rotating(cls, measurement: Measurement, degrees: float) -> LayoutPlan:
        allocation = measurement.geometry.allocation.rotated_size(degrees)
        width, height = allocation.width.value, allocation.height.value
        p = measurement.place(
            (width - measurement.width) / 2,
            (height - measurement.height) / 2,
            rotation=degrees,
        )
        geometry = LayoutGeometry(
            LayoutRect.box(allocation),
            p.projected,
        )
        return cls(geometry, (p,), forward_from=measurement.child.view_identity)

    @classmethod
    def framing(
        cls,
        measured: Measurement,
        allocation: LayoutSize,
        alignment: RelativePoint = RelativePoint.center,
        *,
        required: LayoutSize | None = None,
        violations: tuple[LayoutViolation, ...] = (),
    ) -> LayoutPlan:
        """Align content and constrain its fitting extent within an allocation."""
        width, height = allocation.width.value, allocation.height.value
        size = required or allocation
        offset = measured.geometry.aligned(width, height, alignment)
        fit = measured.geometry.fitting.translated(offset.x, offset.y).aligned(
            size, alignment
        )
        geometry = LayoutGeometry(LayoutRect.box(allocation), fit)
        p = measured.place(offset.x, offset.y)
        return cls.wrapping(
            p, geometry=geometry, violations=violations, constraints=(FitsWithin(p),)
        )

    @classmethod
    def wrapping(
        cls,
        primary: Placement,
        *,
        geometry: LayoutGeometry | None = None,
        violations: tuple[LayoutViolation, ...] = (),
        constraints: Sequence[LayoutConstraint] = (),
        decisions: LayoutDecisions | None = None,
        fit: FitDecision[object] | None = None,
    ) -> LayoutPlan:
        """Place one child, forwarding its exports and shadow in the wrapper's frame."""
        if geometry is None:
            geometry = primary.measurement.resolved_geometry
        return cls(
            geometry,
            (replace(primary, forwards_shadow=True),),
            declared_violations=violations,
            constraints=tuple(constraints),
            decisions=decisions or LayoutDecisions(),
            fit=fit,
            forward_from=primary.child.view_identity,
        )

    def placement_for(self, identity: ViewIdentity) -> Placement:
        for p in self.placements:
            if p.child.view_identity == identity:
                return p
        raise ValueError(f"Missing placement for {identity}")

    def projected(self, identity: ViewIdentity) -> LayoutRect:
        return self.placement_for(identity).projected

    def __post_init__(self) -> None:
        violations = tuple(
            v
            for rule in self.constraints
            if (v := rule.evaluate(self.geometry.allocation, self.projected))
            is not None
        )
        object.__setattr__(self, "violations", self.declared_violations + violations)
        combined = AxisSet()
        for violation in self.violations:
            combined |= violation.overflow
        object.__setattr__(self, "local_overflow", combined)
        for p in self.placements:
            if p.contributes_to_fit and p.plan.overflow:
                combined |= p.plan.overflow.rotated(p.rotation)
        object.__setattr__(self, "overflow", combined)
        exports = self.declared_exports
        if self.forward_from is not None:
            exports = exports.forwarding(
                self.placement_for(self.forward_from), self.bounds
            )
        if exports.node is not None and exports.node.reserved != self.bounds:
            raise ValueError("Reserved geometry must match the layout size")
        object.__setattr__(self, "exports", exports.inheriting(self.placements))
        selected = []
        for placement in self.placements:
            child = placement.child
            if child.occurrence.role is ChildRole.REFERENCE:
                raise ValueError("A measurement reference cannot be placed")
            if child.occurrence.role is ChildRole.ALTERNATIVE:
                selected.append(child.view_identity)
        alternatives = tuple(selected)
        if alternatives != self.decisions.alternatives:
            object.__setattr__(
                self, "decisions", replace(self.decisions, alternatives=alternatives)
            )
        object.__setattr__(
            self,
            "_has_selections",
            bool(alternatives)
            or any(p.hidden or p.plan._has_selections for p in self.placements),
        )

    @property
    def bounds(self) -> Bounds:
        return self.geometry.bounds

    @property
    def anchor_bounds(self) -> Bounds:
        """Local attachment rectangle for annotations targeting this view."""
        return self.exports.node.enclosure if self.exports.node else self.bounds

    @property
    def node_geometry(self) -> NodeGeometry:
        if self.exports.node is not None:
            return self.exports.node
        members = {
            name: MemberGeometry(
                a.bounds if isinstance(a, PathGeometry) else a,
                visible=name not in self.exports.hidden_anchors,
                obstacle=False,
            )
            for name, a in self.exports.anchors.items()
        }
        return NodeGeometry(self.bounds, self.bounds, self.anchor_bounds, members)

    def forwarding(self, primary: Placement) -> LayoutPlan:
        return replace(self, forward_from=primary.child.view_identity)

    def vertical_guide(
        self, alignment: VerticalAlignmentName | VerticalAlignment
    ) -> Length:
        guide = resolve_vertical_alignment(alignment)
        if guide in self.exports.vertical_guides:
            return self.exports.vertical_guides[guide]
        value = guide.default_value(self)
        require_length(value)
        return value


def checked(plan: LayoutPlan, identity: str | None) -> LayoutPlan:
    for value in (plan.width, plan.height):
        require_length(value)
    if not all(v >= pt(0) for v in (plan.width, plan.height)):
        raise ValueError(
            f"Invalid layout size at {identity}: {(plan.width, plan.height)}"
        )
    return plan
